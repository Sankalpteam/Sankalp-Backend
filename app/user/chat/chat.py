import base64
import logging
import os
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.ai.gateway.ai_rules import EMAIL_PENDING_ACTION
from app.ai.memory.conversation_store import ConversationStore
from app.ai.memory.file_context import read_text_file
from app.user.chat.shared_link import shared_conversation_context
from app.ai.gateway.service import generate_reply
from app.ai.gateway.provider_policy import is_primary_backend_enabled
from app.ai.execution.connector_authorization import authorize_connector
from app.ai.execution import budget as _budget
from app.ai.memory import condenser as _condenser
from app.ai.execution import answer as _answer
from app.ai.execution.text_match import subject_of as _subject_of
from app.user.chat import pipeline as _pipeline
from app.ai.execution import action_chips
from app.user.plugins.inbuilt.github.validation import (
    MAX_REPOSITORY_FILE_BYTES,
    redact_repository_secrets as _redact_repository_secrets,
    validated_repository as _validated_repository,
    validated_repository_path as _validated_repository_path,
)
from app.user.plugins.inbuilt.github.edit_suggestions import build_code_edit_prompt, parse_code_edit_suggestion
from app.capabilities.media.document_extract import (
    DOCX_MIME,
    MAX_DOCUMENT_BYTES,
    PDF_MIME,
    extract_document,
)
from app.capabilities.media.vision import ALLOWED_IMAGE_MIMES, MAX_IMAGE_BYTES
from app.channels.channel_common import is_source_dump
from app.tools.web_research.fast_path import answer_instead_of_promise
from app.tools.web_research.grounding import split_grounded_sources
from app.server.security.dependencies import current_user_id
from app.ai.gateway.gemini_service import ModelBusyError
from app.ai.execution.account_context import accounts_instruction, without_stale_refusals
from app.ai.execution.request_context import conversation_instruction
from app.user.profile import full_name_for
from app.ai.execution.tool_failure import failure_line, take_tool_failure
from app.ai.execution.confirmation import classify_reply_async
from app.ai.execution import limits as chat_limits
from app.ai.execution.executor_claim import claim as _claim_executor
from app.ai.execution.reply_guard import guard_reply
from app.ai.execution.tool_loop import run_tool_loop
from app.ai.execution.turn_idempotency import claim_turn, mark_turn_replied, turn_status
from app.capabilities.connectors.store import (
    get_pending_email_action,
    get_pending_github_action,
    list_memories,
)
from datetime import datetime, timedelta, timezone

_IST = timezone(timedelta(hours=5, minutes=30))
from app.user.plugins.inbuilt.emails.shared.email_tools import (
    handle_email_chat,
    handle_email_chat_with_tools,
)
from app.user.plugins.inbuilt.github.chat_tools import handle_github_chat_with_tools

logger = logging.getLogger("sankalpvibe.chat")

