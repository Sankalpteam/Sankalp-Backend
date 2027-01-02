"""current_time: the current date and time in any city or timezone.

The tool is local and key-free, so it is a core tool: offered with the plugin switch
off, on every surface, and in voice.
"""

from __future__ import annotations

import asyncio
import json

import pytest

from app.ai.execution import tool_loop
from app.ai.execution.request_context import language_rule_line
from app.ai.gateway.ai_rules import tool_system_instruction
from app.tools.clock import current_time


def _off(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def test_current_time_is_a_core_declaration_when_plugin_tools_are_off(monkeypatch) -> None:
    _off(monkeypatch)

    declarations = tool_loop.model_tool_declarations("u1", full=True)
    assert [item["name"] for item in declarations] == [
        "calculator", "festival_lookup", "current_time", "unit_convert", "date_calc", "finance_calc", "weather", "search_web", "web_fetch_page",
    ]
    clock = next(item for item in declarations if item["name"] == "current_time")
    assert "place" in clock["parameters"]["properties"]
    assert "required" not in clock["parameters"]


def test_core_prompt_names_current_time_and_supports_any_language(monkeypatch) -> None:
    _off(monkeypatch)

    prompt = tool_system_instruction()
    assert "You have these tools" in prompt
    assert "current_time" in prompt
    for word in (
        "github", "gmail", "zoho", "instagram", "email",
        "repository", "branch", "plugin", "connector",
    ):
        assert word not in prompt.lower()

    assert "whatever that language is" in language_rule_line()


def test_current_time_defaults_to_india(monkeypatch) -> None:
    result = json.loads(current_time(""))

    assert result["timezone"] == "Asia/Kolkata"
    assert result["utc_offset"] == "+05:30"
    assert len(result["time"]) == 5 and result["time"][2] == ":"
    assert len(result["date"]) == 10


def test_current_time_reads_a_city_and_a_full_timezone() -> None:
    london = json.loads(current_time("London"))
    tokyo = json.loads(current_time("Asia/Tokyo"))

    assert london["timezone"] == "Europe/London"
    assert tokyo["timezone"] == "Asia/Tokyo"
    assert tokyo["utc_offset"] == "+09:00"


def test_current_time_refuses_an_unknown_place_with_a_helpful_message() -> None:
    with pytest.raises(ValueError, match="No timezone found"):
        current_time("Atlantis")


@pytest.mark.asyncio
async def test_dispatch_runs_current_time_for_any_place(monkeypatch) -> None:
    _off(monkeypatch)

    result = await tool_loop.dispatch_tool(
        "u1", "c1", "current_time", {"place": "Tokio"}
    )
    assert result["ok"] is False

    result = await tool_loop.dispatch_tool(
        "u1", "c1", "current_time", {"place": "Tokyo"}
    )
    assert result["ok"] is True
    assert result["result"]["timezone"] == "Asia/Tokyo"


def test_voice_offers_current_time_when_plugins_are_off(monkeypatch) -> None:
    _off(monkeypatch)
    from app.user.vibe import vibe as vibe_api

    names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    assert names == [
        "calculator", "festival_lookup", "current_time", "unit_convert",
        "date_calc", "finance_calc", "weather", "search_web", "web_fetch_page",
    ]
    assert "current_time" in vibe_api._CORE_TOOL_INSTRUCTION


def test_tool_loop_offers_and_runs_current_time_when_plugins_are_off(monkeypatch) -> None:
    _off(monkeypatch)
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "gemini")
    seen: dict[str, object] = {}

    async def fake_function_reply(message, **kwargs):
        if kwargs.get("max_tool_rounds") == 0:
            return "OK"
        declarations = kwargs["tool_declarations"]()
        seen["names"] = [item["name"] for item in declarations]
        result = await kwargs["execute_tool"]("current_time", {"place": "Bengaluru"})
        seen["result"] = result
        return "It is India time now."

    from app.ai.gateway import gemini_service

    monkeypatch.setattr(
        gemini_service, "generate_gemini_function_call_reply", fake_function_reply
    )

    answer = asyncio.run(
        tool_loop.run_tool_loop("u1", "c1", "what time is it", history=[])
    )

    assert answer == "It is India time now."
    assert "current_time" in seen["names"]
    result = seen["result"]
    assert isinstance(result, dict)
    assert result["ok"] is True
    assert result["result"]["timezone"] == "Asia/Kolkata"
