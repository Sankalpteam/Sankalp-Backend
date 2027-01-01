from __future__ import annotations

import asyncio
import json
import logging
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, field_validator

from app.ai.execution import progress
from app.ai.quality.answer_quality import assess_answer
from app.ai.execution.account_context import without_stale_refusals
from app.ai.execution.request_context import conversation_instruction
from app.user.profile import full_name_for
from app.ai.execution.tool_failure import failure_line, take_tool_failure
from app.ai.execution.tool_loop import run_tool_loop
from app.ai.execution.turn_idempotency import claim_turn, mark_turn_replied
from app.ai.execution import action_chips
from app.ai.memory.conversation_store import ConversationStore
from app.ai.memory.file_context import read_text_file
from app.ai.memory.memory import extract_memory_candidates
from app.ai.gateway.service import stream_generate
from app.user.chat.shared_link import shared_conversation_context
from app.user.plugins.inbuilt.github.chat_tools import handle_github_chat_with_tools
from app.ai.execution.confirmation import classify_reply_async
from app.ai.gateway.ai_rules import EMAIL_PENDING_ACTION
from app.capabilities.connectors.store import (
    get_pending_email_action,
    get_pending_github_action,
)
from app.user.plugins.inbuilt.emails.shared.email_tools import handle_email_chat
from app.tools.web_research.grounding import split_grounded_sources
from app.tools.web_research.fast_path import answer_instead_of_promise
from app.channels.channel_common import is_source_dump
from app.server.security.errors import REQUEST_FAILED_MESSAGE

logger = logging.getLogger("sankalpvibe.chat.stream")

router = APIRouter(tags=["platform"])
_stream_store = ConversationStore()