router = APIRouter(tags=["chat"])
_store = ConversationStore()
MAX_CHAT_ATTACHMENT_BYTES = max(MAX_DOCUMENT_BYTES, MAX_IMAGE_BYTES)
MAX_CHAT_ATTACHMENT_BASE64_CHARS = ((MAX_CHAT_ATTACHMENT_BYTES + 2) // 3) * 4
MAX_CHAT_TOTAL_ATTACHMENT_BYTES = 20_000_000
MAX_CHAT_ATTACHMENTS = 10
CHAT_ATTACHMENT_MIME_TYPES = ALLOWED_IMAGE_MIMES | {PDF_MIME, DOCX_MIME}


class ChatMediaAttachment(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    mime_type: str = Field(min_length=1, max_length=120)
    content_base64: str = Field(min_length=1, max_length=MAX_CHAT_ATTACHMENT_BASE64_CHARS)

    @field_validator("filename", "mime_type", "content_base64", mode="before")
    @classmethod
    def _not_spaces(cls, value: object) -> object:
        """Fourth time: a field of spaces is not a value.

        min_length counts characters. A filename of three spaces shows as an unnamed attachment and
        a mime_type of spaces is refused much later, by a message that talks about the file rather
        than about the input.
        """
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            raise ValueError("must contain something other than spaces")
        return text


class CodeEditSuggestionRequest(BaseModel):
    repository: str = Field(min_length=3, max_length=200)
    path: str = Field(min_length=1, max_length=1024)
    instruction: str = Field(min_length=1, max_length=2_000)
    content: str = Field(default="", max_length=50_000)

    @field_validator("repository", "path", "instruction", mode="before")
    @classmethod
    def _not_spaces(cls, value: object) -> object:
        """Fifth field family with the same hole, in a different model.

        min_length counts characters, so "   " passed as a repository, a path and an instruction,
        and the code-edit flow ran against nothing.
        """
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            raise ValueError("must contain something other than spaces")
        return text


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=20_000)
    conversation_id: str | None = Field(default=None, min_length=1, max_length=128)
    file_id: str | None = Field(default=None, min_length=1, max_length=128)
    file_ids: list[str] = Field(default_factory=list, max_length=MAX_CHAT_ATTACHMENTS)
    attachment_filename: str | None = Field(default=None, min_length=1, max_length=255)
    attachment_mime_type: str | None = Field(default=None, min_length=1, max_length=120)
    attachment_base64: str | None = Field(default=None, max_length=MAX_CHAT_ATTACHMENT_BASE64_CHARS)
    attachments: list[ChatMediaAttachment] = Field(default_factory=list, max_length=MAX_CHAT_ATTACHMENTS)
    # Server-issued approval tokens for data-changing tools the user has confirmed.
    approval_tokens: list[str] = Field(default_factory=list, max_length=32)
    # One ID per user action, shared between /chat and /chat/stream.
    # Legacy clients may omit it; new clients must keep it stable on retries.
    client_turn_id: str | None = Field(default=None, min_length=8, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{7,127}$")

    @field_validator("attachment_filename", "attachment_mime_type", mode="before")
    @classmethod
    def _attachment_meta_not_spaces(cls, value: str | None) -> str | None:
        """The same hole as the attachment model's own fields, on the request's flat ones."""
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            raise ValueError("must contain something other than spaces")
        return text

    @field_validator("conversation_id", "file_id", mode="before")
    @classmethod
    def _ids_are_not_spaces(cls, value: str | None) -> str | None:
        """An id of spaces is not an id.

        The message was fixed and these were not: "   " passed min_length, so a lookup ran against
        a conversation that cannot exist and the user got a not-found for something they never
        typed. client_turn_id was already safe, because it has a pattern.
        """
        if value is None:
            return None
        text = str(value).strip()
        if not text:
            raise ValueError("must contain something other than spaces")
        return text

    @field_validator("file_ids", "approval_tokens", mode="before")
    @classmethod
    def _list_items_are_not_spaces(cls, value: object) -> object:
        """A blank item in a list is not an item.

        The single ids were fixed and the lists were not: ["  "] passed, so a file lookup ran for
        an id that cannot exist and an approval token of spaces was compared against every stored
        one. Blank items are dropped, and a list that was only blanks becomes empty.
        """
        if value is None:
            return None
        if isinstance(value, str):
            return value
        items = [
            str(item).strip()
            for item in value
            if item is not None and str(item).strip()
        ]
        return items

    @field_validator("message")
    @classmethod
    def _message_must_say_something(cls, value: str) -> str:
        """A message of spaces is an empty message.

        min_length counts characters, so three spaces passed - and an empty prompt reached the
        model, cost a call and came back as a confused answer. The tools reject a required string
        of spaces; the request never did.
        """
        text = str(value or "").strip()
        if not text:
            raise ValueError("message must contain something other than spaces")
        return text


def _decode_chat_attachment(body: ChatRequest) -> dict[str, object] | None:
    supplied = (body.attachment_filename, body.attachment_mime_type, body.attachment_base64)
    if all(value is None for value in supplied):
        return None
    if any(value is None for value in supplied):
        raise HTTPException(status_code=400, detail="attachment filename, MIME type, and content are all required")
    if body.file_id or body.file_ids:
        raise HTTPException(status_code=400, detail="send file IDs separately from binary attachments")

    filename = Path(str(body.attachment_filename).replace("\\", "/")).name.strip()
    mime_type = str(body.attachment_mime_type).strip().lower()
    if not filename:
        raise HTTPException(status_code=400, detail="invalid attachment filename")
    if mime_type not in CHAT_ATTACHMENT_MIME_TYPES:
        raise HTTPException(status_code=415, detail="supported attachments are JPEG, PNG, WebP, PDF, and DOCX")

    try:
        content = base64.b64decode(str(body.attachment_base64), validate=True)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="attachment content is invalid base64") from exc
    if not content:
        raise HTTPException(status_code=400, detail="attachment content is empty")
    if mime_type in ALLOWED_IMAGE_MIMES and len(content) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=413, detail="image exceeds the 5 MB limit")
    if len(content) > MAX_CHAT_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="attachment exceeds the 8 MB limit")

    return {"filename": filename, "mime_type": mime_type, "content": content}


