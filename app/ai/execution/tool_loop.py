"""One agent loop: the model chooses any tool, the backend runs it.

Before this module, ``/chat`` tried a fixed order of plugins (email, then
GitHub, then a plain answer) and each plugin decided for itself — with
hand-written regex — whether it applied. Here there is a single list of tools
(``model_tool_declarations``) and a single dispatcher (``dispatch_tool``), so
the model itself decides whether a tool is needed and which one to call, in any
language, exactly like a general assistant.

Tools that change data (``requires_approval`` in the registry) are offered to
the model too, but the dispatcher refuses to run one until the caller presents
a server-issued approval token for that exact tool (see ``app.ai.execution.approval``).
"""
from __future__ import annotations

import json
import logging
import re
import sys
import os
from typing import Any, Iterable

from app.ai.execution.approval import decide_tool
from app.ai.execution import prompt_registry, tool_breaker
from app.user.plugins.inbuilt.emails import declaration as email_tool
from app.user.plugins.inbuilt.github import declaration as github_tool
from app.ai.execution.turn_trace import TurnTrace

logger = logging.getLogger("sankalp.tools")
from app.ai.gateway.provider_policy import is_primary_backend_enabled, model_tools_enabled
from app.ai.gateway.ai_rules import (
    APPROVAL_REQUIRED,
    SEARCH_FAILED,
    SEARCH_RESULT_MESSAGES,
    TOOL_SYSTEM_INSTRUCTION as _UNIFIED_SYSTEM_INSTRUCTION,
    UNKNOWN_TOOL,
)
from app.user.plugins.mcp import tools as mcp_tools
from app.user.plugins.mcp.tools import PREFIX as MCP_PREFIX
from app.ai.execution.tool_registry import (
    EMAIL_TOOL_DECLARATIONS,
    SEARCH_WEB_DECLARATION,
    GITHUB_TOOL_DECLARATIONS,
    TOOL_SPECS,
    get_tool_spec,
    tool_declaration,
)
from app.ai.execution.tool_search import find_tools_payload
from app.ai.execution.tools import run_tool_async

_EMAIL_TOOL_NAMES = frozenset(item["name"] for item in EMAIL_TOOL_DECLARATIONS)
_GITHUB_TOOL_NAMES = frozenset(item["name"] for item in GITHUB_TOOL_DECLARATIONS)

_SANDBOX_DECLARATION: dict[str, Any] = {
    "name": "execute_python_snippet",
    "description": (
        "Run a short Python snippet and get its output. Use it for arithmetic, date maths and "
        "small data checks the user asks for. It cannot reach the network or the filesystem."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "code": {"type": "string", "description": "the Python source to run"},
            "timeout_seconds": {"type": "integer", "description": "seconds, at most 3"},
        },
        "required": ["code"],
    },
}


def _sandbox_offered() -> bool:
    """Whether the chat may run code at all.

    Default off. The runner bounds CPU, memory and time, but a box that executes user code is
    a decision an operator makes deliberately, not something a default should make for them.
    """
    return os.getenv("INDOONE_CHAT_SANDBOX_ENABLED", "false").strip().lower() in {
        "1", "true", "yes", "on",
    }

# The GitHub reads agent 11 declares, and how the model's argument names map onto its own.
# Only these three: the supervisor is read-only by design, and every write still goes through
# the plugin's approval flow.
_GITHUB_SUPERVISOR_ROUTES: dict[str, tuple[str, dict[str, str]]] = {
    # repository_hint is listed before repository on purpose: the model may send either, and the later
    # key wins in the mapping below, so a real repository beats a bare hint when both arrive. Without
    # the hint at all, a call that named its repository the way the schema invites reached the
    # supervisor with no repo and was refused.
    "github_list_branches": (
        "github_list_branches",
        {"repository_hint": "repo", "repository": "repo", "per_page": "limit"},
    ),
    "github_get_commit": (
        "github_get_commit",
        {"repository_hint": "repo", "repository": "repo", "sha": "ref"},
    ),
    # The model is offered the supervisor's own names. Two of its four declarations were routed under
    # different keys, so those calls never matched and fell through to a plugin path that has no such
    # action - a tool the model could see and could never run.
    "github_list_prs": (
        "github_list_prs",
        {"repository_hint": "repo", "repository": "repo", "state": "state"},
    ),
    "github_get_diff": (
        "github_get_diff",
        {"repository_hint": "repo", "repository": "repo", "base": "base", "head": "head"},
    ),
    "github_list_pull_requests": (
        "github_list_prs",
        # state was dropped here, so "show the closed pull requests" answered with the open ones and
        # looked like the filter being ignored. The supervisor declares it; the route did not pass it.
        {"repository_hint": "repo", "repository": "repo", "state": "state"},
    ),
}
# Email tools that change state and must run at most once per user message.
_EMAIL_WRITE_TOOLS = frozenset(
    {
        "create_email_draft",
        "update_email_draft",
        "prepare_email_to_send",
        "prepare_email_reply",
        "prepare_email_deletion",
        "prepare_email_draft_deletion",
    }
)
# Approval-required tools whose executor needs the token in its own payload.
# Every GitHub write executor validates the token from the payload, so an
# approved call must carry it or the executor re-asks for approval it already has.
_TOKEN_IN_PAYLOAD = frozenset(
    {
        "github_delete_branch",
        "github_merge_pull_request",
    }
)
# Approval-required tools whose executor owns the hold: it stores the proposal and
# issues the token itself. The dispatcher must NOT refuse these before the executor
# runs, or the proposal is never stored and the user's CONFIRM has nothing to
# replay. The executor still refuses to act without a valid token, so nothing runs
# unapproved.
# The GitHub writes that hold the proposal themselves, so the registry gate must not also refuse
# them - the plugin issues the approval token and stores the pending action, and a refusal here
# would mean the user's CONFIRM had nothing to replay.
#
# Derived from the plugin's own list rather than written out again. It was a hand-kept pair, and
# the moment a third write joined the plugin's held set the two disagreed: the registry gate would
# have fired first and the plugin's hold - the one that actually stores the proposal - never ran.
def _holding_write_tools() -> frozenset[str]:
    from app.user.plugins.inbuilt.github.chat_tools import _WRITE_TOOLS

    return frozenset(_WRITE_TOOLS)


