#!/usr/bin/env python3
"""Apply the weather core tool changes to existing backend files.

Temporary helper used to patch files on the branch from CI. Removed after use.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def replace_once(path: str, old: str, new: str) -> None:
    target = ROOT / path
    text = target.read_text(encoding="utf-8")
    if new in text:
        return
    count = text.count(old)
    if count != 1:
        raise SystemExit(f"{path}: expected 1 match, found {count}")
    target.write_text(text.replace(old, new, 1), encoding="utf-8")


replace_once(
    "app/ai/gateway/provider_policy.py",
    """# The five tools that always work for the model: calculator, the checked festival
# calendar, the clock, public web research and reading a public web link. The connected
# apps (Gmail, Zoho, GitHub, Instagram, coding, MCP) stay behind
# INDOONE_MODEL_TOOLS_ENABLED.
CORE_MODEL_TOOL_NAMES = frozenset(
    {
        "calculator",
        "festival_lookup",
        "current_time",
        "unit_convert",
        "date_calc",
        "finance_calc",
        "search_web",
        "web_fetch_page",
    }
)""",
    """# The nine tools that always work for the model: calculator, the checked festival
# calendar, the clock, unit and date maths, finance, weather, public web research and
# reading a public web link. The connected apps (Gmail, Zoho, GitHub, Instagram,
# coding, MCP) stay behind INDOONE_MODEL_TOOLS_ENABLED.
CORE_MODEL_TOOL_NAMES = frozenset(
    {
        "calculator",
        "festival_lookup",
        "current_time",
        "unit_convert",
        "date_calc",
        "finance_calc",
        "weather",
        "search_web",
        "web_fetch_page",
    }
)""",
)

replace_once(
    "app/ai/execution/progress.py",
    '''def report(stage: str, detail: str = "", site: str = "", icon: str = "") -> None:
    """Say what is happening. Never raises: a status line must not cost an answer."""

    queue = _sink.get()

    if queue is None:
        return

    try:
        queue.put_nowait(
            {"type": "status", "stage": stage, "detail": detail, "site": site, "icon": icon}
        )''',
    '''# The two web tools report their own stage; every other tool reports "working"
# with its tool name in detail. The event always carries the tool name so the label
# can come from the tool that actually ran.
_TOOL_BY_STAGE = {"searching": "search_web", "reading": "web_fetch_page"}


def report(
    stage: str,
    detail: str = "",
    site: str = "",
    icon: str = "",
    tool: str = "",
) -> None:
    """Say what is happening. Never raises: a status line must not cost an answer."""

    queue = _sink.get()

    if queue is None:
        return

    resolved_tool = tool or _TOOL_BY_STAGE.get(stage, "")
    if not resolved_tool and stage == "working":
        resolved_tool = detail

    try:
        queue.put_nowait(
            {
                "type": "status",
                "stage": stage,
                "detail": detail,
                "site": site,
                "icon": icon,
                "tool": resolved_tool,
            }
        )''',
)

replace_once(
    "app/ai/gateway/ai_rules.py",
    '''    "finance_calc, search_web, web_fetch_page. Each one describes itself; use the one that fits. "''',
    '''    "finance_calc, weather, search_web, web_fetch_page. Each one describes itself; use the one that fits. "''',
)

replace_once(
    "app/user/vibe/vibe.py",
    '''_CORE_TOOL_INSTRUCTION = (
    "Use the tools you were given instead of guessing: calculator for arithmetic, "
    "festival_lookup for Indian festival and public holiday dates, current_time for the "
    "current date and time in any place, search_web for current "
    "public web facts, and web_fetch_page to read a public web page from a link the user "
    "gives. For a public web link, call web_fetch_page with the full URL and answer from "
    "the page text in the user's language, not from memory. Never call it for private or "
    "local links. Report only what a tool returned and never invent facts, dates, sources "
    "or page content."
)''',
    '''_CORE_TOOL_INSTRUCTION = (
    "Use the tools you were given instead of guessing: calculator for arithmetic, "
    "festival_lookup for Indian festival and public holiday dates, current_time for the "
    "current date and time in any place, weather for current weather and today's forecast "
    "in a city, search_web for current public web facts, and web_fetch_page to read a "
    "public web page from a link the user gives. For a public web link, call "
    "web_fetch_page with the full URL and answer from the page text in the user's "
    "language, not from memory. Never call it for private or local links. Report only "
    "what a tool returned and never invent facts, dates, sources or page content."
)''',
)

replace_once(
    "app/user/vibe/vibe.py",
    '''_VOICE_TOOL_NAMES = frozenset(
    {
        "calculator",
        "festival_lookup",
        "current_time",
        "unit_convert",
        "date_calc",
        "finance_calc",
        "search_web",
        "web_fetch_page",
    }
)''',
    '''_VOICE_TOOL_NAMES = frozenset(
    {
        "calculator",
        "festival_lookup",
        "current_time",
        "unit_convert",
        "date_calc",
        "finance_calc",
        "weather",
        "search_web",
        "web_fetch_page",
    }
)''',
)

replace_once(
    "app/ai/execution/tool_registry.py",
    '''    ToolSpec(
        "finance_calc",
        "Simple and compound interest: the maturity amount for a principal, rate and term.",
        parameters=_object(
            {
                "principal": {"type": "NUMBER", "description": "Amount invested or borrowed."},
                "rate_percent": {"type": "NUMBER", "description": "Yearly rate, in percent."},
                "years": {"type": "NUMBER", "description": "Term in years."},
                "compound": {"type": "BOOLEAN", "description": "True for compound interest."},
            },
            ("principal", "rate_percent", "years"),
        ),
        categories=("reasoning",),
    ),''',
    '''    ToolSpec(
        "finance_calc",
        "Simple and compound interest: the maturity amount for a principal, rate and term.",
        parameters=_object(
            {
                "principal": {"type": "NUMBER", "description": "Amount invested or borrowed."},
                "rate_percent": {"type": "NUMBER", "description": "Yearly rate, in percent."},
                "years": {"type": "NUMBER", "description": "Term in years."},
                "compound": {"type": "BOOLEAN", "description": "True for compound interest."},
            },
            ("principal", "rate_percent", "years"),
        ),
        categories=("reasoning",),
    ),
    ToolSpec(
        "weather",
        "Current weather and today's forecast for a city: temperature, feels-like "
        "temperature, humidity, wind, condition, high, low and rain chance. Use it for "
        "any question about today's weather in a place.",
        parameters=_object(
            {
                "city": {
                    "type": "STRING",
                    "description": "City name, for example Bengaluru, London or Mysuru.",
                },
            },
            ("city",),
        ),
        categories=("weather",),
    ),''',
)

replace_once(
    "app/ai/execution/tools.py",
    '''def _finance_calc(payload: str) -> str:
    """Simple and compound interest."""
    from app.tools.finance_calc import calculate

    data = json.loads(payload) if str(payload or "").strip() else {}
    return calculate(
        data.get("principal"),
        data.get("rate_percent"),
        data.get("years"),
        bool(data.get("compound", False)),
    )


TOOLS: dict[str, ToolCallable] = {''',
    '''def _finance_calc(payload: str) -> str:
    """Simple and compound interest."""
    from app.tools.finance_calc import calculate

    data = json.loads(payload) if str(payload or "").strip() else {}
    return calculate(
        data.get("principal"),
        data.get("rate_percent"),
        data.get("years"),
        bool(data.get("compound", False)),
    )


async def _weather(payload: str) -> str:
    """Current weather and today's forecast for a city, from Open-Meteo."""
    from app.tools.weather import weather as get_weather

    data = json.loads(payload) if str(payload or "").strip() else {}
    if not isinstance(data, dict):
        raise ValueError("weather payload must be an object")
    city = str(data.get("city") or data.get("place") or "").strip()
    return await get_weather(city)


