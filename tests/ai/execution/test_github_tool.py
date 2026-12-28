"""One GitHub tool with an action, and the seventeen handlers still behind it."""

from __future__ import annotations

import json

import pytest

from app.user.plugins.inbuilt.github import declaration as github_tool
from app.ai.execution.tool_loop import model_tool_declarations
from app.ai.execution.tool_registry import TOOL_SPECS


@pytest.fixture(autouse=True)
def _model_tools_enabled(monkeypatch):
    """These tests cover the tool plumbing, which is opt-in since PLAN.md."""
    monkeypatch.setenv("INDOONE_MODEL_TOOLS_ENABLED", "true")


def test_the_model_is_offered_one_github_tool() -> None:
    """Seventeen near-identical names is a choice the model makes on every repository question."""
    names = [d["name"] for d in model_tool_declarations("", full=True)]

    assert "github" in names
    assert not [name for name in names if name.startswith("github_")]


def test_the_seventeen_handlers_still_exist() -> None:
    """They are hidden from the model, not deleted: the dispatcher resolves them by name."""
    by_name = {spec.name: spec for spec in TOOL_SPECS}
    internal = set(github_tool.ACTIONS.values())

    assert internal.issubset(by_name)
    for name in internal:
        assert by_name[name].model_facing is False


def test_every_action_maps_to_a_real_handler() -> None:
    known = {spec.name for spec in TOOL_SPECS}
    unknown = sorted(set(github_tool.ACTIONS.values()) - known)

    assert unknown == [], f"actions naming handlers that do not exist: {unknown}"


def test_the_action_is_removed_before_the_handler_sees_it() -> None:
    """The handlers never took an action, and an unknown key in their payload is a bug."""
    name, arguments = github_tool.expand({"action": "read_file", "path": "a.py", "repository": "o/r"})

    assert name == "github_read_repository_file"
    assert arguments == {"path": "a.py", "repository": "o/r"}
    assert "action" not in arguments


def test_an_unknown_action_is_refused_and_names_the_options() -> None:
    with pytest.raises(github_tool.UnknownAction) as caught:
        github_tool.expand({"action": "launch_rocket"})

    message = str(caught.value)
    assert "launch_rocket" in message
    assert "list_branches" in message


def test_the_catalogue_is_smaller_than_it_was() -> None:
    """The saving this change exists for: 43 declarations and 5,144 tokens down to 27 and 3,507."""
    declarations = model_tool_declarations("", full=True)
    tokens = len(json.dumps(declarations, ensure_ascii=False)) // 4

    assert len(declarations) < 30
    assert tokens < 4_000


@pytest.mark.asyncio
async def test_a_github_call_through_the_tool_reaches_the_handler(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import tool_loop

    seen = {}

    async def fake_execute(user_id, name, arguments):
        seen["call"] = (name, arguments)
        return {"ok": True, "result": {"branches": []}}

    monkeypatch.setattr(
        "app.user.plugins.inbuilt.github.chat_tools._execute_github_tool", fake_execute
    )

    # list_repositories is not one of the three the supervisor routes, so it reaches the plugin.
    result = await tool_loop.dispatch_tool(
        "u1", "c1", "github", {"action": "list_repositories"},
        original_message="list repositories",
    )

    assert result["ok"] is True
    assert seen["call"] == ("github_list_repositories", {})


def test_the_capability_is_one_the_connector_registers() -> None:
    """It said "github.call", which is not a capability the connector knows.

    The collapsed tool takes the expansion path, so the authorization check runs on the internal
    name and this never fired - but a declaration that would fail closed if it were ever used is a
    trap for whoever routes it the ordinary way next.
    """
    from app.ai.execution.connector_authorization import get_connector
    from app.ai.execution.tool_registry import get_tool_spec

    spec = get_tool_spec("github")
    connector = get_connector("github")

    assert spec.capability
    assert connector.allows(spec.capability), spec.capability


@pytest.mark.asyncio
async def test_the_trace_records_the_action_not_only_the_tool(monkeypatch, tmp_path) -> None:
    """One tool covering seventeen capabilities: "github" alone cannot tell them apart."""
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, **kwargs):
        await execute_tool("github", {"action": "list_branches", "repository": "o/r"})
        return "no branches"

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    await run_tool_loop("u1", "c1", "branches?", history=[])

    assert turn_trace.recent()[0]["tool_chosen"] == "github:list_branches"


def test_the_schema_carries_every_parameter_the_handlers_read() -> None:
    """The first version of this schema was written by hand and lost five.

    title, body, create, method and page. create_pull_request could not be called at all without
    title. The union is computed from the seventeen now, so it cannot drift again.
    """
    from app.ai.execution.tool_registry import TOOL_SPECS, get_tool_spec

    needed: set[str] = set()
    for spec in TOOL_SPECS:
        if spec.name.startswith("github_"):
            needed |= set(spec.parameters.get("properties") or {})

    collapsed = set(get_tool_spec("github").parameters["properties"])

    assert needed - collapsed == set(), f"lost parameters: {sorted(needed - collapsed)}"
    assert {"title", "body", "create", "page"} <= collapsed


