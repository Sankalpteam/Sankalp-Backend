"""The prompt carries a version, and a rollback takes effect on the next turn."""

from __future__ import annotations

import json

import pytest

from app.ai.execution import prompt_registry


@pytest.fixture(autouse=True)
def _override(tmp_path, monkeypatch):
    monkeypatch.setenv("INDOONE_MODEL_TOOLS_ENABLED", "true")
    path = tmp_path / "prompts" / "active.json"
    monkeypatch.setattr(prompt_registry, "_OVERRIDE_PATH", path)
    return path


def test_without_an_override_the_code_version_is_in_force() -> None:
    assert prompt_registry.active_version() == prompt_registry._code_version()


def test_a_rollback_takes_effect_without_a_restart(_override) -> None:
    prompt_registry.rollback_to("tools-2026-11-c")

    assert prompt_registry.active_version() == "tools-2026-11-c"
    assert json.loads(_override.read_text())["version"] == "tools-2026-11-c"


def test_clearing_it_returns_to_the_code_version() -> None:
    prompt_registry.rollback_to("tools-2026-11-c")
    prompt_registry.clear_rollback()

    assert prompt_registry.active_version() == prompt_registry._code_version()


def test_a_broken_override_falls_back_instead_of_breaking_chat(_override) -> None:
    """A rollback file that breaks the chat is worse than the prompt it was meant to fix."""
    _override.parent.mkdir(parents=True, exist_ok=True)
    _override.write_text("{ this is not json")

    assert prompt_registry.active_version() == prompt_registry._code_version()


def test_an_empty_version_is_refused() -> None:
    with pytest.raises(ValueError):
        prompt_registry.rollback_to("   ")


def test_the_instruction_carries_its_version() -> None:
    text, version = prompt_registry.instruction_with_version("Base instruction.", "Extra.")

    assert "Base instruction." in text
    assert "Extra." in text
    assert f"Prompt version: {version}." in text


def test_a_turn_records_the_version(monkeypatch, tmp_path) -> None:
    """Without it a regression cannot be attributed to a prompt change."""
    monkeypatch.setenv("INDOONE_CAPABILITY_DB", str(tmp_path / "capabilities.sqlite3"))
    monkeypatch.setattr(prompt_registry, "_OVERRIDE_PATH", tmp_path / "none.json")

    from app.ai.execution import turn_trace
    from app.ai.execution.tool_loop import run_tool_loop

    async def fake(message, **kwargs):
        return "hello"

    monkeypatch.setattr(
        "app.ai.gateway.gemini_service.generate_gemini_function_call_reply", fake
    )

    import asyncio

    asyncio.run(run_tool_loop("u1", "c1", "hi", history=[]))

    row = turn_trace.recent()[0]
    assert row["prompt_version"] == prompt_registry._code_version()


def test_the_version_changes_when_the_wording_does(monkeypatch) -> None:
    """It was a hand-bumped constant with a comment asking for it to be bumped.

    The wording changed twice in one day and the constant did not, so two different prompts
    recorded the same version - and telling them apart is the whole reason the trace has the field.
    """
    before = prompt_registry.active_version()

    monkeypatch.setattr(
        "app.ai.gateway.ai_rules.TOOL_SYSTEM_INSTRUCTION",
        "a different instruction entirely",
    )

    assert prompt_registry.active_version() != before