_HOLDING_WRITE_TOOLS = _holding_write_tools()
_TEXT_ARG_KEYS = ("expression", "text", "json", "code")


def email_read_tool_declarations() -> list[dict[str, Any]]:
    """Email tools that change no data, so a voice session may call them.

    Voice has no approval flow, so only the read-only email tools are
    offered there. The write set lives here, once, and is reused.
    """
    return [
        dict(declaration)
        for declaration in EMAIL_TOOL_DECLARATIONS
        if declaration.get("name") not in _EMAIL_WRITE_TOOLS
    ]

def _gemini_backend_enabled() -> bool:
    return is_primary_backend_enabled()


# The tools the model is given without asking. Everything else in the catalogue is
# reached through find_tools, so a message that needs nothing pays for four small
# declarations instead of all of them (about 400 tokens rather than 4,863).
#
# Kept on purpose: find_tools (the way to everything else), search_web (the
# instruction tells the model to look up current facts, so it must not need a round
# trip to get it), and the two cheap local tools that plain messages use most.
# search_web used to be here. Its declaration is a hundred-odd tokens on every single
# turn, for a tool most messages never need. It is still one find_tools call away, and the
# instruction now says when to make that call.

ALWAYS_ON_TOOL_NAMES = frozenset({"find_tools", "calculator", "text_stats"})

# What one message may carry, all included. Twenty is about 2,300 tokens in the worst case and
# is set by the largest family: GitHub has seventeen tools, and a cap below that cut the list
# alphabetically - which dropped "list commits" while keeping "delete branch". A message about
# repositories needs the read tools, so the cap must clear the family, not trim it.
# `full=True` is exempt: voice asks for the whole catalogue and filters it itself.
_MAX_DECLARATIONS = 20

# How many tools one find_tools call returns. Five is what the tool is for: enough to
# choose from, few enough that the model still picks rather than guesses.
_FIND_TOOLS_LIMIT = 5

# How many model rounds one message may use. Each round is a provider call, so this is
# the other half of admission control: the quota bounds how many messages a user sends,
# this bounds what one message can cost. Four is enough for "list repositories, then
# list its branches, then answer" with one retry, and the providers clamp it to 1..6.
_DEFAULT_MAX_TOOL_ROUNDS = 8


def _max_tool_rounds() -> int:
    """The configured round cap, clamped to the range the providers accept."""

    # Six was a spend decision. A real question - read the inbox, find the one from the bank,
    # open the attachment, then answer - is four rounds before the answer, and the model was
    # being cut off mid-task. The ceiling is a runaway guard now, not a budget.
    raw = os.getenv("INDOONE_MAX_TOOL_ROUNDS", "").strip()
    try:
        value = int(raw) if raw else _DEFAULT_MAX_TOOL_ROUNDS
    except ValueError:
        value = _DEFAULT_MAX_TOOL_ROUNDS
    return max(1, min(value, 12))


# The read tools a user reaches for first, per connector. These are offered on the
# first round when that connector is connected, so a question about branches does not
# depend on the model choosing to call find_tools first - the failure mode where the
# tool exists, the account is connected, and the model still answers "no access".
#
# Kept deliberately short. All 12 GitHub reads cost about 1,360 tokens and all 11 email
# declarations about 1,516, against ~360 for the whole always-on set; six GitHub reads
# plus the two email reads is about 980, which buys the reliability without giving back
# the saving that lazy discovery exists for.
_CONNECTED_READ_TOOLS: dict[str, tuple[str, ...]] = {
    "github": (
        "github_list_repositories",
        "github_list_branches",
        "github_list_repository_contents",
        "github_read_repository_file",
        "github_list_pull_requests",
        "github_list_repository_commits",
    ),
    "email": ("list_recent_emails", "search_emails"),
    "zoho_mail": ("list_recent_emails", "search_emails"),
}


def _connected_read_tools(user_id: str) -> frozenset[str]:
    """The first-round read tools for the connectors this user has connected.

    A store that cannot answer returns nothing rather than raising: the model then
    falls back to discovery, which is the behaviour that shipped before this.
    """

    from app.ai.execution.account_context import connected_accounts

    try:
        connected = connected_accounts(user_id)
    except Exception:
        return frozenset()
    names: set[str] = set()
    for connector_id in connected:
        names.update(_CONNECTED_READ_TOOLS.get(connector_id, ()))
    return frozenset(names)


