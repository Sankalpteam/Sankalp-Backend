"""One email tool with an action, and the eleven handlers still behind it."""

from __future__ import annotations

import pytest

from app.user.plugins.inbuilt.emails import declaration as email_tool
from app.ai.execution.tool_loop import model_tool_declarations
from app.ai.execution.tool_registry import EMAIL_TOOL_DECLARATIONS


@pytest.fixture(autouse=True)
def _model_tools_enabled(monkeypatch):
    """These tests cover the tool plumbing, which is opt-in since PLAN.md."""
    monkeypatch.setenv("INDOONE_MODEL_TOOLS_ENABLED", "true")


def test_the_model_is_offered_one_email_tool() -> None:
    names = [d["name"] for d in model_tool_declarations("", full=True)]

    assert "email" in names
    assert not [name for name in names if name.endswith("_emails") or name.startswith("prepare_email")]


def test_every_action_maps_to_a_real_handler() -> None:
    known = {str(item["name"]) for item in EMAIL_TOOL_DECLARATIONS}
    unknown = sorted(set(email_tool.ACTIONS.values()) - known)

    assert unknown == [], f"actions naming handlers that do not exist: {unknown}"


def test_every_requirement_is_a_parameter_the_tool_offers() -> None:
    """A requirement naming a parameter that is not in the schema is a call that cannot succeed."""
    properties: set[str] = set()
    for item in EMAIL_TOOL_DECLARATIONS:
        properties |= set((item.get("parameters") or {}).get("properties") or {})

    broken = {
        action: [name for name in needed if name not in properties]
        for action, needed in email_tool.REQUIRED.items()
    }
    assert {a: n for a, n in broken.items() if n} == {}


def test_the_schema_is_the_union_of_what_the_eleven_read() -> None:
    """Written out by hand, this is where a parameter goes missing - which is what happened to the
    GitHub schema, where five were lost and a pull request became impossible."""
    needed: set[str] = set()
    for item in EMAIL_TOOL_DECLARATIONS:
        needed |= set((item.get("parameters") or {}).get("properties") or {})

    built = email_tool.declaration({name: {} for name in needed})
    offered = set(built["parameters"]["properties"])

    assert needed <= offered


def test_a_missing_argument_says_which_one() -> None:
    with pytest.raises(email_tool.MissingArguments) as caught:
        email_tool.expand({"action": "send", "to": "a@b.c", "subject": "hi"})

    assert caught.value.missing == ("body",)
    assert "body" in str(caught.value)


def test_an_unknown_action_names_the_options() -> None:
    with pytest.raises(email_tool.UnknownAction) as caught:
        email_tool.expand({"action": "forward"})

    assert "forward" in str(caught.value)
    assert "search" in str(caught.value)


@pytest.mark.asyncio
async def test_a_read_reaches_its_handler(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import tool_loop

    seen = {}

    async def fake_execute(user_id, conversation_id, name, arguments, *, original_message=""):
        seen["call"] = (name, arguments)
        return {"ok": True, "result": {"emails": []}}

    monkeypatch.setattr(
        "app.user.plugins.inbuilt.emails.shared.email_tools.execute_email_tool", fake_execute
    )

    result = await tool_loop.dispatch_tool(
        "u1", "c1", "email", {"action": "search", "query": "invoice"},
        original_message="find my invoice mail",
    )

    assert result["ok"] is True
    assert seen["call"][0] == "search_emails"


def test_a_send_is_a_write_and_a_search_is_not() -> None:
    """Sending, deleting and drafting are held; reading is not."""
    assert {"send", "delete", "delete_draft", "reply", "create_draft"} <= email_tool.WRITE_ACTIONS
    assert not {"search", "read", "list_recent", "count_inbox"} & email_tool.WRITE_ACTIONS


def test_find_tools_returns_a_tool_the_model_can_actually_call() -> None:
    """The index listed the eleven internal names.

    find_tools answered "read an email" with read_email - a name the model cannot call, because
    the catalogue offers `email`. The model would ask for a tool that is not there.
    """
    from app.ai.execution.tool_loop import model_tool_declarations
    from app.ai.execution.tool_search import search_tool_names

    offered = {d["name"] for d in model_tool_declarations("", full=True)}
    internal = {str(item["name"]) for item in EMAIL_TOOL_DECLARATIONS}

    for query in ("read an email", "list recent emails", "search my inbox", "count unread"):
        found = set(search_tool_names(query, limit=5))
        assert not (found & internal), f"{query} returned a hidden name: {found & internal}"
        assert found <= offered


@pytest.mark.asyncio
async def test_the_sandbox_tool_actually_runs_code(monkeypatch, tmp_path) -> None:
    """It was named `sandbox_execution` and ended at build_sandbox_request.

    That function validates the language and returns a description of what would be run - so the
    tool never executed anything, and the AST whitelist, the CPU limit and the no-network rule
    were never reached. Both names reach agent 15's runner now.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))
    monkeypatch.setenv("INDOONE_CHAT_SANDBOX_ENABLED", "true")
    monkeypatch.setenv("INDOONE_APPROVAL_SECRET", "x" * 32)

    from app.ai.execution import tool_loop
    from app.ai.execution.approval import issue_approval_token

    token = issue_approval_token("u1", "sandbox_execution", ttl_seconds=300)
    result = await tool_loop.dispatch_tool(
        "u1", "c1", "sandbox_execution",
        {"code": "print(6 * 7)", "language": "python"},
        original_message="run this", approval_tokens=(token,),
    )

    assert result["ok"] is True
    assert "42" in result["result"]["stdout"]


def test_no_path_forces_a_tool_call() -> None:
    """The keyword flow forced one; so did one fallback that survived its removal.

    `tool_mode="ANY"` tells the model it must call a tool. A reply that needs none - "thanks", or
    a question it can answer from what it already has - still had to pick one, and picked the
    nearest thing. The email plugin's Sarvam fallback kept that after the routers lost it.
    """
    import pathlib

    root = pathlib.Path(__file__).resolve().parents[3] / "app"
    offenders = []
    for path in root.rglob("*.py"):
        text = path.read_text()
        if 'tool_mode="ANY"' in text:
            offenders.append(str(path.relative_to(root)))

    assert offenders == [], f"these force a tool call: {offenders}"


def test_find_tools_is_not_offered() -> None:
    """It searched the catalogue the model is already holding.

    Since the loop started offering every tool on every round, find_tools could only return names
    the model was looking at - at 114 tokens a round, and a whole extra round whenever the model
    took the prompt's advice to call it first.
    """
    from app.ai.execution.tool_loop import model_tool_declarations

    names = {d["name"] for d in model_tool_declarations("", full=True)}

    assert "find_tools" not in names
    assert "search_web" in names


@pytest.mark.asyncio
async def test_the_calculator_does_not_leak_a_python_error(monkeypatch, tmp_path) -> None:
    """An empty expression raised SyntaxError, and ast's own words reached the user.

    "invalid syntax (<unknown>, line 0)" is a message about a parser, not about the sum someone
    asked for.
    """
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))

    from app.ai.execution import tool_loop

    for expression in ("", "   ", "asdf"):
        result = await tool_loop.dispatch_tool(
            "u1", "c1", "calculator", {"expression": expression}, original_message="x"
        )
        message = str(result.get("message") or "")
        assert result["ok"] is False
        assert "invalid syntax" not in message, message
        assert "<unknown>" not in message, message
