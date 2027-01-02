from __future__ import annotations

import hashlib
import logging
import re
import os

from app.shared import quota_guard as _quota_guard
from app.ai.execution.account_context import without_stale_refusals
from app.ai.execution.request_context import conversation_instruction
from app.ai.execution.tool_failure import failure_line, take_tool_failure
from app.ai.execution.reply_guard import guard_reply, looks_like_raw_research  # noqa: F401 - re-exported for the channel tests
from app.tools.web_research.fast_path import answer_instead_of_promise
from app.tools.web_research.grounding import split_grounded_sources
from app.ai.execution.tool_loop import run_tool_loop
from app.ai.gateway.service import generate_reply
from app.ai.memory.conversation_store import ConversationStore

logger = logging.getLogger("sankalpvibe.channel")

# Sent when the model could not answer at all. The channel user gets an honest
# reply instead of silence, and nothing about the provider is revealed.
_FALLBACK_REPLY = (
    "Sankalp could not complete this request. Please try again in a moment."
)
# A reply that is a research block rather than a sentence. This is the shape the model is fed
# as document context, and it reached WhatsApp, Telegram and Instagram as the answer when the
# model call failed: "<research> title: HI url: https://en.wikipedia.org/wiki/HI snippet: ..."
# with raw <sub> tags inside. Nothing downstream should ever have to trust that it did not.
_RAW_BLOCK = re.compile(
    r"<\s*(research|document|context)\s*>"
    r"|\btitle:\s*\S+\s*\n?\s*url:"
    r"|\bsnippet:\s*\S"
    r"|<\s*(sub|sup|b|i|span)\s*[>/]",
    re.IGNORECASE,
)

# Three or more bare links and no sentence is a source dump, not an answer.
_URL = re.compile(r"https?://\S+", re.IGNORECASE)


def _frontline(text: str, subject: str):
    """The app's front line, for a channel message. None when it cannot run."""

    try:
        from app.user.chat import pipeline

        return pipeline.process(text, subject=subject)
    except Exception:  # a front line that fails must not cost the user an answer
        logger.warning("channel front line failed", exc_info=True)
        return None


def _enabled(name: str) -> bool:
    return os.getenv(name, "false").strip().lower() in {"1", "true", "yes", "on"}


def _owner_user_id(name: str) -> str:
    return os.getenv(name, "").strip()


def is_source_dump(reply: str) -> bool:
    """True when the reply is a research block or a pile of links, not an answer.

    _RAW_BLOCK and _URL were written for this and never read, so a research block reached WhatsApp and
    Telegram as the reply. Three or more links with no sentence around them is a source dump; one link
    inside a sentence is an answer that cites its source.
    """
    text = (reply or "").strip()

    if not text:
        return False

    if _RAW_BLOCK.search(text):
        return True

    links = _URL.findall(text)
    if len(links) < 3:
        return False

    without = _URL.sub(" ", text)
    words = [word for word in without.split() if word.strip(".,:;!?()[]-–—")]

    return len(words) < 12


def split_reply(reply: str, limit: int = 4096) -> list[str]:
    """The reply as the messages a channel will accept.

    A long answer used to be cut at the channel's limit with the rest dropped, because only
    the first piece the formatter produced was ever sent.

    A source dump returns no pieces: the caller asks again, and the person gets an answer.
    """
    if is_source_dump(reply):
        return []

    try:
        pieces = __import__("app.ai.execution.answer", fromlist=["answer"]).split_message(reply, limit)
    except Exception:
        return [reply]

    return pieces or [reply]


def _quota_identifier(channel: str, sender_id: str) -> str:
    """The id the quota guard understands: wa:, tg:, ig:."""

    prefix = {"whatsapp": "wa", "telegram": "tg", "instagram": "ig"}.get(channel.strip().casefold())

    if not prefix:
        return ""

    return f"{prefix}:{sender_id.strip()}"


def _channel_quota(channel: str, sender_id: str):
    """Whether this channel may answer this sender. None when the guard cannot run."""

    identifier = _quota_identifier(channel, sender_id)

    if not identifier:
        return None

    try:
        guard = _quota_guard

        if not guard.enabled():
            return None

        return guard.check_quota(identifier)
    except Exception:
        # A guard that cannot answer must not silence a channel that works.
        logger.warning("channel quota check skipped", exc_info=True)
        return None


def _quota_message(channel: str, verdict) -> str:
    """What the user is told when the free month is used up."""

    text = getattr(verdict, "message", "") or ""

    if not text:
        text = (
            "This month's free limit for this channel is used up. "
            "Download the Sankalp app to keep chatting without limits."
        )

    return text