def model_tool_declarations(
    user_id: str = "",
    *,
    discovered: Iterable[str] = (),
    full: bool = True,
    wants_web: bool = False,
    families: Iterable[str] = (),
) -> list[dict[str, Any]]:
    """The tools the model is given for this turn.

    The whole catalogue, every turn. It used to narrow to a handful of always-on tools plus
    whatever the model had discovered with ``find_tools``, because the full set is about 4,900
    tokens a round. That saving was paid for by the user: the model could not see the tool it
    needed, answered from memory, and a regex was put in front of it to catch the guesses.

    The catalogue is held in a server-side cache, so the tokens are paid once rather than on
    every round.

    PLAN.md: tools are off for the model by default, so this returns nothing unless
    INDOONE_MODEL_TOOLS_ENABLED is explicitly set. No declaration goes to Gemini.
    """
    if not model_tools_enabled():
        return []

    wanted_names = None if full else set(ALWAYS_ON_TOOL_NAMES) | {str(name) for name in discovered}

    # A message that asks for web research gets search_web without a discovery step. The
    # model used to have to call find_tools first and often did not, so an explicit request
    # for research was answered from training memory.
    if wanted_names is not None and wants_web:
        wanted_names.add("search_web")
    # Same shape as search_web: when the operator has enabled it, the tool is offered
    # without a discovery step, because a model that has to discover the runner usually
    # answers a code question from memory instead.
    if wanted_names is not None and _sandbox_offered():
        wanted_names.add("execute_python_snippet")

    # The family this message is about, by its words. Sending all forty-two tools costs about
    # 4,800 tokens on every round; a family is a few hundred. A message that matches no family
    # keeps the always-on set and reaches the rest through find_tools.
    if wanted_names is not None and str(user_id or "").strip():
        wanted_names |= _connected_read_tools(str(user_id).strip())

    def wanted(spec: Any) -> bool:
        # A tool the model cannot have the input for is not offered at all: the
        # contact tools need a client-supplied snapshot the model must never invent.
        if not getattr(spec, "model_facing", True):
            return False
        if wanted_names is not None and spec.name not in wanted_names:
            return False
        # A connector the user has not connected is NOT filtered out any more. The
        # executor answers with "connect it in Plugins", which is a usable reply;
        # hiding the tool made the model say it had no access to something the
        # product does. Approval for the write tools is enforced at dispatch.
        return True

    declarations = [tool_declaration(spec) for spec in TOOL_SPECS if wanted(spec)]

    # One email tool with an action, for the same reason as GitHub: eleven near-identical names
    # for one thing, and 1,586 tokens on every round. The eleven handlers are untouched and still
    # resolve by name; see app/user/plugins/inbuilt/emails/declaration.py.
    if full or email_tool.TOOL_NAME in (wanted_names or set()):
        declarations.append(
            email_tool.declaration(
                {
                    name: definition
                    for declaration in EMAIL_TOOL_DECLARATIONS
                    for name, definition in (declaration.get("parameters") or {}).get("properties", {}).items()
                }
            )
        )

    if wanted_names is None or "search_web" in wanted_names:
        declarations.append(dict(SEARCH_WEB_DECLARATION))

    # The sandbox is offered to the model only when an operator has turned it on. Running
    # code is a capability a deployment has to opt into, not a default: the runner is
    # bounded, but a user who can run code can also probe what the box can reach.
    if _sandbox_offered() and (wanted_names is None or "execute_python_snippet" in wanted_names):
        declarations.append(dict(_SANDBOX_DECLARATION))

    # A ceiling on what one message may carry. Without it a message that mentions three
    # families would send forty declarations and pay for all of them on every round. The
    # always-on set is first in the list, so the cap can only ever drop family tools.
    if wanted_names is None:
        return declarations

    return declarations[:_MAX_DECLARATIONS]


def _find_tools_result(query: str, user_id: str = "") -> dict[str, Any]:
    """Run find_tools: search the catalogue and report what can be called next.

    Only tools the model would actually be given are reported, so a discovery never
    promises something the connector filter then refuses.
    """
    return find_tools_payload(query, limit=_FIND_TOOLS_LIMIT)


# The executor's reasons are written for whoever reads a log. Some of them reached the model
# verbatim - "connector is not connected for this user" - and the model repeated them to a person
# who had no idea what a connector is or where to connect one. One place turns the internal
# wording into something actionable, so every tool benefits.
_TOOL_FAILURE_MESSAGES: tuple[tuple[str, str], ...] = (
    (
        "connector is not connected",
        "This account has not connected that service yet. Open Plugins, connect it, then ask again.",
    ),
    (
        "github is not connected",
        "GitHub is not connected to this Sankalp account yet. Open Plugins, connect GitHub, then ask again.",
    ),
    (
        "no email account is connected",
        "No email account is connected to this Sankalp account yet. Open Plugins, connect Gmail or Zoho Mail, then ask again.",
    ),
    (
        "scope does not allow",
        "The saved authorization does not cover that. Open Plugins and reauthorize with the wider scope.",
    ),
    (
        "authorization has expired",
        "The saved authorization has expired. Open Plugins and reauthorize.",
    ),
    (
        "authenticated user is required",
        "Please sign in to Sankalp again, then retry.",
    ),
)


def human_tool_failure(output: str) -> str:
    """The executor's reason, said in a way a person can act on."""
    text = str(output or "")
    folded = text.casefold()
    for needle, message in _TOOL_FAILURE_MESSAGES:
        if needle in folded:
            return message
    if folded.startswith("tool error: "):
        return text[len("Tool error: "):]
    return text