def test_a_missing_required_argument_says_which_one() -> None:
    """A single JSON schema cannot express per-action requirements, so expand() enforces them."""
    with pytest.raises(github_tool.MissingArguments) as caught:
        github_tool.expand({"action": "create_pull_request", "repository": "o/r", "head": "feat"})

    assert caught.value.missing == ("title",)
    assert "title" in str(caught.value)


def test_every_declared_requirement_is_a_real_parameter() -> None:
    """A requirement naming a parameter the schema does not have is a call that can never succeed."""
    from app.ai.execution.tool_registry import get_tool_spec

    known = set(get_tool_spec("github").parameters["properties"])
    unknown = {
        action: [name for name in needed if name not in known]
        for action, needed in github_tool.REQUIRED.items()
    }
    broken = {action: names for action, names in unknown.items() if names}

    assert broken == {}, f"requirements naming parameters that do not exist: {broken}"


@pytest.mark.asyncio
async def test_one_failing_action_does_not_skip_the_others(monkeypatch, tmp_path) -> None:
    """The breaker keys on the tool name, and one tool now covers seventeen capabilities.

    Keyed on "github", three failed branch reads opened the breaker for every GitHub action - a
    repository list that would have worked was skipped for a minute. The action is resolved before
    the breaker sees the name.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import tool_breaker
    from app.ai.execution.tool_loop import run_tool_loop

    tool_breaker.reset()
    codes: list[tuple[str, str]] = []

    async def fake(message, *, history, tool_declarations, execute_tool,
                   extra_system_instruction, **kwargs):
        for _ in range(3):
            result = await execute_tool("github", {"action": "list_branches", "repository": "o/r"})
            codes.append(("list_branches", str(result.get("code") or "ok")))
        result = await execute_tool("github", {"action": "list_repositories"})
        codes.append(("list_repositories", str(result.get("code") or "ok")))
        return "done"

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    await run_tool_loop("u1", "c1", "branches", history=[])

    assert codes[2] == ("list_branches", "TOOL_RETRY_EXHAUSTED")
    # Attempted, not skipped: the second action has its own breaker key.
    assert codes[3][0] == "list_repositories"
    assert codes[3][1] != "TOOL_SKIPPED"


def test_the_registry_does_not_double_hold_a_write_the_plugin_holds() -> None:
    """The plugin stores the proposal and issues the token; a refusal here leaves CONFIRM nothing
    to replay. The exclusion is derived from the plugin's list so the two cannot disagree."""
    from app.ai.execution.tool_loop import _HOLDING_WRITE_TOOLS
    from app.user.plugins.inbuilt.github.chat_tools import _WRITE_TOOLS

    assert set(_HOLDING_WRITE_TOOLS) == set(_WRITE_TOOLS)