class _NonBlankMessage(BaseModel):
    """A message of spaces is not a message.

    min_length counts characters, so three spaces passed and reached the gateway, which raised
    ValueError("message cannot be empty") out of the handler - a 500 on the streaming endpoint for
    something the non-streaming endpoint answers with 422. The same fix went into ChatRequest and
    was not swept to here.
    """

    message: str = Field(min_length=1, max_length=20_000)

    @field_validator("message")
    @classmethod
    def _not_spaces(cls, value: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise ValueError("message must contain something other than spaces")
        return text


class StreamChatRequest(_NonBlankMessage):
    message: str = Field(min_length=1, max_length=20_000)
    conversation_id: str | None = Field(default=None, max_length=128)
    file_id: str | None = Field(default=None, max_length=128)
    client_turn_id: str | None = Field(default=None, min_length=8, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{7,127}$")


class MemoryCandidatesRequest(_NonBlankMessage):
    """The message to read durable memory candidates from."""

    message: str = Field(min_length=1, max_length=20_000)


# The Control Center gateway expects /api/platform/chat/stream; both paths map
# to this one handler.
@router.post("/platform/chat/stream")
@router.post("/chat/stream")
async def stream_chat(request: Request, body: StreamChatRequest) -> StreamingResponse:
    user_id = str(getattr(request.state, "principal_id", "")).strip()

    conversation_id = body.conversation_id or str(uuid4())
    if _stream_store.is_closed(conversation_id, user_id):
        conversation_id = str(uuid4())

    # A conversation that does not exist yet has no history - that is a new thread, not an
    # error. Reading it used to raise "conversation not found" and fail the whole request.
    try:
        history = without_stale_refusals(
            _stream_store.recent(conversation_id, user_id), user_id
        ) or []
    except (ValueError, PermissionError):
        history = []
    # The same two context lines /api/chat sends, and for the same reason. Without the date
    # the model answers "what is the date" from its training memory: the web, which streams,
    # was told "Today is Wednesday, May 22, 2024" while the app, which does not stream, was
    # right. The streaming endpoint must not be a lesser door into the same model.
    account_name = await full_name_for(user_id)
    accounts = conversation_instruction(user_id, account_name)
    document_context = ""
    if body.file_id:
        try:
            document_context = read_text_file(body.file_id, user_id=user_id)
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # A Sankalp share link pasted into the message is read here, from our own store - the model
    # cannot fetch it, so without this it answered from the address alone. It rides in
    # document_context, which is the block the prompt already carries for attached text.
    link_context = shared_conversation_context(body.message)
    if link_context:
        document_context = "\n\n".join(
            part for part in (document_context, link_context) if part
        )

    # Same admission control as /api/chat. A streaming request that skips the quota is a
    # second, unmetered door into the same model.
    if user_id:
        from app.user.chat.chat import _admit

        _admit(request, user_id)

    # This admission runs *before* any GitHub/email tool. A client can retry
    # its transport, but a turn that may have written data cannot be replayed.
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

    action_chips.begin()

    # The same pipeline as /api/chat, not a lesser copy of it.
    #
    # The GitHub router runs before the model, for the same reason it does there: a model
    # answering a repository question from memory invents branch names. Streaming must not
    # become the endpoint where that comes back. Its answer is deterministic, so it is sent
    # as one chunk - there is nothing to reveal gradually.
    tool_reply: str | None = None
    tool_task: asyncio.Task | None = None
    _progress_sink: asyncio.Queue = asyncio.Queue()
    _progress_token = None
    if user_id:
        try:
            # The same executors, in the same order, as /api/chat. Each one exists there
            # because a model cannot answer that question from four messages of history,
            # and every one of them was missing here: the streaming endpoint was a lesser
            # door into the same model. A question it could not answer became either an
            # invented answer or "could not complete".
            _pending_email = get_pending_email_action(user_id, conversation_id)

            # A GitHub write waiting on this conversation is resolved first: a bare
            # "ok create maadu" names no repository, so nothing else would reach it.
            if get_pending_github_action(user_id, conversation_id) is not None:
                tool_reply = await handle_github_chat_with_tools(
                    user_id,
                    body.message,
                    history=history,
                    conversation_id=conversation_id,
                )

            # A pending email confirmation must be resolved before anything else.
            if tool_reply is None and _pending_email:
                action_type = str(_pending_email.get("action_type") or "")
                if (
                    action_type == "await_recipient"
                    or await classify_reply_async(body.message) in {"confirm", "cancel"}
                ):
                    tool_reply = await handle_email_chat(
                        user_id, conversation_id, body.message
                    )
                else:
                    tool_reply = EMAIL_PENDING_ACTION

            # The GitHub router, the festival lookup and the research fast path used to run
            # here, each deciding from the message's words that it owned the turn. The model
            # decides now: it gets the whole catalogue and calls what the question needs. What
            # stays above is the pending-action state, which no model can route.

            if tool_reply is None:
                # The loop runs as a task so its progress can be sent while it works: the
                # client shows what the server is doing instead of three fixed lines.
                _progress_sink = asyncio.Queue()
                _progress_token = progress.set_sink(_progress_sink)
                tool_task = asyncio.create_task(
                    run_tool_loop(
                        user_id, conversation_id, body.message, history=history,
                        extra_system_instruction=accounts, surface="stream",
                    )
                )
        except Exception:
            logger.exception("Sankalp streaming tool routing failed")
            # Nothing was executed if the loop failed here, so there is nothing to verify and
            # nothing to refuse. This used to read the message with a regex and answer 503 when
            # the words looked like an action.
            tool_reply = None

    # The same rule as /api/chat: a failed tool hands its reason to the model.
    def event(payload: dict) -> str:
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    async def events():
        nonlocal tool_reply, accounts

        yield event({"type": "meta", "conversation_id": conversation_id})

        if tool_task is not None:
            while True:
                try:
                    yield event(_progress_sink.get_nowait())
                    continue
                except asyncio.QueueEmpty:
                    pass
                if tool_task.done():
                    break
                await asyncio.sleep(0.05)
            try:
                tool_reply = await tool_task
            except Exception:
                logger.exception("Sankalp streaming tool routing failed")
                tool_reply = None
            finally:
                progress.reset_sink(_progress_token)

        # The failure line is read after the loop has run: read before, it was always empty.
        tool_failure = take_tool_failure()
        if tool_failure:
            accounts = f"{accounts} {failure_line(tool_failure)}".strip()

        text = ""
        failed = False
        streamed = False

        try:
            if tool_reply is not None and str(tool_reply).strip():
                text = tool_reply
                streamed = True
                yield event({"type": "delta", "text": text})
            else:
                # Live chunks, not a finished string chopped into 48-character pieces.
                async for chunk in stream_generate(
                    body.message,
                    history=history,
                    document_context=document_context,
                    extra_system_instruction=accounts,
                ):
                    if not chunk:
                        continue
                    text += chunk
                    streamed = True
                    yield event({"type": "delta", "text": chunk})
        except RuntimeError as exc:
            # The answer had already started, so a 503 is no longer possible: the headers
            # are gone. The last event carries the failure instead, and the client replaces
            # what it streamed with it.
            logger.error("Streaming answer failed: %s", exc)

            # Words are already on the screen: a failure sentence would replace them a moment
            # later, which is the answer vanishing by itself. Keep what was sent.
            if not streamed:
                failed = True

        if failed:
            yield event(
                {"type": "done", "reply": REQUEST_FAILED_MESSAGE, "action_chips": []}
            )
            return

        # A promise is not an answer on the web either. Run the search the model promised,
        # and replace a raw research block with a written answer.
        # A promise ("one moment, I will look that up") is not an answer, so it is replaced
        # even after it was streamed. A full answer that merely looks like a source list is
        # not: replacing that after it is on screen is the answer changing under the person.
        replacement = await answer_instead_of_promise(text, body.message, history=history)
        if replacement:
            text = replacement
        if not streamed and is_source_dump(text):
            from app.tools.web_research.fast_path import web_research_answer

            text = await web_research_answer(body.message, history=history, force=True) or text

        quality = assess_answer(body.message, text)
        reply = text

        if (
            not streamed
            and not quality.passed
            and str(quality.reason).startswith("freshness")
        ):
            # A live question (a price, the news) answered from memory has no sources, and the
            # answer was thrown away. Run the grounded search the question needs and answer
            # from its pages instead.
            from app.tools.web_research.fast_path import web_research_answer

            grounded = await web_research_answer(
                body.message, history=history, force=True
            )
            if grounded:
                text = grounded
                quality = assess_answer(body.message, text)
                reply = text

        if not quality.passed:
            logger.error("Model answer failed quality checks: %s", quality.reason)

            # The words are already on the person's screen. Replacing them with a failure
            # sentence a moment later reads as the answer vanishing on its own; the reply is
            # kept and the check's reason is only logged.
            if not streamed:
                reply = REQUEST_FAILED_MESSAGE

        # The blocking endpoint has always returned the pages a research answer used; this one
        # returned the text alone, so a streamed answer on the web carried no citations at all.
        # The sources are separated from the text here for the same reason: they are data, and
        # the client draws them as rows.
        reply, web_sources = split_grounded_sources(reply)

        try:
            _stream_store.append(
                conversation_id,
                [("user", body.message), ("assistant", reply)],
                user_id=user_id,
                sources=[
                    {"title": source.title, "url": source.url} for source in web_sources
                ],
            )
        except (ValueError, PermissionError) as exc:
            logger.warning("Streaming answer could not be stored: %s", exc)

        if body.client_turn_id:
            try:
                mark_turn_replied(user_id, body.client_turn_id)
            except Exception:
                logger.warning("Unable to mark streamed chat turn replied", exc_info=True)

        # The chips ride on the last event, so a client that only streams has the same
        # follow-ups the blocking endpoint returns: Confirm/Cancel for a held write, the
        # obvious next step after a list.
        yield event(
            {
                "type": "done",
                "reply": reply,
                "sources": [
                    {"title": source.title, "url": source.url} for source in web_sources
                ],
                "action_chips": action_chips.collected(),
            }
        )

    async def events_with_reset():
        try:
            async for event in events():
                yield event
        finally:
            action_chips.reset()

    return StreamingResponse(
        events_with_reset(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/ai/memory/candidates")
async def memory_candidates(request: MemoryCandidatesRequest) -> dict[str, object]:
    candidates = extract_memory_candidates(request.message)
    return {
        "candidates": [
            {
                "key": item.key,
                "value": item.value,
                "confidence": item.confidence,
                "reason": item.reason,
            }
            for item in candidates
        ]
    }
