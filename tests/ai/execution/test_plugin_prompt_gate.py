"""Plugin prompt gate: when plugin tools are off, plugin tool names must not appear in
the model prompt or voice declarations.
"""

from __future__ import annotations

import pytest

from app.ai.execution import tool_loop
from app.ai.gateway.ai_rules import tool_system_instruction
from app.user.vibe import vibe as vibe_api


def _off(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def test_plugin_tool_names_absent_from_core_prompt_when_off(monkeypatch) -> None:
    _off(monkeypatch)

    prompt = tool_system_instruction()
    for word in ("github", "gmail", "zoho", "instagram", "email", "repository", "branch"):
        assert word not in prompt.lower()


def test_plugin_tool_names_absent_from_voice_declarations_when_off(monkeypatch) -> None:
    _off(monkeypatch)

    names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    for word in ("github", "gmail", "zoho", "instagram"):
        assert word not in names


def test_model_tool_declarations_excludes_plugin_tools_when_off(monkeypatch) -> None:
    _off(monkeypatch)

    declarations = tool_loop.model_tool_declarations("u1", full=True)
    names = [item["name"] for item in declarations]
    assert "search_web" in names
    assert "github_list_branches" not in names


def test_voice_core_tools_match_model_core_tools(monkeypatch) -> None:
    _off(monkeypatch)
    model_names = [item["name"] for item in tool_loop.model_tool_declarations("u1", full=True)]
    voice_names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    assert set(model_names) == set(voice_names)