def _decode_chat_attachments(body: ChatRequest) -> list[dict[str, object]]:
    legacy_fields = (body.attachment_filename, body.attachment_mime_type, body.attachment_base64)
    media_items: list[dict[str, object]] = []

    if body.attachments and any(value is not None for value in legacy_fields):
        raise HTTPException(status_code=400, detail="use either attachments or the legacy single-attachment fields")

    # Check the aggregate on the encoded sizes before decoding anything. Summing after
    # the loop meant every attachment had already been decoded into memory, so the 20 MB
    # budget could not prevent the work it exists to prevent.
    encoded_total = sum(len(item.content_base64) for item in body.attachments)
    if body.attachment_base64:
        encoded_total += len(body.attachment_base64)
    if encoded_total > ((MAX_CHAT_TOTAL_ATTACHMENT_BYTES + 2) // 3) * 4:
        raise HTTPException(status_code=413, detail="Attachments together exceed the 20 MB upload limit.")

    for item in body.attachments:
        decoded = _decode_chat_attachment(
            ChatRequest(
                message=body.message,
                attachment_filename=item.filename,
                attachment_mime_type=item.mime_type,
                attachment_base64=item.content_base64,
            )
        )
        if decoded is not None:
            media_items.append(decoded)

    if any(value is not None for value in legacy_fields):
        decoded = _decode_chat_attachment(body)
        if decoded is not None:
            media_items.append(decoded)

    file_count = len(body.file_ids) + (1 if body.file_id else 0)
    if file_count + len(media_items) > MAX_CHAT_ATTACHMENTS:
        raise HTTPException(status_code=400, detail="You can attach up to 10 files per message.")

    total_bytes = sum(len(bytes(item["content"])) for item in media_items)
    if total_bytes > MAX_CHAT_TOTAL_ATTACHMENT_BYTES:
        raise HTTPException(status_code=413, detail="Attachments together exceed the 20 MB upload limit.")

    if any(not file_id.strip() for file_id in body.file_ids):
        raise HTTPException(status_code=400, detail="invalid file ID")
    return media_items


class ChatSource(BaseModel):
    title: str
    url: str


class ActionChip(BaseModel):
    """One clickable follow-up under a reply."""

    label: str
    # The exact text this chip sends as the user's next message. "CONFIRM" is the same
    # word the reply asks for, so a button and typing cannot diverge.
    action: str


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    sources: list[ChatSource] = Field(default_factory=list)
    # Empty for most replies. A held write carries Confirm/Cancel, so the user presses a
    # button instead of typing a word the reply had to spell out.
    action_chips: list[ActionChip] = Field(default_factory=list)


def _principal(request: Request) -> str:
    return current_user_id(request)


def _client_ip(request: Request) -> str:
    """The caller's address, for the case where there is no authenticated user."""

    client = getattr(request, "client", None)
    return str(getattr(client, "host", "") or "")


def _frontline(request: Request, user_id: str, message: str) -> str:
    """Run the five frontline agents and hand back the prompt the rest may see.

    One call, one order, one place to change it. The agents themselves are unchanged: what
    moved here is the sequence that used to be five lines of this endpoint, which is exactly
    the kind of thing that gets reordered by accident.

    A refusal is raised here rather than inside the pipeline, so the pipeline stays usable
    from a worker or a channel handler that has no HTTP response to fill in.
    """
    verdict = _pipeline.process(
        message,
        subject=user_id,
        client_ip=_client_ip(request),
    )

    if verdict.refused and verdict.refusal is not None:
        headers = (
            {"Retry-After": str(max(1, verdict.refusal.retry_after))}
            if verdict.refusal.status_code == 429
            else None
        )
        refusal = HTTPException(
            status_code=verdict.refusal.status_code,
            detail=verdict.refusal.detail,
            headers=headers,
        )
        # The machine-readable reason rides on the exception, so the handler can put
        # SECURITY_REJECTED in the envelope instead of a bare HTTP_400.
        refusal.code = verdict.refusal.code  # type: ignore[attr-defined]
        raise refusal

    # The verdict travels with the request: the endpoint reads it later to notice a
    # message this pipeline expected to answer for free that no router actually answered.
    request.state.frontline = verdict
    request.state.linguistics = verdict.linguistics
    request.state.intent = verdict.intent

    return verdict.prompt


def _treasury_key_parts(request: Request, message: str) -> tuple[str, str, str, str]:
    """The query, language, register and subject the treasury keys on."""
    intent = getattr(request.state, "intent", None)
    linguistics = getattr(request.state, "linguistics", None)

    cleaned = getattr(intent, "cleaned_query", "") or message
    language = getattr(linguistics, "primary_language", "") or ""
    register = getattr(linguistics, "register_tone", "") or ""

    # The subject was a word match, and it was wrong: "Indo alli branches eshtu ide" came back "code".
    # Two different questions that matched the same wrong word shared a cache key, and one was answered
    # with the other's reply. The cleaned query is the question; nothing else belongs in its key.
    return cleaned, language, register, ""


def _treasury_probe(request: Request, message: str) -> str | None:
    """Always None. Nothing answers in front of the model.

    A cache used to sit here, keyed on the query, returning an answer given earlier. Ask "check my
    repo" and the word matched an old repository list, so the person got that instead of an answer and
    the model was never called. Removed, deliberately, and this stays as a stub so the call sites keep
    their shape while the cache is gone.
    """
    return None


def _treasury_store(request: Request, message: str, reply: str) -> None:
    """Does nothing. There is no answer cache any more."""
    return


def _admit(request: Request, user_id: str) -> None:
    """Refuse a request before it spends anything, or let it through.

    This runs before any attachment is decoded, any history is read and any model is
    called, so a refused request costs a dictionary lookup and one counter write. The
    ``Retry-After`` header is always set on a refusal, so a client can back off without
    guessing.
    """

    admission = chat_limits.admit(user_id, client_ip=_client_ip(request))
    if admission.allowed:
        return
    raise HTTPException(
        status_code=429,
        detail=admission.message or "Too many requests. Try again shortly.",
        headers={"Retry-After": str(max(1, admission.retry_after))},
    )


@router.post("/chat", response_model=ChatResponse)
async def chat(request: Request, body: ChatRequest) -> ChatResponse:
    action_chips.begin()
    user_id = _principal(request)
    body.message = _frontline(request, user_id, body.message)
    _admit(request, user_id)
    if body.client_turn_id:
        if not user_id:
            raise HTTPException(status_code=401, detail="authenticated user required for turn idempotency")
        try:
            status = claim_turn(
                user_id, body.client_turn_id, message=body.message,
                conversation_id=body.conversation_id, file_id=body.file_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if status != "new":
            raise HTTPException(
                status_code=409,
                detail="This chat turn was already received. Its outcome may be uncertain; check the conversation or connected app before trying again.",
            )
    is_new_conversation = body.conversation_id is None
    conversation_id = body.conversation_id or str(uuid4())

    try:
        if is_new_conversation:
            history: list[tuple[str, str]] = []
        elif _store.is_closed(conversation_id, user_id=user_id):
            conversation_id = str(uuid4())
            history = []
        else:
            # Render Free instances have an ephemeral filesystem, so the backend's
            # local SQLite history can disappear after a restart while Android still
            # has the durable Firestore conversation id. A missing local record must
            # not turn an otherwise valid chat request into HTTP 404.
            try:
                history = _store.recent(conversation_id, user_id=user_id)
            except ValueError:
                history = []
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    document_context_parts: list[str] = []
    media_attachments: list[dict[str, object]] = []
    attachments = _decode_chat_attachments(body)
    file_ids = ([body.file_id] if body.file_id else []) + body.file_ids

    for file_id in file_ids:
        try:
            text = read_text_file(file_id, user_id=user_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if text.strip():
            document_context_parts.append(f"Content from attached text file {file_id}:\n{text[:100_000]}")

    # Only Gemini accepts image/PDF attachments; no local inference is loaded.
    gemini_enabled = is_primary_backend_enabled()
    for attachment in attachments:
        filename = str(attachment["filename"])
        mime_type = str(attachment["mime_type"])
        content = bytes(attachment["content"])

        if mime_type in ALLOWED_IMAGE_MIMES:
            if not gemini_enabled:
                raise HTTPException(status_code=503, detail="Gemini media support is not configured")
            media_attachments.append(attachment)
        elif mime_type in {PDF_MIME, DOCX_MIME}:
            try:
                document = extract_document(filename, mime_type, content)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
            if mime_type == PDF_MIME and gemini_enabled:
                # Keep original PDFs so Gemini can inspect scans, charts, and layout.
                media_attachments.append(attachment)
            elif document.text.strip():
                document_context_parts.append(
                    f"Extracted content from {filename}:\n{document.text[:100_000]}"
                )
            else:
                raise HTTPException(
                    status_code=422,
                    detail=(
                        f"{filename} contains no selectable text. "
                        "Use a Gemini-enabled backend for scanned PDFs."
                    ),
                )

    # A Sankalp share link pasted into the message is read from our own store - the model
    # cannot fetch it, so without this it answered from the address alone.
    link_context = shared_conversation_context(body.message)
    if link_context:
        document_context_parts.append(link_context)

    document_context = "\n\n".join(document_context_parts)[:120_000]

    try:
        # Nothing answers in front of the model.
        #
        # A cache used to sit here, keyed on the query, returning an answer given earlier. Ask
        # "check my repo" and the word matched an old repository list, so the person got that instead
        # of an answer - and the model was never called at all. The same for any question whose words
        # happened to match something already asked.
        #
        # The model is asked, and it chooses its tools. That is the only version of this that can
        # answer a question nobody asked before.
        treasury_reply = None

        # The festival calendar used to answer here, from a keyword match on the message. It is
        # a tool now (festival_lookup): the dates come from the same checked file, and the model
        # decides whether the question is about a festival at all.

        tool_reply = None
        # Two short lines: the user's name, and today's date and time. Together they
        # cost about 16 tokens; the date line is what stops the model answering a
        # date question from its training memory.
        account_name = await full_name_for(user_id)
        extra_instruction = conversation_instruction(user_id, account_name)
        # An earlier "I don't have access" must not be replayed now that an account is
        # connected: the model reads its own last answer as context, and an old refusal
        # is a strong pull. Only the assistant's turns are dropped, never the user's.
        history = without_stale_refusals(history, user_id) or []
        if not attachments and not file_ids and not document_context.strip() and not media_attachments:
            # The agent runs first. It plans its own tool steps and can chain one result
            # into the next, and it is deterministic, so it does not depend on the model
            # backend. What it gathers goes into the history and the model answers from
            # it below. When it plans nothing, every path under this runs as it did.
                # The agent decides. Every email tool is either gated on the user having
            # connected that mailbox or gated on approval, so for an email request the
            # agent either plans nothing or blocks the step it planned - and in both
            # cases it produces no result, which leaves the request to the email path
            # below. That path knows the provider the user actually connected and asks
            # for the one confirmation.
            #
            # The pending check is still needed: once an action is waiting, the reply
            # that confirms it may be a bare "yes", which is not a tool request at all.
            # A pending GitHub write lives in the same store, so the email path
            # must not claim it. Only an email integration's pending belongs here.
            # One message, one answering path. Each executor below claims the turn when it
            # produces an answer, so the logs name the path that handled it and a second
            # claim is reported as the bug it is.
            _turn = f"{user_id}:{conversation_id}:{abs(hash(body.message)) % 10_000_000}"

            _pending_email = get_pending_email_action(user_id, conversation_id)
            email_owns_this = bool(
                _pending_email
                and str(_pending_email.get("integration_id") or "").casefold() != "github"
            )
            # A GitHub write waiting on this conversation is resolved before the
            # agent plans anything: a bare "ok create maadu" names no repository,
            # so nothing else would reach the handler.
            if get_pending_github_action(user_id, conversation_id) is not None:
                tool_reply = await handle_github_chat_with_tools(
                    user_id,
                    body.message,
                    history=history,
                    approval_tokens=tuple(body.approval_tokens or ()),
                    conversation_id=conversation_id,
                )
                if tool_reply is not None:
                    _claim_executor(_turn, "github_pending_write")
            # The three routers that used to sit here - email read, the GitHub router and web
            # research - each decided from the message's words that a tool was needed and ran it
            # before the model saw anything. They are gone.
            #
            # They were added for real reasons: the model invented branch names from memory, and
            # it promised "one moment, I will fetch it" without fetching. But both had the same
            # cause - the model was given a handful of tools and four messages of history, so it
            # guessed, and a regex was put in front of it to stop the guessing. It now gets the
            # whole catalogue and enough rounds, and choosing the tool is its job.
            #
            # What stays: the pending-action checks above. A GitHub write and an email
            # confirmation are state, not intent - a bare "ok create maadu" names no repository,
            # and no model can route it.

            # The single tool loop handles registered plugins and future tools.
            if gemini_enabled:
                # A pending email confirmation must be resolved before anything else.
                pending = get_pending_email_action(user_id, conversation_id)
                if pending:
                    action_type = str(pending.get("action_type") or "")
                    verdict = await classify_reply_async(body.message)
                    if action_type == "await_recipient" or verdict in {"confirm", "cancel"}:
                        tool_reply = await handle_email_chat(user_id, conversation_id, body.message)
                    elif verdict == "other":
                        # Anything else is a new question, and it gets answered.
                        #
                        # This used to reply with the pending prompt to every message, so "what is my
                        # name" - asked while a delete was waiting - came back as "delete the branch is
                        # still waiting for your go-ahead". The person asked something; they were
                        # told about a different thing. The pending action keeps waiting; it just does
                        # not answer for the model.
                        tool_reply = None
                    else:
                        tool_reply = EMAIL_PENDING_ACTION
                if tool_reply is None:
                    # One loop, every tool: the model chooses whether and which to call,
                    # and asks for anything else with find_tools. This is the fallback
                    # for when the agent planned nothing.
                    try:
                        tool_reply = await run_tool_loop(
                            user_id,
                            conversation_id,
                            body.message,
                            history=history,
                            approval_tokens=body.approval_tokens,
                            extra_system_instruction=extra_instruction,
                            surface="api",
                        )
                        if tool_reply is not None:
                            _claim_executor(_turn, "tool_loop")
                    except Exception:
                        # The loop failed before it executed anything, so nothing was performed
                        # and there is nothing to verify. This used to read the message with a
                        # regex and answer 503 if the words looked like an action; the user now
                        # gets a plain answer, and any action that really did run has already
                        # been recorded by the executor.
                        logger.exception("Sankalp unified tool loop failed")
                        tool_reply = None
        # A blank reply is not an answer. Every executor returns None when it has nothing to
        # say, but a formatter that produced "" slipped through as a real reply and the user
        # got an empty bubble. Normalising here covers every path at once.
        if tool_reply is not None and not str(tool_reply).strip():
            tool_reply = None

        # The verdict said this was answerable for free and nothing answered it. That is a
        # gap between the routers and the words, and it used to be silent: the message went
        # to the model, which answered from memory. Now it is a log line with a name.
        _intent = getattr(request.state, "intent", None)
        if _intent is not None and _intent.is_fast_path and tool_reply is None:
            logger.warning(
                "intent said %s (confidence %.2f) but no router answered: %s",
                _intent.fast_path_target,
                _intent.confidence_score,
                body.message[:80],
            )

        # Agent 08 decides what context this turn gets. It runs here, after the routers
        # (which need the whole thread to answer "what did we discuss") and before the
        # payload is built: a self-contained question is sent alone, and a follow-up is sent
        # with its last two turns plus one line describing the older ones.
        condensed = _condenser.condense(
            body.message,
            history,
            getattr(request.state, "linguistics", None),
            getattr(request.state, "intent", None),
        )
        history = (
            [(item["role"], item["content"]) for item in condensed.condensed_messages]
            if condensed.requires_history
            else []
        )

        # Agent 09 decides what this turn may cost. The size of the prompt is checked before
        # the quota, because a prompt that is too large is refused whether or not the user
        # can afford it - and both are checked before a provider is called.
        arbiter = _budget
        arbitration = arbiter.evaluate(
            user_id,
            body.message,
            [{"role": role, "content": content} for role, content in history],
            getattr(getattr(request.state, "intent", None), "action", "") or "",
            getattr(getattr(request.state, "linguistics", None), "primary_language", "") or "",
        )

        if not arbitration.allowed:
            raise HTTPException(
                status_code=413 if arbitration.rejection_reason == "PROMPT_TOO_LARGE" else 429,
                detail=(arbitration.client_message or {}).get("primary")
                or "This request cannot be processed right now.",
            )

        request.state.budget = arbitration

        # A tool that failed left its reason behind instead of a sentence. It goes into the
        # instruction so the model can say it in the user's own language - which is the only
        # way a failure reaches them without the tool layer putting English words in the
        # assistant's mouth.
        tool_failure = take_tool_failure()
        if tool_failure:
            extra_instruction = f"{extra_instruction} {failure_line(tool_failure)}".strip()

        if False and treasury_reply is not None:  # kept for the shape below; never taken
            reply_with_sources = treasury_reply
        elif tool_reply is not None and str(tool_reply).strip():
            # An empty string is not an answer. Sending it would put an empty bubble in front
            # of the user; falling through lets the model reply instead.
            reply_with_sources = tool_reply
        elif not media_attachments:
            reply_with_sources = await generate_reply(
                body.message,
                history=history,
                document_context=document_context,
                extra_system_instruction=extra_instruction,
            )
        elif len(media_attachments) == 1:
            reply_with_sources = await generate_reply(
                body.message,
                history=history,
                document_context=document_context,
                media_attachment=media_attachments[0],
                extra_system_instruction=extra_instruction,
            )
        else:
            reply_with_sources = await generate_reply(
                body.message,
                history=history,
                document_context=document_context,
                media_attachments=media_attachments,
                extra_system_instruction=extra_instruction,
            )
    except ModelBusyError as exc:
        raise HTTPException(
            status_code=503,
            detail=str(exc),
            headers={"Retry-After": "20"},
        ) from exc
    except RuntimeError as exc:
        # The failure is logged in full and the client gets wording of our own. The
        # provider's error text must not travel: it names a third party and points at
        # our configuration rather than at anything the user can act on.
        logger.error("Chat generation failed: %s", exc, exc_info=True)
        raise HTTPException(
            status_code=503,
            detail=(
                "Sankalp could not complete this request. "
                "Please try again in a moment."
            ),
        ) from exc

    # Whatever reached this point is the answer, unless it is a promise: "one moment, I
    # will fetch it" is not an answer, and the app showed it as one.
    replacement = await answer_instead_of_promise(
        reply_with_sources, body.message, history=history
    )
    if replacement:
        reply_with_sources = replacement

    # A research block or a pile of links is not an answer, on the app as much as on a channel.
    if is_source_dump(reply_with_sources):
        # Search and have the model write the answer from the results; the raw block is never the reply.
        from app.tools.web_research.fast_path import web_research_answer

        reply_with_sources = await web_research_answer(
            body.message, history=history, force=True
        ) or reply_with_sources

    _treasury_store(request, body.message, reply_with_sources)

    # What the turn actually cost: the prompt that was sent plus the answer that came back.
    # Recorded after the reply, so a failed turn is not charged for an answer it never got.
    try:
        _budget.record_usage(
            user_id,
            arbitration.estimated_prompt_tokens + _budget.estimate_tokens(reply_with_sources),
        )
    except Exception:  # the ledger must never fail a turn that already succeeded
        logger.warning("could not record token usage for %s", user_id, exc_info=True)

    reply, web_sources = split_grounded_sources(reply_with_sources)

    try:
        _store.append(
            conversation_id,
            [("user", body.message), ("assistant", reply_with_sources)],
            user_id=user_id,
            sources=[
                {"title": source.title, "url": source.url} for source in web_sources
            ],
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    # Agent 10 is the last thing between the model and the person: it strips a leaked
    # instruction preamble, keeps the chips a tool emitted (or infers them when it did not),
    # and formats the reply for the channel it came from.
    synthesized = _answer.synthesize(
        reply,
        "app",
        getattr(getattr(request.state, "intent", None), "action", "") or "",
        getattr(getattr(request.state, "linguistics", None), "primary_language", "") or "",
        action_chips.collected(),
    )

    if synthesized.formatted_text:
        reply = synthesized.formatted_text

    # The same guard the channels use, for the same reason: a tool's payload is not a reply.
    # The app has a second screen to explain an empty message on, but a JSON object in a chat
    # bubble is still not an answer.
    reply, replaced_because = guard_reply(reply)

    if replaced_because:
        logger.warning(
            "app reply was replaced before sending",
            extra={"reason": replaced_because, "length": len(reply)},
        )

    chips = synthesized.action_chips or action_chips.collected()
    action_chips.reset()

    if body.client_turn_id:
        try:
            mark_turn_replied(user_id, body.client_turn_id)
        except Exception:
            logger.warning("Unable to mark chat turn replied", exc_info=True)

    return ChatResponse(
        conversation_id=conversation_id,
        reply=reply,
        sources=[ChatSource(title=source.title, url=source.url) for source in web_sources],
        action_chips=[ActionChip(label=chip["label"], action=chip["action"]) for chip in chips],
    )

@router.get("/chat/turns/{client_turn_id}")
async def chat_turn_status(request: Request, client_turn_id: str) -> dict[str, str]:
    """Inspect the admission state without re-running any action.

    'received' is deliberately ambiguous: the remote write may or may not
    have completed. Clients must not turn it into an automatic retry.
    """
    user_id = current_user_id(request)
    try:
        state = turn_status(user_id, client_turn_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if state is None:
        raise HTTPException(status_code=404, detail="chat turn not found")
    return {"client_turn_id": client_turn_id, "status": state}


@router.post("/code-edit-suggestion")
async def code_edit_suggestion(request: Request, body: CodeEditSuggestionRequest) -> dict[str, object]:
    """Return an AI proposal only; never write or commit the suggested code here."""
    user_id = _principal(request)
    authorization = authorize_connector(user_id, "github", "repo.files.read")
    if not authorization.allowed:
        raise HTTPException(status_code=403, detail=authorization.reason)

    try:
        repository = _validated_repository(body.repository)
        path = _validated_repository_path(body.path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if not path:
        raise HTTPException(status_code=400, detail="path must identify a file")
    current_content = body.content
    if len(current_content.encode("utf-8")) > MAX_REPOSITORY_FILE_BYTES:
        raise HTTPException(status_code=413, detail="The source file exceeds the file-edit limit.")
    if current_content != _redact_repository_secrets(current_content):
        raise HTTPException(
            status_code=400,
            detail="The source contains a credential or private key. Redact it before requesting an AI edit.",
        )

    prompt = build_code_edit_prompt(repository, path, body.instruction.strip(), current_content)
    try:
        raw_suggestion = await generate_reply(prompt, history=[], document_context="")
        suggestion = parse_code_edit_suggestion(raw_suggestion)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail="AI could not prepare the code proposal. No file was changed.") from exc

    return {
        "repository": repository,
        "path": path,
        "content": suggestion,
        "proposal_only": True,
        "secrets_exposed": False,
    }


