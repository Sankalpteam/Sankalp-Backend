"""When plugin tools are off, the model must only see core tools.

This is the prompt-token fix: plugin tool declarations were leaking into core prompts.
"""

from __future__ import annotations

import json

import pytest

from app.ai.execution import tool_loop
from app.ai.gateway.ai_rules import tool_system_instruction


def _off(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def test_model_tool_declarations_excludes_plugin_tools_when_off(monkeypatch) -> None:
    _off(monkeypatch)

    declarations = tool_loop.model_tool_declarations("u1", full=True)
    names = [item["name"] for item in declarations]
    assert "search_web" in names
    assert "web_fetch_page" in names
    assert "weather" in names
    assert "github_list_branches" not in names
    assert "github_list_repositories" not in names
    assert "gmail_send_email" not in names


def test_core_prompt_mentions_nine_tools_and_no_plugins(monkeypatch) -> None:
    _off(monkeypatch)

    prompt = tool_system_instruction()
    assert "You have these tools" in prompt
    assert "weather" in prompt
    for word in ("github", "gmail", "zoho", "instagram", "email", "repository", "branch"):
        assert word not in prompt.lower()


def test_voice_core_tools_match_model_core_tools(monkeypatch) -> None:
    _off(monkeypatch)
    from app.user.vibe import vibe as vibe_api

    model_names = [item["name"] for item in tool_loop.model_tool_declarations("u1", full=True)]
    voice_names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    assert set(model_names) == set(voice_names)


def test_tool_loop_offers_only_core_tools_when_plugins_are_off(monkeypatch) -> None:
    _off(monkeypatch)
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "gemini")
    seen: dict[str, object] = {}

    async def fake_function_reply(message, **kwargs):
        if kwargs.get("max_tool_rounds") == 0:
            return "OK"
        declarations = kwargs["tool_declarations"]()
        seen["names"] = [item["name"] for item in declarations]
        return "It is India time now."

    from app.ai.gateway import gemini_service

    monkeypatch.setattr(
        gemini_service, "generate_gemini_function_call_reply", fake_function_reply
    )

    answer = __import__("asyncio").run(
        tool_loop.run_tool_loop("u1", "c1", "what time is it", history=[])
    )

    assert answer == "It is India time now."
    assert "github" not in seen["names"]
    assert "search_web" in seen["names"]


def test_tool_loop_refuses_plugin_tool_when_plugins_are_off(monkeypatch) -> None:
    _off(monkeypatch)

    result = __import__("asyncio").run(
        tool_loop.dispatch_tool("u1", "c1", "github_list_branches", {})
    )
    assert result["ok"] is False
    assert "not available" in result["message"]