TOOLS: dict[str, ToolCallable] = {''',
)

replace_once(
    "app/ai/execution/tools.py",
    '''    "date_calc": _date_calc,
    "finance_calc": _finance_calc,
    "code_analysis": code_analysis_tool,''',
    '''    "date_calc": _date_calc,
    "finance_calc": _finance_calc,
    "weather": _weather,
    "code_analysis": code_analysis_tool,''',
)

replace_once(
    "tests/ai/execution/test_current_time_tool.py",
    '''    assert [item["name"] for item in declarations] == [
        "calculator", "festival_lookup", "current_time", "unit_convert", "date_calc", "finance_calc", "search_web", "web_fetch_page",
    ]''',
    '''    assert [item["name"] for item in declarations] == [
        "calculator", "festival_lookup", "current_time", "unit_convert", "date_calc", "finance_calc", "weather", "search_web", "web_fetch_page",
    ]''',
)

replace_once(
    "tests/ai/execution/test_current_time_tool.py",
    '''    assert names == [
        "calculator", "festival_lookup", "current_time", "unit_convert",
        "date_calc", "finance_calc", "search_web", "web_fetch_page",
    ]''',
    '''    assert names == [
        "calculator", "festival_lookup", "current_time", "unit_convert",
        "date_calc", "finance_calc", "weather", "search_web", "web_fetch_page",
    ]''',
)

replace_once(
    "tests/ai/execution/test_web_fetch_tool.py",
    '''    assert [item["name"] for item in declarations] == [
        "calculator", "festival_lookup", "current_time", "unit_convert", "date_calc", "finance_calc", "search_web", "web_fetch_page",
    ]''',
    '''    assert [item["name"] for item in declarations] == [
        "calculator", "festival_lookup", "current_time", "unit_convert", "date_calc", "finance_calc", "weather", "search_web", "web_fetch_page",
    ]''',
)

replace_once(
    "tests/agents/test_frontline_bridge_cutover.py",
    '''    assert names == {
        "calculator", "festival_lookup", "current_time", "unit_convert",
        "date_calc", "finance_calc", "search_web", "web_fetch_page",
    }''',
    '''    assert names == {
        "calculator", "festival_lookup", "current_time", "unit_convert",
        "date_calc", "finance_calc", "weather", "search_web", "web_fetch_page",
    }''',
)

replace_once(
    "tests/ai/execution/test_model_tools_off.py",
    '''    assert "search_web" in names
    assert "web_fetch_page" in names''',
    '''    assert "search_web" in names
    assert "web_fetch_page" in names
    assert "weather" in names''',
)

replace_once(
    "tests/ai/execution/test_model_tools_off.py",
    '''def test_core_prompt_mentions_eight_tools_and_no_plugins(monkeypatch) -> None:
    _off(monkeypatch)

    prompt = tool_system_instruction()
    assert "You have these tools" in prompt''',
    '''def test_core_prompt_mentions_nine_tools_and_no_plugins(monkeypatch) -> None:
    _off(monkeypatch)

    prompt = tool_system_instruction()
    assert "You have these tools" in prompt
    assert "weather" in prompt''',
)

cases_path = ROOT / "data/eval/tool_selection.jsonl"
cases = cases_path.read_text(encoding="utf-8")
weather_case = (
    '{"id": "sel-tool-0015", "language": "en", "message": "what is the weather in Bengaluru today", '
    '"query": "current weather and today\'s forecast in a city", "expected": "weather", "action": ""}'
)
if weather_case not in cases:
    cases_path.write_text(cases.rstrip("\n") + "\n" + weather_case + "\n", encoding="utf-8")

print("Weather backend patch applied.")