@pytest.mark.asyncio
async def test_the_supervisor_still_scrubs_a_collapsed_call(monkeypatch, tmp_path) -> None:
    """The expansion used to run after the supervisor route lookup.

    So a call to `github` found no route and fell through to the plugin, which does not scrub -
    and the supervisor is what strips home paths, credentials, JWTs and private keys out of a
    response. GitHub's raw payload went to the model.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import tool_loop
    from app.ai.execution.tool_loop import _GITHUB_SUPERVISOR_ROUTES
    from app.user.plugins.inbuilt.github import supervisor as agents

    supervisor = agents
    seen: list[str] = []
    original = supervisor.validate_and_execute

    async def spy(call, *args, **kwargs):
        seen.append(call.tool_name)
        return await original(call, *args, **kwargs)

    monkeypatch.setattr(supervisor, "validate_and_execute", spy)

    routed = {
        "list_branches": "github_list_branches",
        "list_pull_requests": "github_list_pull_requests",
        "get_commit": "github_get_commit",
    }
    for action, internal in routed.items():
        assert internal in _GITHUB_SUPERVISOR_ROUTES
        await tool_loop.dispatch_tool(
            "u1", "c1", "github",
            {"action": action, "repository": "o/r", "sha": "abc"},
            original_message="x",
        )

    # Each action reaches the supervisor at least once, under its own internal name. It may be
    # called more than once per action - the supervisor retries a transient status - so the
    # assertion is about which handlers were reached, not how many times.
    # The supervisor keeps its own names - github_list_prs, not github_list_pull_requests - so
    # the assertion is that each action reached a supervisor handler, not that the name matched.
    assert len(seen) == 3, seen
    assert seen[0] == "github_list_branches"
    assert seen[2] == "github_get_commit"


def test_a_count_reaches_the_handler_whichever_name_the_model_used() -> None:
    """"How many" is `limit` in the supervisor and `per_page` in the plugin.

    The collapsed schema offers both, so the model picks either, and the handler it lands on reads
    only its own. The number was silently ignored and the answer came back with the default count.
    """
    from_limit = github_tool.expand({"action": "list_branches", "limit": 5})[1]
    from_per_page = github_tool.expand({"action": "list_branches", "per_page": 7})[1]

    assert from_limit["per_page"] == 5
    assert from_per_page["limit"] == 7


def test_a_bad_number_is_named_rather_than_blamed_on_github() -> None:
    """`per_page: "abc"` reached int() inside the plugin.

    The ValueError was caught by the handler that reports transport failures, so a typo in the
    arguments came back as "GitHub is not responding right now" - which is not true, and sends the
    user away to retry a call that can never work.
    """
    with pytest.raises(github_tool.BadArgument) as caught:
        github_tool.expand({"action": "list_branches", "repository": "o/r", "per_page": "abc"})

    assert "per_page" in str(caught.value)
    assert "whole number" in str(caught.value)


def test_a_number_sent_as_a_string_is_accepted() -> None:
    """Models send "5" as often as 5, and that is not an error."""
    _name, arguments = github_tool.expand({"action": "list_branches", "per_page": "5"})

    assert arguments["per_page"] == 5


def test_a_required_string_of_spaces_is_not_supplied() -> None:
    """It passed, so a branch named "  " reached GitHub - a name that looks empty and is not."""
    with pytest.raises(github_tool.MissingArguments) as caught:
        github_tool.expand({"action": "create_branch", "repository": "o/r", "branch": "   "})

    assert caught.value.missing == ("branch",)


def test_a_real_value_is_stripped_rather_than_rejected() -> None:
    """Padding is not an error; a name with a trailing space is still that name."""
    _name, arguments = github_tool.expand(
        {"action": "create_branch", "repository": " o/r ", "branch": " feat "}
    )

    assert arguments["repository"] == "o/r"
    assert arguments["branch"] == "feat"


def test_a_list_where_a_name_belongs_is_named() -> None:
    """It reached the URL builder, and the failure came back as a transport problem.

    So the model's shape was blamed on GitHub, which sends the user to retry something that cannot
    work however many times they try.
    """
    with pytest.raises(github_tool.BadArgument) as caught:
        github_tool.expand(
            {"action": "create_branch", "repository": ["o/r"], "branch": "b"}
        )

    message = str(caught.value)
    assert "repository" in message
    assert "single value" in message


@pytest.mark.asyncio
async def test_an_empty_search_says_so(monkeypatch, tmp_path) -> None:
    """It came back as "The web search could not be completed".

    That reads as an outage, and tells the model nothing about what to change - the same family as
    a bad argument blamed on the service.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import tool_loop

    for query in ("", "   "):
        result = await tool_loop.dispatch_tool(
            "u1", "c1", "search_web", {"query": query}, original_message="x"
        )
        assert result["code"] == "SEARCH_EMPTY_QUERY"
        assert "nothing to search for" in result["message"]


@pytest.mark.asyncio
async def test_the_backend_identity_is_never_the_tool_payload(monkeypatch, tmp_path) -> None:
    """text_stats with no text reported "2 characters".

    The backend injects user_id, conversation_id and original_message before the payload is built,
    and the text-style fallback handed the first string it found to the tool. So the tool counted
    "u1" - and any text-style tool with no recognised key would have been given the authenticated
    identity, or the user's message, as its input.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import tool_loop

    result = await tool_loop.dispatch_tool(
        "u1", "c1", "text_stats", {}, original_message="count the words in this"
    )

    assert result["ok"] is True
    assert result["result"]["characters"] == 0
    assert result["result"]["words"] == 0


@pytest.mark.asyncio
async def test_a_model_cannot_choose_the_user_id(monkeypatch, tmp_path) -> None:
    """`setdefault` let the model's value win, and the comment above it said the opposite.

    Connector code reads user_id out of the payload, so a model that supplied "user_id":
    "someone-else" was spoofing an identity - reachable by anything that can get text into a
    prompt, including an email body.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    import json

    from app.ai.execution import tool_loop
    import app.ai.execution.tools as core

    seen: dict[str, str] = {}
    original = core.TOOLS["festival_lookup"]

    def spy(payload: str) -> str:
        seen["payload"] = payload
        return original(payload)

    monkeypatch.setitem(core.TOOLS, "festival_lookup", spy)

    await tool_loop.dispatch_tool(
        "real-user", "c1", "festival_lookup",
        {"festival": "ugadi", "user_id": "attacker", "conversation_id": "evil"},
        original_message="x",
    )

    data = json.loads(seen["payload"])
    assert data["user_id"] == "real-user"
    assert data["conversation_id"] == "c1"
