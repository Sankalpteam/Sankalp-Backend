import json

import pytest

from app.ai.execution import tool_loop
from app.ai.execution.approval import issue_approval_token
from app.ai.execution.tools import ToolResult


@pytest.mark.asyncio
async def test_dispatch_routes_github_tools(monkeypatch) -> None:
    seen = {}

    async def fake(user_id, name, arguments):
        seen["call"] = (user_id, name, arguments)
        return {"ok": True, "result": {"repositories": []}}

    monkeypatch.setattr("app.plugins.github.chat_tools._execute_github_tool", fake)

    result = await tool_loop.dispatch_tool("u1", "c1", "github_list_repositories", {"per_page": 5})
    assert result["ok"] is True
    assert seen["call"][1] == "github_list_repositories"


@pytest.mark.asyncio
async def test_dispatch_routes_email_tools(monkeypatch) -> None:
    seen = {}

    async def fake(user_id, conversation_id, name, arguments, *, original_message=""):
        seen["call"] = (user_id, conversation_id, name, original_message)
        return {"ok": True, "result": {}}

    monkeypatch.setattr("app.plugins.email.email_tools.execute_email_tool", fake)

    result = await tool_loop.dispatch_tool(
        "u1", "c1", "search_emails", {"query": "invoice"}, original_message="find my invoice mail"
    )
    assert result["ok"] is True
    assert seen["call"][2] == "search_emails"
    assert seen["call"][3] == "find my invoice mail"


@pytest.mark.asyncio
async def test_dispatch_routes_core_text_tools(monkeypatch) -> None:
    seen = {}

    async def fake_run_tool_async(name, payload, **kwargs):
        seen["call"] = (name, payload)
        return ToolResult(name=name, output="42", safe=True)

    monkeypatch.setattr(tool_loop, "run_tool_async", fake_run_tool_async)

    result = await tool_loop.dispatch_tool("u1", "c1", "calculator", {"expression": "6*7"})
    assert result == {"ok": True, "result": 42}
    assert seen["call"] == ("calculator", "6*7")


@pytest.mark.asyncio
async def test_dispatch_routes_search_web(monkeypatch) -> None:
    from app.web_research.research import ResearchResult
    from app.web_research.tools import SearchWebToolResult

    async def fake_search(call):
        assert call.query == "latest Sankalp news"
        return SearchWebToolResult(
            status="ok", results=(ResearchResult(title="T", url="http://x", snippet="s"),)
        )

    monkeypatch.setattr("app.web_research.tools.execute_search_web_call", fake_search)

    result = await tool_loop.dispatch_tool("u1", "c1", "search_web", {"query": "latest Sankalp news"})
    assert result["ok"] is True
    assert result["result"]["results"][0]["title"] == "T"


@pytest.mark.asyncio
async def test_dispatch_reports_unavailable_search(monkeypatch) -> None:
    from app.web_research.tools import SearchWebToolResult

    async def fake_search(call):
        return SearchWebToolResult(status="unavailable")

    monkeypatch.setattr("app.web_research.tools.execute_search_web_call", fake_search)

    result = await tool_loop.dispatch_tool("u1", "c1", "search_web", {"query": "x"})
    assert result["ok"] is False
    assert result["code"] == "SEARCH_UNAVAILABLE"


@pytest.mark.asyncio
async def test_dispatch_blocks_write_tools_without_approval() -> None:
    result = await tool_loop.dispatch_tool("u1", "c1", "sandbox_execution", {"code": "print(1)"})
    assert result["ok"] is False
    assert result["code"] == "APPROVAL_REQUIRED"


