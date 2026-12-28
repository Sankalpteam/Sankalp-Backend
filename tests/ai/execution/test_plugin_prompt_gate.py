"""Plugin tools stay off and their text does not reach the model when the switch is off."""

from __future__ import annotations

import asyncio
import json

from app.ai.execution import account_context, prompt_registry, tool_loop
from app.ai.execution.request_context import format_rule_line
from app.ai.execution.tool_loop_helpers import resolve_collapsed
from app.ai.gateway import gemini_service, groq_service, groq_tool_service
from app.ai.gateway.ai_rules import tool_system_instruction
from app.ai.gateway.provider_policy import model_tools_enabled


def _off(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def test_default_declarations_are_only_the_three_core_tools(monkeypatch) -> None:
    _off(monkeypatch)

    assert model_tools_enabled() is False
    names = [item["name"] for item in tool_loop.model_tool_declarations("u1", full=True)]
    assert names == ["calculator", "festival_lookup", "current_time", "search_web", "web_fetch_page"]


def test_core_prompt_and_context_have_no_plugin_tool_text(monkeypatch) -> None:
    _off(monkeypatch)
    forbidden = (
        "github", "gmail", "zoho", "instagram", "email",
        "repository", "branch", "plugin", "connector",
    )

    monkeypatch.setattr(account_context, "connected_accounts", lambda _user: ["github", "zoho_mail"])
    prompt = " ".join(
        (
            tool_system_instruction(),
            format_rule_line(),
            account_context.accounts_instruction("u1"),
            gemini_service._SYSTEM_INSTRUCTION,
        )
    ).lower()
    for word in forbidden:
        assert word not in prompt

    layered, _version = prompt_registry.instruction_with_version("Plugin instruction.", "")
    for word in forbidden:
        assert word not in layered.lower()
    assert "You have five tools" in layered


def test_dispatch_blocks_plugin_tool_when_off(monkeypatch) -> None:
    _off(monkeypatch)

    async def must_not_run(*_args, **_kwargs):
        raise AssertionError("plugin tool ran while model tools are off")

    monkeypatch.setattr(tool_loop, "run_tool_async", must_not_run)

    result = asyncio.run(
        tool_loop.dispatch_tool("u1", "c1", "github_list_repositories", {})
    )

    assert result["ok"] is False
    assert result["code"] == "UNKNOWN_TOOL"
    name, _args, _action, failure = resolve_collapsed("search_emails", {"action": "list"})
    assert name == "search_emails"
    assert failure is not None and failure["code"] == "UNKNOWN_TOOL"


def test_mcp_declarations_and_calls_are_off(monkeypatch) -> None:
    _off(monkeypatch)
    from app.user.plugins.mcp import tools as mcp_tools

    monkeypatch.setattr(mcp_tools.servers, "list_for", lambda _user: [{"id": "s1", "name": "demo"}])

    assert mcp_tools.declarations_for("u1") == []
    result = asyncio.run(mcp_tools.call("u1", "mcp__demo_s1__run", {}))
    assert result["ok"] is False
    assert result["code"] == "UNKNOWN_TOOL"


def test_groq_tool_path_sends_core_only_instruction_when_off(monkeypatch) -> None:
    _off(monkeypatch)
    captured: dict[str, object] = {}

    class FakeResponse:
        status_code = 200

        @staticmethod
        def json():
            return {"choices": [{"message": {"role": "assistant", "content": "Hello"}}]}

    class FakeAsyncClient:
        def __init__(self, **_kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def post(self, _url, *, headers, json):
            captured["payload"] = json
            return FakeResponse()

    monkeypatch.setattr(groq_tool_service.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(groq_service, "_get_config", lambda: ("k", "m"))

    async def unused(name, args):
        return {"ok": True}

    reply = asyncio.run(
        groq_tool_service.generate_groq_function_call_reply(
            "hi",
            history=None,
            tool_declarations=tool_loop.model_tool_declarations("u1", full=True),
            execute_tool=unused,
            extra_system_instruction="",
        )
    )

    assert reply == "Hello"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    system = str(payload["messages"][0]["content"]).lower()
    for word in ("github", "gmail", "zoho", "instagram", "email", "repository", "branch", "plugin"):
        assert word not in system
    declared = [item["function"]["name"] for item in payload["tools"]]
    assert declared == ["calculator", "festival_lookup", "current_time", "search_web", "web_fetch_page"]