def _record_channel_usage(channel: str, sender_id: str) -> None:
    identifier = _quota_identifier(channel, sender_id)

    if not identifier:
        return

    try:
        _quota_guard.record_usage(identifier)
    except Exception:
        logger.warning("channel usage was not recorded", exc_info=True)


def _trusted_senders(name: str) -> frozenset[str]:
    """The senders allowed to reach the owner's connected accounts.

    A channel bot answers anyone who messages it, and the owner id is one account for the
    whole channel. Without this list, pointing the bot at a real Sankalp account would hand
    that account's mailbox and repositories to every stranger who found the number. Empty
    means nobody, which is the safe default: the assistant still answers, it just has no
    connectors.
    """

    raw = os.getenv(name, "").strip()

    if not raw:
        return frozenset()

    return frozenset(item.strip() for item in raw.split(",") if item.strip())


def channel_owner(
    channel: str, sender_id: str, env_name: str, fallback_owner: str = ""
) -> tuple[str, bool]:
    """The account this message is answered as, and whether its connectors may be used.

    Returns the owner id and whether the sender is trusted. An untrusted sender is answered
    under the channel's own scope, where no connectors are connected, so a tool can only say
    "connect your account" - never read someone else's.
    """

    owner = _owner_user_id(env_name) or str(fallback_owner or "").strip()

    if not owner:
        return f"system:{channel}", False

    trusted = _trusted_senders(env_name.replace("_OWNER_USER_ID", "_TRUSTED_SENDERS"))

    if sender_id.strip() in trusted:
        return owner, True

    return f"system:{channel}", False


def _conversation_id(channel: str, sender_id: str) -> str:
    digest = hashlib.sha256(f"{channel}:{sender_id}".encode("utf-8")).hexdigest()
    return f"channel:{channel}:{digest}"


def _tool_loop_available() -> bool:
    """Whether a model backend with function calling is configured.

    Sarvam answers the loop too now, so a channel keeps its tools when the chat provider is
    sarvam; without this a WhatsApp or Telegram question lost web research.
    """

    from app.ai.gateway.provider_policy import is_primary_backend_enabled
    from app.ai.gateway.sarvam_service import sarvam_available

    return is_primary_backend_enabled() or sarvam_available()


def _instruction(owner_user_id: str) -> str:
    """The same two or three lines the app's chat endpoint adds, for a channel message.

    Built here rather than in the channel handlers so WhatsApp, Telegram and Instagram
    cannot drift from each other, and from the app.
    """

    return conversation_instruction(owner_user_id)


async def _resolve_pending_write(
    owner_user_id: str, conversation_id: str, text: str, history: list[tuple[str, str]]
) -> str | None:
    """Answer a confirmation (or a cancellation) for a write this conversation holds.

    Returns the reply to send, or None when there is nothing pending. The pending
    action is keyed by conversation, and the channel conversation id is the one the
    proposal was stored under, so this is the same lookup the app does - just reached
    from a surface that has no other way to confirm anything.
    """

    from app.capabilities.connectors.store import get_pending_github_action
    from app.user.plugins.inbuilt.github.chat_tools import handle_github_chat_with_tools

    try:
        pending = get_pending_github_action(owner_user_id, conversation_id)
    except Exception:
        # A store that cannot answer must not swallow the user's message.
        return None
    if pending is None:
        return None

    try:
        return await handle_github_chat_with_tools(
            owner_user_id,
            text,
            history=history,
            conversation_id=conversation_id,
        )
    except Exception:
        logger.exception("channel confirmation failed", extra={"conversation_id": conversation_id})
        return None


