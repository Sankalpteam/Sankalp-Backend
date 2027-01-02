"""web_fetch_page: read a page as clean text.

The tool is local and key-free, so it is a core tool: offered with the plugin switch
off, on every surface, and in voice.
"""

from __future__ import annotations

import json

import pytest

from app.ai.execution import tool_loop
from app.ai.gateway.ai_rules import tool_system_instruction
from app.tools.web_research.supervisor import web_fetch_page


def _off(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def test_web_fetch_is_a_core_declaration_when_plugin_tools_are_off(monkeypatch) -> None:
    _off(monkeypatch)

    declarations = tool_loop.model_tool_declarations("u1", full=True)
    assert [item["name"] for item in declarations] == [
        "calculator", "festival_lookup", "current_time", "unit_convert", "date_calc", "finance_calc", "weather", "search_web", "web_fetch_page",
    ]
    fetch = next(item for item in declarations if item["name"] == "web_fetch_page")
    assert "url" in fetch["parameters"]["properties"]
    assert "extract_main_text" in fetch["parameters"]["properties"]
    assert fetch["parameters"]["properties"]["extract_main_text"]["default"] is True


def test_core_prompt_names_include_web_fetch_and_exclude_plugins(monkeypatch) -> None:
    _off(monkeypatch)

    prompt = tool_system_instruction()
    assert "web_fetch_page" in prompt
    for word in ("github", "gmail", "zoho", "instagram", "email", "repository", "branch"):
        assert word not in prompt.lower()


def test_voice_offers_web_fetch_when_plugins_are_off(monkeypatch) -> None:
    _off(monkeypatch)
    from app.user.vibe import vibe as vibe_api

    names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    assert "web_fetch_page" in names
    assert "github_list_branches" not in names


def test_web_fetch_page_reads_a_url(monkeypatch) -> None:
    result = json.loads(web_fetch_page("https://example.com"))
    assert "title" in result
    assert "text" in result


def test_web_fetch_page_refuses_invalid_url(monkeypatch) -> None:
    with pytest.raises(ValueError, match="Invalid URL"):
        web_fetch_page("not-a-url")


def test_dispatch_runs_web_fetch_for_any_url(monkeypatch) -> None:
    _off(monkeypatch)

    result = __import__("asyncio").run(
        tool_loop.dispatch_tool("u1", "c1", "web_fetch_page", {"url": "https://example.com"})
    )
    assert result["ok"] is True
    assert "title" in result["result"]
