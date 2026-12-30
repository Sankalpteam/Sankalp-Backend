"""Voice vibe live: core tools must be offered when plugin tools are off.

This ensures the voice surface does not leak plugin tool names.
"""

from __future__ import annotations

import pytest

from app.user.vibe import vibe as vibe_api


def test_voice_core_tools_match_model_core_tools() -> None:
    from app.ai.execution import tool_loop

    model_names = [item["name"] for item in tool_loop.model_tool_declarations("u1", full=True)]
    voice_names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    assert set(model_names) == set(voice_names)


def test_voice_offers_only_core_tools_when_plugins_are_off(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)
    from app.user.vibe import vibe as vibe_api

    names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    assert "github" not in names
    assert "search_web" in names
