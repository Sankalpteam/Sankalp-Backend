"""Answer verification helpers for the unified tool loop.

Split from tool_loop so the tool loop stays one module for model dispatch while the
checks that inspect tool results stay together.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

from app.ai.gateway.ai_rules import UNKNOWN_TOOL
from app.ai.gateway.provider_policy import model_tool_allowed, model_tools_enabled

logger = logging.getLogger("sankalp.tools")


def _successful_tool_result(encoded: str) -> bool:
    try:
        result = json.loads(encoded)
    except (TypeError, ValueError):
        return False
    return isinstance(result, dict) and result.get("ok") is True


def _is_awaiting_approval(encoded: str) -> bool:
    """A write that was held for the person's approval. Not a failure.

    This is the bug that kept coming back. A held write has ok: False and code APPROVAL_REQUIRED, and
    failed_writes counted it as a write that did not complete - so every time the Confirm and Cancel
    buttons appeared, the answer above them was the developer sentence "No unverified action is
    reported as complete" instead of the question the person was being asked.

    Waiting is a state, not an error. It is excluded from the failure list, so the model's own answer -
    the one that asks for confirmation - is the one that reaches the screen.
    """
    try:
        result = json.loads(encoded)
    except (TypeError, ValueError):
        return False
    return isinstance(result, dict) and str(result.get("code") or "") == "APPROVAL_REQUIRED"


async def _answer_from_tool_results(
    message: str,
    *,
    executed: tuple[tuple[str, str], ...],
    history: list[tuple[str, str]] | None,
    extra_system_instruction: str,
) -> str | None:
    """Write the answer from what the tools returned, when the main provider cannot.

    Returns None when Sarvam is not configured, so the caller re-raises the original error
    rather than inventing a reply.
    """

    from app.ai.gateway.sarvam_service import generate_sarvam_reply, sarvam_available

    if not sarvam_available():
        return None

    # A fallback must never turn an empty or failed tool run into a fake answer.
    executed = tuple(
        (name, output) for name, output in executed
        if _successful_tool_result(output) or name == "search_web"
    )
    if not executed:
        return None

    if executed:
        lines = ["What the tools returned:", ""]
        for name, output in executed:
            lines.append(f"--- {name} ---")
            lines.append(output)
            lines.append("")
        lines.append(
            "Answer the user's question from this data. If it does not contain the answer, "
            "say so plainly rather than guessing."
        )
        document_context = "\n".join(lines)
    else:
        document_context = ""

    try:
        return await generate_sarvam_reply(
            message,
            history=history,
            document_context=document_context,
            extra_system_instruction=extra_system_instruction,
        )
    except Exception:
        logger.warning("Sarvam fallback failed inside the tool loop", exc_info=True)
        return None


# The collapsed tools and the module that maps their action back to a handler. One table, so a
# third collapse cannot be wired into the dispatcher and forgotten in the loop - which is exactly
# what happened to email: GitHub's action was resolved before the breaker and the trace saw it,
# and email's was not, so eleven capabilities shared one breaker row and one trace line.
_COLLAPSED_TOOLS: dict[str, Any] = {}


def _collapsed() -> dict[str, Any]:
    from app.channels.instagram import declaration as instagram_tool
    from app.user.plugins.inbuilt.emails import declaration as email_tool
    from app.user.plugins.inbuilt.github import declaration as github_tool
    from app.tools.coding import declaration as code_tool

    if not _COLLAPSED_TOOLS:
        for module in (github_tool, email_tool, instagram_tool, code_tool):
            _COLLAPSED_TOOLS[module.TOOL_NAME] = module
    return _COLLAPSED_TOOLS


def resolve_collapsed(
    name: str, arguments: dict[str, Any]
) -> tuple[str, dict[str, Any], str, dict[str, Any] | None]:
    """Expand a collapsed tool. Returns (name, arguments, action, failure).

    ``failure`` is a result to return as-is when the action is unknown or short of an argument;
    the caller hands it back rather than guessing.
    """
    if not model_tool_allowed(name):
        return name, arguments, "", {
            "ok": False,
            "code": "UNKNOWN_TOOL",
            "message": UNKNOWN_TOOL,
        }
    module = _collapsed().get(name)
    if module is None:
        return name, arguments, "", None

    action = str((arguments or {}).get("action") or "")
    try:
        name, arguments = module.expand(arguments)
    except module.UnknownAction as exc:
        return name, arguments, action, {"ok": False, "code": "UNKNOWN_ACTION", "message": str(exc)}
    except module.MissingArguments as exc:
        return name, arguments, action, {
            "ok": False,
            "code": "MISSING_ARGUMENTS",
            "message": str(exc),
        }
    except getattr(module, "BadArgument", ()) as exc:
        return name, arguments, action, {
            "ok": False,
            "code": "BAD_ARGUMENT",
            "message": str(exc),
        }
    return name, arguments, action, None


# A retry costs a call, and it fired on every turn that used no tool - which is every ordinary
# question. So "hi" cost two calls and "what is 2+2" cost two calls, to guard against a failure
# that only happens when an answer asserts something checkable.
#
# The gate is on the ANSWER, not the question: a retry is worth paying for when the answer states
# specifics - a number, or a list of things - because that is the shape of an invented branch list
# or an invented count. A greeting, a thank you, an explanation of a concept, a piece of writing:
# none of those assert a checkable fact, and none of them pay.
# A digit, a real list (two or more separators, not one comma in a sentence), or "there are three
# branches" - the shapes that go wrong when a model answers from memory. One comma is punctuation,
# not evidence: "Thanks, happy to help" is not a list.
_SPECIFIC_PATTERN = re.compile(
    r"\d"
    r"|(?:[,;]\s*\S+){2,}"
    r"|\b(?:is|are|has|have)\b[^.\n]{0,40}\b(?:branches?|files?|commits?|emails?|messages?|tasks?|events?|repos?)\b",
    re.IGNORECASE,
)


def _asserts_specifics(answer: str) -> bool:
    """Whether an answer states something a tool could have told it.

    Numbers, lists and sentences of the form "there are three branches" are the shapes that go
    wrong when a model answers from memory. Everything else does not pay for a retry.
    """
    if not model_tools_enabled():
        return False
    text = str(answer or "").strip()
    if len(text) < 12:
        return False
    return bool(_SPECIFIC_PATTERN.search(text))


# A correction may be longer than the answer it replaces - it can add the right number where a
# wrong one was - but not unboundedly.
_MAX_CORRECTION_CHARS = 2_000

# A correction is an answer. These are remarks about the checking itself, and they are never what
# the user asked for.
_REFUSAL_PATTERN = re.compile(
    r"^\s*(?:i (?:cannot|can't|am unable|'m unable)|unable to|sorry,? i)"
    r"|\b(?:cannot verify|cannot check|cannot confirm|not able to verify)\b",
    re.IGNORECASE,
)

# Enough to tell a script apart, not a language detector: Latin, Devanagari, Kannada, Tamil and
# the rest of the Brahmic family each sit in their own Unicode block.
_SCRIPTS: tuple[tuple[str, tuple[int, int]], ...] = (
    ("kannada", (0x0C80, 0x0CFF)),
    ("devanagari", (0x0900, 0x097F)),
    ("bengali", (0x0980, 0x09FF)),
    ("tamil", (0x0B80, 0x0BFF)),
    ("telugu", (0x0C00, 0x0C7F)),
    ("malayalam", (0x0D00, 0x0D7F)),
    ("gujarati", (0x0A80, 0x0AFF)),
    ("gurmukhi", (0x0A00, 0x0A7F)),
    ("oriya", (0x0B00, 0x0B7F)),
    ("arabic", (0x0600, 0x06FF)),
)


def _script(text: str) -> str:
    """The script most of the letters in this text are written in."""
    counts: dict[str, int] = {}
    for character in str(text or ""):
        point = ord(character)
        for name, (low, high) in _SCRIPTS:
            if low <= point <= high:
                counts[name] = counts.get(name, 0) + 1
                break
        else:
            if character.isalpha():
                counts["latin"] = counts.get("latin", 0) + 1
    if not counts:
        return "none"
    return max(counts, key=lambda name: counts[name])

_NO_TOOL_DECLARATION: dict[str, Any] = {
    "name": "no_tool",
    "description": "Unused. Present so the call carries a declaration; it is never invoked.",
    "parameters": {"type": "OBJECT", "properties": {}},
}

_VERIFY_PROMPT = (
    "You are checking one answer before it is shown. You have the tool results it was written "
    "from. If every fact in the answer is supported by those results, reply with exactly: OK. "
    "If the answer states anything the results do not support - a number, a name, a count, a date "
    "that is not in them - reply with the corrected answer only, in the same language and the same "
    "tone, using only what the results contain. Never add anything of your own."
)


async def _verify_against_tools(
    answer: str, executed: list[tuple[str, str]], *, shared: dict[str, Any]
) -> str:
    """Check an answer against the tool results it was written from.

    A model can look at a tool, get {"words": 2}, and answer "2 words and 99 sentences". The first
    number is real and the second is invented, and nothing in the loop could tell them apart.

    One extra call, only on a turn where a tool actually ran, so a plain conversation pays nothing.
    If the checker says the answer is unsupported it returns a corrected one; if it says OK, or if
    the call fails, the answer stands unchanged. It can only replace an answer with one built from
    the same results - it cannot invent, and it cannot refuse.
    """
    from app.ai.gateway.gemini_service import generate_gemini_function_call_reply

    evidence = "\n\n".join(
        f"{name}: {output[:(8000 if name == 'web_fetch_page' else 2000)]}"
        for name, output in executed[-4:]
    )
    try:
        verdict = await generate_gemini_function_call_reply(
            f"Tool results:\n{evidence}\n\nAnswer to check:\n{answer}",
            # A check needs only the evidence and the answer. It used to receive
            # the whole conversation history and the full answer prompt, which
            # added thousands of tokens to every turn that used a tool.
            history=None,
            # An empty list raises "at least one function declaration is required", so this check
            # never ran: every turn logged the error and kept the unchecked answer. It needs a
            # declaration to make the call, and max_tool_rounds 0 means it can never use one.
            tool_declarations=[_NO_TOOL_DECLARATION],
            execute_tool=shared.get("execute_tool"),
            extra_system_instruction=_VERIFY_PROMPT,
            max_tool_rounds=0,
            tool_mode="AUTO",
            system_instruction_only=True,
            # No tool round is allowed here, so "the model chose no tool" is the normal answer.
            # Without this the service answered with its canned mailbox sentence and that
            # sentence replaced a correct answer.
            return_none_when_no_tool=True,
        )
    except Exception:
        logger.warning("the answer check could not run; the answer stands", exc_info=True)
        return answer

    text = str(verdict or "").strip()
    if not text or text.upper().startswith("OK"):
        return answer

    # A checker can refuse instead of correcting - "I cannot verify this answer" - and that string
    # is indistinguishable from a correction unless it is looked for. It replaced a correct answer
    # with a sentence about the checking, which the user never asked about.
    if _REFUSAL_PATTERN.search(text):
        logger.warning("the answer check refused instead of correcting; keeping the original")
        return answer

    # The correction must be in the answer's own language. The prompt says so, and a model
    # ignored it: a Kannada answer came back in English. A user who asked in Kannada and gets
    # English has been answered in the wrong language, which the product promises not to do.
    if _script(answer) != _script(text) and _script(text) == "latin":
        logger.warning(
            "the answer check returned %s for a %s answer; keeping the original",
            _script(text),
            _script(answer),
        )
        return answer

    # A correction is a corrected answer, not an essay. The checker is a model, and a model asked
    # to correct one sentence can return fifty thousand characters - which then became the user's
    # reply, unbounded, because nothing here had a limit. Tool output is capped; this was not.
    if len(text) > max(_MAX_CORRECTION_CHARS, len(answer) * 3):
        logger.warning(
            "the answer check returned %d characters for a %d character answer; ignoring it",
            len(text),
            len(answer),
        )
        return answer
    return text