def _core_payload(spec: Any, arguments: dict[str, Any]) -> str:
    """Turn model arguments into the string payload a core executor expects."""
    if getattr(spec, "payload_style", "json") == "text":
        for key in _TEXT_ARG_KEYS:
            if key in arguments:
                return str(arguments[key])
        # The backend injects these before the payload is built, and the fallback below used to
        # hand the first string it found to the tool. So text_stats with no text received the
        # user's id and reported "2 characters" - and any text-style tool with no recognised key
        # would have been given the authenticated identity as its input.
        injected = {
            "user_id",
            "conversation_id",
            "approval_token",
            "client_turn_id",
            "original_message",
        }
        for key, value in arguments.items():
            if key in injected or str(key).startswith("_"):
                continue
            if isinstance(value, str):
                return value
        return ""
    return json.dumps(arguments, ensure_ascii=False, separators=(",", ":"))


def _first_token(approval_tokens: Iterable[str] | None) -> str:
    for token in approval_tokens or ():
        if isinstance(token, str) and token.strip():
            return token.strip()
    return ""


async def dispatch_tool(
    user_id: str,
    conversation_id: str,
    name: str,
    arguments: dict[str, Any],
    *,
    original_message: str = "",
    approval_tokens: Iterable[str] | None = None,
) -> dict[str, Any]:
    """Run one model-chosen tool and return a JSON-able result for the model."""

    # One GitHub tool with an action, expanded before anything looks at the name.
    #
    # This used to sit further down, after the supervisor route lookup - so a call to `github`
    # found no supervisor route and fell through to the plugin, which does not scrub. The
    # supervisor is what strips home paths, credentials, JWTs and private keys out of a response
    # and truncates a large diff; skipping it sent GitHub's raw payload to the model.
    name, arguments, _action, failure = resolve_collapsed(name, arguments)
    if failure is not None:
        return failure

    route = _GITHUB_SUPERVISOR_ROUTES.get(name)
    if route is not None:
        # Through agent 11, which validates the call, keeps the token out of every structure it
        # returns, scrubs home paths and credentials out of the payload and truncates a large diff
        # at 10k characters. The plugin path stays for the tools the supervisor does not declare.
        from app.user.plugins.inbuilt.github import supervisor as github_supervisor

        supervisor = github_supervisor
        agent_tool, mapping = route

        mapped = {
            target: arguments[source]
            for source, target in mapping.items()
            if arguments.get(source) not in (None, "")
        }
        if "repo" not in mapped:
            hint = arguments.get("repository_hint")
            if hint not in (None, ""):
                mapped["repo"] = hint

        outcome = await supervisor.validate_and_execute(
            supervisor.GitHubToolCall(agent_tool, mapped),
            user_id=user_id,
        )
        envelope = supervisor.envelope(outcome)

        if envelope["status"] == "success":
            # The supervisor's own text is the answer for this call. Without it the model was handed
            # raw fields, reshaped them, and a numbered list arrived as a paragraph - or, worse, was
            # replaced by a sentence the model made up.
            _scrubbed = str(getattr(outcome, "sanitized_output", "") or "")
            return {
                "ok": True,
                "result": envelope["payload"]["data"],
                "sanitized_text": _scrubbed,
                "text": _scrubbed,
            }

        return {
            "ok": False,
            "code": str(getattr(outcome, "error_code", "") or "GITHUB_ERROR"),
            "message": str(getattr(outcome, "error_message", "") or "The GitHub request could not be completed."),
        }

    if name in _EMAIL_TOOL_NAMES:
        from app.user.plugins.inbuilt.emails.shared.email_tools import execute_email_tool

        return await execute_email_tool(
            user_id, conversation_id, name, arguments, original_message=original_message
        )

    if name == "execute_python_snippet":
        # Through agent 15: it checks the shape of the code against an AST whitelist, runs it
        # in a child process with CPU and memory limits, and reports a killed child as a
        # timeout rather than as a crash.
        from app.tools.coding import sandbox as code_sandbox

        sandbox = code_sandbox
        outcome = sandbox.validate_and_execute(
            sandbox.SandboxToolCall("execute_python_snippet", {"code": str(arguments.get("code") or "")})
        )
        envelope = sandbox.envelope(outcome)

        return {
            "ok": envelope["status"] == "success",
            "result": envelope["payload"],
            "code": str(getattr(outcome, "error_code", "") or "") if envelope["status"] != "success" else "",
            "message": str(getattr(outcome, "error_message", "") or ""),
        }

    if name in _GITHUB_TOOL_NAMES:
        from app.user.plugins.inbuilt.github.chat_tools import _execute_github_tool

        return await _execute_github_tool(user_id, name, arguments)

    if name == "search_web":
        # An empty query is the caller's problem, not the search provider's. It came back as
        # "The web search could not be completed", which reads as an outage and tells the model
        # nothing about what to change.
        query = str(arguments.get("query") or "").strip()
        if not query:
            return {
                "ok": False,
                "code": "SEARCH_EMPTY_QUERY",
                "message": "There is nothing to search for. Say what to look up, in a few words.",
            }
        arguments = {**arguments, "query": query}
        # Through agent 14, not around it. The supervisor owns the perimeter - it drops
        # private hosts, strips tracking parameters, purifies HTML and truncates at a
        # sentence boundary - and running the search here instead would leave all of that
        # guarding a path nobody uses.
        from app.tools.web_research import supervisor as web_supervisor
        from app.tools.web_research.tools import SearchWebToolCall, execute_search_web_call

        supervisor = web_supervisor
        # The supervisor reads an iterable of results, so the wrapper hands it the list and
        # remembers the status separately - the status is what the error message is chosen by.
        searched = {"status": "ok"}

        async def _search(query: str, limit: int = 5) -> Any:
            outcome = await execute_search_web_call(
                SearchWebToolCall(query=query, model_content={})
            )
            searched["status"] = str(getattr(outcome, "status", "error"))
            return getattr(outcome, "results", []) or []

        call = supervisor.WebToolCall(
            "web_search",
            {"query": str(arguments.get("query") or "").strip()},
        )
        outcome = await supervisor.validate_and_execute(call, searcher=_search)
        envelope = supervisor.envelope(outcome)

        if envelope["status"] == "success":
            return {
                "ok": True,
                "result": {
                    "status": "ok",
                    "results": envelope["payload"]["data"],
                },
            }

        # The search's own status is the specific truth about why it failed; the supervisor's
        # code describes its view of the same event and is the fallback for a refused query.
        status = str(searched["status"] or "")
        code = status if status and status != "ok" else str(getattr(outcome, "error_code", "") or "FAILED")
        message = SEARCH_RESULT_MESSAGES.get(status, SEARCH_FAILED)
        return {"ok": False, "code": f"SEARCH_{code.upper()}", "message": message}

    spec = get_tool_spec(name)
    if spec is None:
        return {
            "ok": False,
            "code": "UNKNOWN_TOOL",
            "message": UNKNOWN_TOOL,
        }

    # A data-changing tool is a proposal until a server-issued approval arrives.
    # The GitHub writes hold the proposal themselves (and store it, so the user's
    # CONFIRM can replay it), so they are not refused here; every other
    # approval-required tool is refused until a valid token is presented.
    if spec.requires_approval and name not in _HOLDING_WRITE_TOOLS:
        decision = decide_tool(name, approval_tokens=approval_tokens, user_id=user_id)
        if not decision.allowed:
            return {
                "ok": False,
                "code": "APPROVAL_REQUIRED",
                "message": APPROVAL_REQUIRED,
            }

    payload_arguments = dict(arguments)
    # The authenticated identity is injected by the backend, never by the model.
    #
    # setdefault was wrong here, and the comment above it was right: a model that supplied
    # "user_id": "someone-else" kept its value, because setdefault only fills a key that is absent.
    # Connector code reads user_id out of the payload, so that is identity spoofing - reachable by
    # anything that can get text into a prompt, including an email body.
    if user_id.strip():
        payload_arguments["user_id"] = user_id
        # A GitHub write that needs confirmation is stored against the
        # conversation, so the confirmation can find it again.
        payload_arguments["conversation_id"] = conversation_id
    # The user's own message decides whether an explicit write request still needs a
    # confirmation. It is the user's wording, never the model's.
    if original_message.strip():
        payload_arguments.setdefault("original_message", original_message)
    if name in _TOKEN_IN_PAYLOAD:
        token = _first_token(approval_tokens)
        if token:
            payload_arguments.setdefault("approval_token", token)

    payload = _core_payload(spec, payload_arguments)
    result = await run_tool_async(name, payload, user_id=user_id)
    if not result.safe:
        return {"ok": False, "code": "TOOL_FAILED", "message": human_tool_failure(result.output)}
    try:
        data: Any = json.loads(result.output)
    except (TypeError, ValueError):
        data = result.output
    # A held write already produced the user-facing proposal and stored itself for
    # the confirmation, so return it as-is rather than burying it under ok:true.
    if isinstance(data, dict) and data.get("code") in {"APPROVAL_REQUIRED", "APPROVAL_UNAVAILABLE"}:
        return data
    return {"ok": True, "result": data}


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

    Returns None when Groq is not configured, so the caller re-raises the original error
    rather than inventing a reply.
    """

    from app.ai.gateway.groq_service import generate_groq_reply, groq_available

    if not groq_available():
        return None

    # A fallback must never turn an empty or failed tool run into a fake answer.
    executed = tuple(
        (name, output) for name, output in executed
        if _successful_tool_result(output)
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
        return await generate_groq_reply(
            message,
            history=history,
            document_context=document_context,
            extra_system_instruction=extra_system_instruction,
        )
    except Exception:
        logger.warning("Groq fallback failed inside the tool loop", exc_info=True)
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
        f"{name}: {output[:2000]}" for name, output in executed[-4:]
    )
    try:
        verdict = await generate_gemini_function_call_reply(
            f"Tool results:\n{evidence}\n\nAnswer to check:\n{answer}",
            **{
                **shared,
                # An empty list raises "at least one function declaration is required", so this check
                # never ran: every turn logged the error and kept the unchecked answer. It needs a
                # declaration to make the call, and max_tool_rounds 0 means it can never use one.
                "tool_declarations": [_NO_TOOL_DECLARATION],
                "extra_system_instruction": _VERIFY_PROMPT,
                "max_tool_rounds": 0,
            },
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


async def run_tool_loop(
    user_id: str,
    conversation_id: str,
    message: str,
    history: list[tuple[str, str]] | None = None,
    approval_tokens: Iterable[str] | None = None,
    extra_system_instruction: str = "",
    surface: str = "api",
) -> str | None:
    """Run the unified tool loop.

    Returns the model's grounded answer when it used a tool, or ``None`` when it
    chose no tool (so the caller can fall back to the plain answer path).
    """
    if not model_tools_enabled() or not _gemini_backend_enabled() or not message.strip():
        return None

    from app.ai.gateway.gemini_service import (
        ModelBusyError,
        generate_gemini_function_call_reply,
    )

    tokens = tuple(approval_tokens or ())
    write_done = {"value": False}
    # Once an external write has been attempted, the same invocation cannot be
    # re-executed during this turn, even if Gemini/Groq repeats the tool call.
    # One row per turn, written at the end whatever happened. Every surface comes through this
    # function, so this is the one place a trace can be complete.
    trace = TurnTrace(user_id=user_id, conversation_id=conversation_id, surface=surface)
    attempts = tool_breaker.TurnAttempts()
    declared_count = len(model_tool_declarations(user_id, full=True))
    trace.tools_offered = declared_count

    # This is request-scoped protection, not cross-request durable idempotency.
    attempted_writes: set[tuple[str, str]] = set()
    # Tools the model asked for with find_tools, so later rounds can call them.
    # No keyword decides anything here. The model is given the whole catalogue and chooses.
    # Two things used to run before it: a family lookup that picked which tools it saw from the
    # message's words, and an automatic find_tools call when no family matched. Both were the
    # same mistake - a regex guessing at intent - and both are gone.

    def declarations() -> list[dict[str, Any]]:
        """What the model is offered right now.

        Called once per round by the provider, so a tool discovered in round one is
        callable in round two without re-sending the catalogue.
        """
        # The whole catalogue, every round.
        #
        # This used to be a keyword filter: the message's English words chose which twelve of
        # forty-two tools the model saw, to save about 4,400 tokens a round. It saved the tokens
        # and cost the answer - "ನನ್ನ ಮೇಲ್ ಚೆಕ್ಕ್ ಮಾಡು" matches none of the English keywords, so
        # a Kannada speaker asking about their email got no email tool at all and was answered
        # from memory. The product's promise is twenty-two Indian languages; a filter that only
        # reads English breaks it for the people it was built for.
        #
        # The catalogue is sent in full now. It costs more per round and it is the difference
        # between a tool the model can use and one it never sees.
        offered = model_tool_declarations(user_id, full=True)

        # And the person's own MCP servers, declared the same way as everything else.
        #
        # Nothing here reads the message. The model is told what exists and chooses - which is the
        # only version of this that works for a Kannada question, or for a tool nobody thought to
        # write a keyword for.
        offered.extend(mcp_tools.declarations_for(user_id))
        return offered

    # Every tool result, in order, kept so the fallback can answer from what was actually
    # found instead of guessing. Before this, a Gemini failure mid-loop meant the tool had
    # run, the data existed, and the user got nothing.
    executed: list[tuple[str, str]] = []

    async def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        # A tool from a person's own MCP server. Dispatched before anything else, because
        # resolve_collapsed knows only the built-in names and would rewrite it.
        if name.startswith(MCP_PREFIX):
            answer = await mcp_tools.call(user_id, name, arguments)
            executed.append((name, json.dumps(answer, ensure_ascii=False)[:2000]))
            return answer

        # The action is resolved before anything keys off the name. One `github` tool covers
        # seventeen capabilities, and a breaker keyed on "github" would open for all of them
        # because three branch reads failed - skipping a repository list that would have worked.
        requested = name
        name, arguments, action, failure = resolve_collapsed(name, arguments)
        if failure is not None:
            executed.append((name, json.dumps(failure, ensure_ascii=False)))
            return failure

        # A tool that failed repeatedly is skipped, and the model is told why. Without this a
        # connector that is down costs a round and a provider request on every attempt.
        if name != "find_tools" and tool_breaker.is_open(user_id, name):
            skipped = {
                "ok": False,
                "code": "TOOL_SKIPPED",
                "message": tool_breaker.skip_message(name),
            }
            executed.append((name, json.dumps(skipped, ensure_ascii=False)))
            return skipped
        # The same tool failing twice in one turn is a loop, not a recovery.
        if name != "find_tools" and attempts.exhausted(name):
            stopped = {
                "ok": False,
                "code": "TOOL_RETRY_EXHAUSTED",
                "message": (
                    f"{tool_breaker._spoken(name)} has already failed twice in this turn. "
                    "Do not call it again. "
                    "Tell the user what is needed, or answer from what you already have."
                ),
            }
            executed.append((name, json.dumps(stopped, ensure_ascii=False)))
            return stopped
        if name == "find_tools":
            result = _find_tools_result(str(arguments.get("query") or ""), user_id)
            return result
        if name in _EMAIL_WRITE_TOOLS and write_done["value"]:
            denied = {
                "ok": False,
                "code": "MULTIPLE_WRITES_BLOCKED",
                "message": "One email-changing operation is already pending for this message. Ask the user before starting another.",
            }
            executed.append((name, json.dumps(denied, ensure_ascii=False)))
            return denied
        spec = get_tool_spec(name)
        if spec is not None and spec.risk == "write":
            fingerprint = (
                name,
                json.dumps(arguments, sort_keys=True, separators=(",", ":"), default=str),
            )
            if fingerprint in attempted_writes:
                denied = {
                    "ok": False,
                    "code": "DUPLICATE_WRITE_BLOCKED",
                    "message": "This write was already attempted during this request. Verify its outcome before retrying.",
                }
                # The model's second call was refused. Record that refusal so
                # a final "both succeeded" response cannot pass grounding checks.
                executed.append((name, json.dumps(denied, ensure_ascii=False)))
                return denied
            # Record *before* dispatch: a network timeout does not mean the
            # remote provider failed to apply a write.
            attempted_writes.add(fingerprint)

        # The trace records the action, not only the tool. With one `github` covering seventeen
        # capabilities, "github" alone cannot tell a failing branch read from a failing merge.
        trace.chose(f"{requested}:{action}" if action else name)
        result = await dispatch_tool(
            user_id,
            conversation_id,
            name,
            arguments,
            original_message=message,
            approval_tokens=tokens,
        )
        # A caller-side refusal is not the tool being down. Counting it opened the breaker after three
        # typos, and the breaker then told the model to say the service was not responding - over a
        # tool that had answered every call with the reason. Only a failure of the tool itself counts.
        _caller_side = str(result.get("code") or "") in {
            "INVALID_ARGUMENT",
            "MISSING_ARGUMENTS",
            "UNKNOWN_TOOL",
            "APPROVAL_REQUIRED",
            "APPROVAL_UNAVAILABLE",
        }
        if result.get("ok"):
            tool_breaker.record_success(user_id, name)
        else:
            reason = str(result.get("message") or result.get("code") or "tool failed")
            trace.failed(reason)
            if not _caller_side:
                tool_breaker.record_failure(user_id, name)
            attempts.failed(name)
            # The failure goes back as the tool's result, with a sentence saying what to do
            # instead. Handing back the raw error let the model repeat the same call.
            result = dict(result)
            result["message"] = tool_breaker.retry_hint(name, reason)
        if name in _EMAIL_WRITE_TOOLS and result.get("ok") is True:
            write_done["value"] = True
        # A tool that says how its answer should read is believed. The model is asked to pass the text
        # on, not to reshape it: a list that arrives as a paragraph is a list somebody has to count, and
        # the tool knows its own shape better than a model reading raw fields does.
        shown = result.get("text") if isinstance(result, dict) else None
        try:
            executed.append((name, (shown or json.dumps(result, ensure_ascii=False))[:4_000]))
        except (TypeError, ValueError):
            executed.append((name, str(result)[:4_000]))
        return result

    # The instruction and the version that produced it, read fresh each turn so a rollback
    # written to the override file takes effect on the next message rather than a redeploy.
    _prompt_text, _prompt_version = prompt_registry.instruction_with_version(
        _UNIFIED_SYSTEM_INSTRUCTION, extra_system_instruction
    )
    trace.prompt_version = _prompt_version

    _shared = dict(
        history=history,
        # A callable, not a list: the provider asks for the declarations each round so
        # a tool found with find_tools becomes callable immediately.
        tool_declarations=declarations,
        execute_tool=execute_tool,
        # The prompt carries a version, and the version goes in the trace. Without it a
        # regression cannot be attributed: the answer got worse and nothing says whether the
        # model, the tools or the words changed.
        extra_system_instruction=_prompt_text,
        # AUTO, always: the model decides whether the question needs a tool. "ANY" forced one
        # on every message a regex thought looked like an action.
        tool_mode="AUTO",
        return_none_when_no_tool=True,
        # When the model chooses no tool, its own words are the answer. The alternative was an
        # error message about mailbox verification, which is what a user asking "what is 2+2"
        # could be shown.
        reuse_first_text_when_no_tool=True,
        # The round cap, passed explicitly rather than left to each provider's default.
        # Both providers already clamp it (1..6); naming it here is what makes it one
        # policy for both instead of two defaults that happen to agree today.
        max_tool_rounds=_max_tool_rounds(),
        # Rounds are counted where they happen. The provider owns the loop, so it reports each
        # model call; the trace records the highest number it hears, not a guess.
        on_round=trace.reached_round,
    )
    def _record_usage() -> None:
        # The provider reports tokens per call and observability adds them per span; the trace
        # reads them back here, once, when the turn is over.
        try:
            from app.ai.gateway.observability import current_model_usage

            trace.record_usage(*current_model_usage())
        except Exception:  # never let accounting break a reply
            pass

    try:
        answer = await generate_gemini_function_call_reply(message, **_shared)
        _record_usage()

        # A provider that answers with nothing has not answered. Returning None handed the caller
        # a value it cannot put in a reply, and the trace recorded it as an ordinary turn with no
        # tool - so an empty response counted as a success in the health report.
        # A turn that used no tool, when tools were offered, gets one more chance with a nudge.
        #
        # This is the gap the keyword router used to cover: the model may answer a question about
        # the user's own repository, inbox or account from memory, and it will do so fluently -
        # "your repo has 3 branches: main, develop, feature/login". Nothing forced it to look.
        #
        # One retry, only on a no-tool turn, and only when there were tools to call. No keyword
        # decides anything: the same model, with the same catalogue, is told plainly that a fact
        # about the user's data has to come from a tool. If it still answers without one, that
        # answer is the user's - the loop does not get to call the model a liar on its own.
        if (
            not executed
            and declared_count > 0
            and not getattr(trace, "_retried_no_tool", False)
            and _asserts_specifics(answer)
        ):
            trace._retried_no_tool = True
            nudge = (
                "\n\nBefore answering: if this needs a fact about the user's own repositories, "
                "email, calendar or account, call the tool and use what it returns. If it does "
                "not, answer directly."
            )
            try:
                # No round_trip() here: the provider reports its own rounds through on_round.
                retried = await generate_gemini_function_call_reply(
                    message, **{**_shared, "extra_system_instruction": _prompt_text + nudge}
                )
                if executed and (retried or "").strip():
                    answer = retried
            except Exception:
                logger.warning("the no-tool retry failed; using the first answer", exc_info=True)

        if not (answer or "").strip():
            trace.failed("the model returned no text")
            trace.close("model_failed")
            return (
                "The model returned nothing for that. Try asking again, or put it another way."
            )

        # Only a failed WRITE discards the model's answer. The rule is "no unverified action is
        # reported as complete" - and it was firing for a failed read too, so a user who asked
        # 1/0 got the model's correct "the calculator could not do that" thrown away and replaced
        # with a canned sentence about a tool operation.
        failed_writes = [
            name
            for name, output in executed
            if not _successful_tool_result(output)
            # A write waiting for approval is not a write that failed. Counting it as one replaced
            # the confirmation question with a developer sentence on every held action.
            and not _is_awaiting_approval(output)
            and (get_tool_spec(name) is None or getattr(get_tool_spec(name), "risk", "") == "write")
        ]
        # Only when a tool ran, and only after the answer survived the write check. This is the
        # one thing that can tell a real number from an invented one in the same sentence.
        # Only when a tool actually returned something. A turn whose only tool failed has no
        # result to check the answer against, so the call would be spent asking a model to verify
        # against nothing - and it still ran, on every failed connector call.
        succeeded = [name for name, output in executed if _successful_tool_result(output)]
        if succeeded and not failed_writes:
            checked = await _verify_against_tools(
                answer, executed, shared=_shared
            )
            if checked != answer:
                trace.failed("the answer was corrected against the tool results")
                answer = checked

        if failed_writes:
            trace.failed(f"{failed_writes[0]} did not complete")
            trace.close("tool_failed")
            return "The tool operation failed or was incomplete. No unverified action is reported as complete."

        if executed and not all(_successful_tool_result(output) for _, output in executed):
            trace.close("tool_failed")
            return answer
        trace.close("ok" if executed else "no_tool")
        return answer
    except ModelBusyError:
        # If Gemini fails before executing a tool, Groq must receive the same
        # declarations and secure dispatcher, not a tool-free text prompt.
        if not executed:
            from app.ai.gateway.groq_service import groq_available
            from app.ai.gateway.groq_tool_service import generate_groq_function_call_reply
            if not groq_available():
                trace.close("model_failed")
                raise
            # No round_trip() here. It was removed when the provider took over counting rounds,
            # and this call kept raising AttributeError - which the catch-all below then swallowed
            # by running the fallback a second time, so the tests passed and this path was dead.
            answer = await generate_groq_function_call_reply(message, **_shared)
            # The check has to run here too. It was only in the Gemini path, so a fallback answer
            # written from tool results - exactly the answer most likely to be padded - was the
            # one answer nothing verified.
            if executed:
                checked = await _verify_against_tools(answer, executed, shared=_shared)
                if checked != answer:
                    trace.failed("the answer was corrected against the tool results")
                    answer = checked
            trace.close("ok" if executed else "no_tool")
            return answer
        if any(not _successful_tool_result(output) for _, output in executed):
            trace.close("tool_failed")
            return "The tool operation failed or was incomplete. No unverified action is reported as complete."
        # Gemini is at its limit. The tools may already have run, so the answer is written from
        # what they returned rather than from nothing: dropping the results here is what made a
        # fallback answer look like the assistant had never looked anything up.
        answer = await _answer_from_tool_results(
            message,
            executed=tuple(executed),
            history=history,
            extra_system_instruction=extra_system_instruction,
        )

        if answer is None:
            trace.close("model_failed")
            raise

        # Same check as the other two paths: this answer was written from tool results too.
        checked = await _verify_against_tools(answer, executed, shared=_shared)
        if checked != answer:
            trace.failed("the answer was corrected against the tool results")
            answer = checked

        trace.close("ok")
        logger.warning(
            "tool loop fell back to Groq after %d tool result(s): %s",
            len(executed),
            message[:60],
        )
        return answer
    except Exception:
        # Any other failure still gets a row - a provider crash is the turn most worth being able
        # to see afterwards, and it used to be the one turn that wrote nothing.
        #
        # But this must not swallow the fallback: written as a bare catch-all it caught Gemini's
        # failure before the ModelBusyError handler could hand the turn to Groq, and the fallback
        # stopped happening at all. So the fallback is tried here too, and only a turn where Groq
        # also cannot answer is recorded as failed.
        failure = type(sys.exc_info()[1]).__name__
        try:
            from app.ai.gateway.groq_service import groq_available
            from app.ai.gateway.groq_tool_service import generate_groq_function_call_reply

            if groq_available():
                # The provider reports its own rounds; there is no round_trip() to call here.
                answer = await generate_groq_function_call_reply(message, **_shared)
                if (answer or "").strip():
                    trace.close("ok" if executed else "no_tool")
                    logger.warning("tool loop fell back to Groq after %s", failure)
                    return answer
        except Exception as fallback_error:
            logger.warning("the Groq fallback also failed", exc_info=True)
            # Both providers are down. The reason should say so, and say which error came from
            # which - "RuntimeError" alone does not tell an operator where to look.
            failure = f"gemini: {failure}; groq: {type(fallback_error).__name__}"

        trace.failed(failure)
        trace.close("model_failed")
        raise