@pytest.mark.asyncio
async def test_dispatch_runs_write_tool_with_valid_approval(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_APPROVAL_SECRET", "s" * 40)
    token = issue_approval_token("u1", "sandbox_execution")

    async def fake_run_tool_async(name, payload, **kwargs):
        return ToolResult(name=name, output=json.dumps({"ran": True}), safe=True)

    monkeypatch.setattr(tool_loop, "run_tool_async", fake_run_tool_async)

    result = await tool_loop.dispatch_tool(
        "u1", "c1", "sandbox_execution", {"code": "print(1)"}, approval_tokens=[token]
    )
    assert result == {"ok": True, "result": {"ran": True}}


@pytest.mark.asyncio
async def test_write_tool_token_is_passed_into_the_payload(monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setenv("INDOONE_APPROVAL_SECRET", "s" * 40)
    # Pretend the GitHub connector is connected and authorized for the write.
    monkeypatch.setattr(
        "app.ai.execution.approval.authorize_tool",
        lambda *args, **kwargs: SimpleNamespace(allowed=True, reason=""),
    )
    token = issue_approval_token("u1", "github_delete_branch")
    seen = {}

    async def fake_run_tool_async(name, payload, **kwargs):
        seen["payload"] = json.loads(payload)
        return ToolResult(name=name, output="{}", safe=True)

    monkeypatch.setattr(tool_loop, "run_tool_async", fake_run_tool_async)

    result = await tool_loop.dispatch_tool(
        "u1",
        "c1",
        "github_delete_branch",
        {"repository": "o/r", "branch": "x", "message": "m"},
        approval_tokens=[token],
    )
    assert result["ok"] is True
    assert seen["payload"]["approval_token"] == token


@pytest.mark.asyncio
async def test_dispatch_rejects_unknown_tools() -> None:
    unknown = await tool_loop.dispatch_tool("u1", "c1", "does_not_exist", {})
    assert unknown["ok"] is False


@pytest.mark.asyncio
async def test_run_tool_loop_is_a_no_op_for_unsupported_backend(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "unsupported")
    assert await tool_loop.run_tool_loop("u1", "c1", "hello") is None


@pytest.mark.asyncio
async def test_run_tool_loop_requires_verified_actions_and_discovers_tools(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "gemini")
    captured = {}

    async def fake_gemini(
        message,
        *,
        history,
        tool_declarations,
        execute_tool,
        extra_system_instruction,
        tool_mode="ANY",
        return_none_when_no_tool=False,
        max_tool_rounds=4,
        reuse_first_text_when_no_tool=False,
    ):
        captured["mode"] = tool_mode
        # A callable: the loop asks each round so discovery can add to it.
        captured["count"] = len(tool_declarations())
        captured["return_none"] = return_none_when_no_tool
        captured["reuse_text"] = reuse_first_text_when_no_tool
        return "done"

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake_gemini
    )

    out = await tool_loop.run_tool_loop("u1", "c1", "list my repositories", history=[])
    # The model decides whether a tool is needed. This used to be a regex over the message:
    # it set tool_mode to "ANY" and forced a call, and if the model then answered without one
    # the user was shown "I couldn't verify..." instead of the answer.
    assert out == "done"
    assert captured["mode"] == "AUTO"
    assert captured["reuse_text"] is True
    # The loop offers the whole catalogue now. It used to narrow to the family the message's
    # English words matched, which meant a Kannada or Hindi message matched nothing and the
    # model saw no tools at all.
    assert captured["count"] == len(tool_loop.model_tool_declarations("u1", full=True))
    assert captured["count"] > 30, "the model should see the catalogue, not a handful"


def test_the_whole_catalogue_is_not_sent_any_more() -> None:
    """Four small declarations, not forty.

    Every declaration is re-sent on every round of every message. The whole
    catalogue measured 41 declarations and about 4,863 tokens; this is the number
    that keeps it from creeping back.
    """
    import json

    declarations = tool_loop.model_tool_declarations("u1")
    names = [item["name"] for item in declarations]

    # search_web left this set deliberately: its declaration is a hundred-odd tokens on
    # every turn, for a tool most messages never need. It is still one find_tools call
    # away, and the instruction now says when to make that call.
    assert names == ["find_tools", "calculator", "text_stats"]
    assert "search_web" not in names
    assert len(json.dumps(declarations)) // 4 < 600


def test_a_discovered_tool_is_offered_on_the_next_round() -> None:
    names = [item["name"] for item in tool_loop.model_tool_declarations("u1", discovered=("read_email",))]

    assert "read_email" in names
    assert "find_tools" in names
    assert "github_list_repositories" not in names


def test_find_tools_finds_the_github_tools() -> None:
    result = tool_loop._find_tools_result("list my github repositories", "u1")

    assert result["ok"] is True
    names = [item["name"] for item in result["result"]["tools"]]
    assert "github_list_repositories" in names


def test_discovery_is_not_hidden_by_a_missing_connector() -> None:
    """The tool is offered even when the connector is not connected.

    Hiding it made the model answer "I don't have access" for something the product
    does, and it had no way to tell the user how to fix it. The executor answers with
    "connect it in Plugins" instead, which is a reply the user can act on.
    """
    result = tool_loop._find_tools_result("list my github repositories", "a-user-with-nothing-connected")

    assert result["ok"] is True
    names = [item["name"] for item in result["result"]["tools"]]
    assert "github_list_repositories" in names


def test_find_tools_says_nothing_matches_a_story() -> None:
    """A writing request needs no tool, and the search says so instead of guessing."""
    result = tool_loop._find_tools_result("write a story about a king", "")

    assert result["ok"] is True
    assert result["result"]["tools"] == []


def test_find_tools_needs_a_query() -> None:
    result = tool_loop._find_tools_result("   ", "u1")

    assert result["ok"] is False
    assert result["code"] == "EMPTY_QUERY"


def test_the_tool_instruction_carries_the_answer_rules() -> None:
    """Every message goes through the tool path now, so it needs the answer rules.

    A festival date or the persona must not depend on which path a message took.
    """
    from app.ai.gateway.ai_rules import ANSWER_SYSTEM_INSTRUCTION, TOOL_SYSTEM_INSTRUCTION

    assert TOOL_SYSTEM_INSTRUCTION.startswith(ANSWER_SYSTEM_INSTRUCTION)
    assert "find_tools" in TOOL_SYSTEM_INSTRUCTION


# ---- a connected connector's read tools are there on the first round ------ #
# Lazy discovery made correctness depend on the model choosing to call find_tools.
# When it did not, the tool existed and the account was connected, and the model still
# answered "no access". The read tools a user reaches for first are now offered up
# front for the connectors that user has actually connected - and only those.


def _declared(user_id: str, monkeypatch, connected: list[str]) -> set[str]:
    monkeypatch.setattr(
        "app.ai.execution.account_context.connected_accounts", lambda _uid: list(connected)
    )
    return {item["name"] for item in tool_loop.model_tool_declarations(user_id)}


def test_a_connected_github_user_is_offered_the_read_tools_first(monkeypatch) -> None:
    declared = _declared("u-connected", monkeypatch, ["github"])

    for name in tool_loop._CONNECTED_READ_TOOLS["github"]:
        assert name in declared
    # The writes are still discovered, never handed over on the first round.
    assert "github_delete_branch" not in declared
    assert "github_merge_pull_request" not in declared


def test_a_user_with_nothing_connected_gets_only_the_always_on_set(monkeypatch) -> None:
    declared = _declared("u-empty", monkeypatch, [])

    assert declared == set(tool_loop.ALWAYS_ON_TOOL_NAMES)


def test_a_connected_email_account_is_offered_the_email_reads(monkeypatch) -> None:
    declared = _declared("u-mail", monkeypatch, ["email"])

    assert {"list_recent_emails", "search_emails"} <= declared


def test_the_first_round_stays_small(monkeypatch) -> None:
    """The point of discovery is the token saving; this must not give it back."""

    declared = _declared("u-both", monkeypatch, ["github", "email"])
    full = {item["name"] for item in tool_loop.model_tool_declarations("u-both", full=True)}

    assert len(declared) <= 14
    assert len(declared) < len(full) / 2


def test_a_store_that_cannot_answer_does_not_break_the_round(monkeypatch) -> None:
    def _boom(_user_id: str) -> list[str]:
        raise RuntimeError("store unavailable")

    monkeypatch.setattr("app.ai.execution.account_context.connected_accounts", _boom)

    declared = {item["name"] for item in tool_loop.model_tool_declarations("u-broken")}

    assert declared == set(tool_loop.ALWAYS_ON_TOOL_NAMES)


def test_an_indian_language_message_sees_the_same_tools_as_an_english_one():
    """The tool list was narrowed by the message's English words.

    "check my unread emails" matched the email family; "ನನ್ನ ಮೇಲ್ ಚೆಕ್ಕ್ ಮಾಡು" matched nothing,
    so a Kannada speaker asking about their inbox was given no email tool and answered from
    memory. The product promises twenty-two Indian languages.
    """
    english = tool_loop.model_tool_declarations("u1", full=True)
    names = {d.get("name") for d in english}

    assert len(english) > 30
    assert "find_tools" in names
    assert "calculator" in names


def test_the_round_ceiling_allows_a_real_task():
    """Six rounds cut the model off mid-task: read, find, open, answer is four before the answer."""
    assert tool_loop._max_tool_rounds() >= 8


def test_an_email_request_in_english_is_recognised():
    """\\bemail\\b does not match "emails", and "mail" was not in the list at all.

    So "check my emails" and "send a mail to ravi" both said no tool was required, the model
    answered from memory, and the user got a guess about their inbox. The Kannada word matched
    and the English one did not.
    """
    from app.ai.execution.tool_intent import requires_tool_result

    for message in (
        "check my emails",
        "check my email",
        "send a mail to ravi",
        "read my inbox",
        "list my repos",
        "ನನ್ನ ಮೇಲ್ ಚೆಕ್ಕ್ ಮಾಡು",
    ):
        assert requires_tool_result(message) is True, message

    for message in ("what is 2+2", "hi", "explain how email works", "ಮೇಲ್ ಎಂದರೆ ಏನು"):
        assert requires_tool_result(message) is False, message


def test_the_tool_loop_has_a_logger():
    """Every error path in the loop called logger.*, and logger was never defined.

    An exception inside the automatic tool lookup raised NameError instead of being logged, so
    the turn crashed rather than falling back.
    """
    assert tool_loop.logger is not None
    assert tool_loop.logger.name


@pytest.mark.asyncio
async def test_the_tool_catalogue_is_cached_server_side(monkeypatch) -> None:
    """Five thousand tokens of tools, identical every round, should not be paid for every round.

    The cache is keyed on the declarations, so one entry serves every conversation offering the
    same tools. When the API refuses, the tools go inline and the refusal is remembered for ten
    minutes instead of being retried on every round.
    """
    import httpx
    from app.ai.gateway import gemini_service as gs

    declarations = [{"name": "calculator", "description": "x", "parameters": {"type": "OBJECT"}}]

    class Fake:
        def __init__(self, status):
            self.status, self.calls = status, 0

        async def post(self, url, headers=None, json=None):
            self.calls += 1
            return httpx.Response(self.status, json={"name": f"cachedContents/c{self.calls}"})

    gs._cache_registry.clear()
    gs._cache_warned = False
    gs._cache_retry_after = 0
    gs._CACHE_ENABLED = True

    client = Fake(200)
    first = await gs._cached_tools_name(client, "k", "m", declarations)
    second = await gs._cached_tools_name(client, "k", "m", declarations)
    assert first and first == second
    assert client.calls == 1, "the second call must reuse the cache, not create another"

    gs._cache_registry.clear()
    gs._cache_retry_after = 0
    refusing = Fake(400)
    assert await gs._cached_tools_name(refusing, "k", "m", declarations) is None
    assert await gs._cached_tools_name(refusing, "k", "m", declarations) is None
    assert refusing.calls == 1, "a refused cache must back off, not retry every round"


def test_a_tool_failure_is_said_in_words_a_person_can_act_on():
    """The executor's reasons are written for a log, and some reached the user verbatim.

    "connector is not connected for this user" was shown to a person who has no idea what a
    connector is. One place translates them.
    """
    from app.ai.execution.tool_loop import human_tool_failure

    assert "Plugins" in human_tool_failure("connector is not connected for this user")
    assert "Plugins" in human_tool_failure("GitHub is not connected for this account")
    assert "Plugins" in human_tool_failure("No email account is connected to this Sankalp account")
    # A reason nobody has translated still reaches the caller, without the internal prefix.
    assert human_tool_failure("Tool error: something odd") == "something odd"


def test_the_calculator_reports_a_number_a_person_recognises():
    """0.1 + 0.2 came back as 0.30000000000000004. It is correct and it reads as broken."""
    from app.ai.execution.tools import _calculate

    assert _calculate("0.1+0.2") == "0.3"
    assert _calculate("0.1*3") == "0.3"
    assert _calculate("100/4") == "25"
    assert _calculate("2+2*10") == "22"


def test_a_schedule_that_means_nothing_is_refused():
    """validate_schedule accepted anything under 512 characters.

    "asdfgh" came back as a valid schedule with enabled: true, so the assistant told the user it
    had been arranged and nothing could ever run.
    """
    from app.capabilities.platform.task_scheduler import validate_schedule

    for good in ("tomorrow 9am", "every Monday 8am", "every 30 minutes", "0 9 * * *", "9:30"):
        assert validate_schedule(good) == good

    for bad in ("asdfgh", "nonsense text", "later"):
        with pytest.raises(ValueError):
            validate_schedule(bad)


def test_a_ragged_csv_is_analysed_instead_of_crashing():
    """A trailing comma is the most ordinary malformed CSV there is.

    "a,b" then "1,2,3" gave a row a None key, and json.dumps(sort_keys=True) compared None with
    str and raised TypeError. The tool returned "< not supported between instances of 'NoneType'
    and 'str'" to the model.
    """
    from app.capabilities.media.data_analysis import analyze_payload

    result = analyze_payload("data.csv", b"a,b\n1,2,3\n4")
    assert result["columns"] == ["a", "b"]
    assert result["rows"] == 2


def test_a_header_only_file_reports_its_columns():
    """A header and no rows has columns. It used to report an empty list."""
    from app.capabilities.media.data_analysis import analyze_payload

    result = analyze_payload("data.csv", b"a,b,c")
    assert result["columns"] == ["a", "b", "c"]
    assert result["rows"] == 0