async def _generate_with_history(owner_user_id: str, channel: str, sender_id: str, text: str) -> str:
    """Answer a channel message through the same loop the app uses.

    These handlers used to call the model directly, which meant a message on WhatsApp
    was answered with no tools at all, no date, and no statement about the user's
    connected accounts - so it could not look anything up, and it answered a date
    question from training memory. The app and the channels were two different
    assistants that happened to share a model.

    Now: the same history cleaning, the same instruction lines, and the same unified
    tool loop. The loop returns None when the model chooses no tool, which is the
    ordinary conversational case, and that falls back to a plain reply.
    """

    conversation_id = _conversation_id(channel, sender_id)

    # The free-tier ceiling for this channel. The guard existed and nothing called it, so the
    # WhatsApp cap of 900 messages a month - and the "download the app to keep chatting" line
    # that is supposed to follow it - never fired at all. A channel that never counts cannot
    # charge, and the funnel the cap exists for never opened.
    _quota = _channel_quota(channel, sender_id)

    if _quota is not None and not _quota.is_allowed:
        return _quota_message(channel, _quota)

    # The same five-agent front line the app runs, before anything else reads the message.
    # Without it a channel message reached the research and tool paths raw: no rate check, no
    # attack check, no masking of Aadhaar or card numbers, no language read, and no intent
    # read. The subject is the conversation, which is per sender, so one WhatsApp user's
    # flood cannot rate-limit another's.
    frontline = _frontline(text, conversation_id)

    if frontline is not None:
        if frontline.refused and frontline.refusal is not None:
            return frontline.refusal.detail

        text = frontline.prompt or text

    # The festival lookup, the thread digest, the mailbox fast path and the research fast path
    # used to run here, each deciding from the message's words that it owned the turn. The model
    # decides now, as it does in the app: it gets the whole catalogue and calls what the question
    # needs. A channel that answered differently from the app was the symptom.

    store = ConversationStore()

    try:
        history = store.recent(conversation_id, owner_user_id)
    except (ValueError, PermissionError):
        history = []

    # An old "I don't have access" must not be replayed now that an account is
    # connected - the model reads its own last answer as evidence.
    history = without_stale_refusals(history, owner_user_id) or []
    instruction = _instruction(owner_user_id)

    # A write held earlier in this conversation is resolved before anything else. A bare
    # "yes" names no repository, so nothing else could find it - and on a channel there
    # is no approval screen to fall back to, which makes this the only way a proposal
    # made on WhatsApp can ever be confirmed.
    pending_reply = await _resolve_pending_write(owner_user_id, conversation_id, text, history)
    if pending_reply is not None:
        _, _pending_sources = split_grounded_sources(pending_reply)
        store.append(
            conversation_id,
            [("user", text), ("assistant", pending_reply)],
            user_id=owner_user_id,
            sources=[{"title": s.title, "url": s.url} for s in _pending_sources],
        )
        return pending_reply

    # The GitHub router used to sit here too. Gone with the rest: a repository question goes to
    # the model with the GitHub tools in hand.

    reply: str | None = None
    if _tool_loop_available():
        try:
            reply = await run_tool_loop(
                owner_user_id,
                conversation_id,
                text,
                history=history,
                extra_system_instruction=instruction,
                surface="channel",
            )
        except Exception:
            # The plain reply below is the fallback: one provider hiccup must not cost
            # the user an answer on a channel they cannot retry from.
            logger.exception("channel tool loop failed", extra={"channel": channel})
            reply = None

    # An empty string is not an answer either - a channel has no second screen to explain
    # an empty message on.
    if reply is None or not str(reply).strip():
        try:
            # A tool that failed recorded why; the model says it in the user's language.
            tool_failure = take_tool_failure()
            if tool_failure:
                instruction = f"{instruction} {failure_line(tool_failure)}".strip()

            reply = await generate_reply(text, history=history, extra_system_instruction=instruction)
        except Exception:
            # A channel message must never be left unanswered.
            logger.exception("channel reply failed", extra={"channel": channel})
            reply = _FALLBACK_REPLY

    # A promise is not an answer, on a channel least of all: there is no second screen to
    # send "kodu" from. Outside the try above, so a failure here still leaves the reply.
    replacement = await answer_instead_of_promise(reply, text, history=history)
    if replacement:
        reply = replacement

    # Last gate before it leaves for a person: a research payload is not a message. This runs
    # on every channel and does not depend on why the block was produced, which is the point -
    # the cause can change, and the guard still holds.
    reply, replaced_because = guard_reply(reply)

    if replaced_because == "raw_research_block":
        # A research block is not an answer. Search and have the model write one instead
        # of sending the generic replacement.
        try:
            from app.tools.web_research.fast_path import web_research_answer

            replacement = await web_research_answer(text, history=history, force=True)
            if replacement:
                reply = replacement
                replaced_because = None
        except Exception:
            logger.warning("channel research fallback failed", exc_info=True)

    if replaced_because:
        logger.warning(
            "channel reply was replaced before sending",
            extra={"channel": channel, "reason": replaced_because, "length": len(reply)},
        )

    # The same reply, said in this channel's own conventions. Sending the app's Markdown to
    # Instagram is how a channel shows raw asterisks to a customer, and a table does not
    # render in a WhatsApp message at all.
    try:
        synthesized = __import__("app.ai.execution.answer", fromlist=["answer"]).synthesize(reply, channel)
        if synthesized.formatted_text:
            reply = synthesized.formatted_text
    except Exception:  # a formatting problem must never swallow the answer
        logger.warning("channel formatting failed", exc_info=True)

    _, _final_sources = split_grounded_sources(reply)
    store.append(
        conversation_id,
        [("user", text), ("assistant", reply)],
        user_id=owner_user_id,
        sources=[{"title": s.title, "url": s.url} for s in _final_sources],
    )
    _record_channel_usage(channel, sender_id)
    return reply
