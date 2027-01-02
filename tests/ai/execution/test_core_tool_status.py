"""Every core tool emits its own live status, keyed by the tool that actually ran.

The web label comes from the tool name in the event. A calculator call must never
say "searching", and every one of the nine core tools must name itself.
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.execution import progress, tool_loop

_CASES = [
    ("search_web", {"query": "today news"}, "searching", ""),
    ("web_fetch_page", {"url": "https://example.com/page"}, "reading", "example.com"),
    ("calculator", {"expression": "2+2"}, "working", ""),
    ("festival_lookup", {"festival": "Deepavali"}, "working", ""),
    ("current_time", {"place": "Bengaluru"}, "working", ""),
    ("unit_convert", {"value": 1, "from_unit": "km", "to_unit": "m", "category": "length"}, "working", ""),
    ("date_calc", {"target_date": "2027-01-02", "action": "day_of_week"}, "working", ""),
    ("finance_calc", {"principal": 1000, "rate_percent": 5, "years": 1}, "working", ""),
    ("weather", {"city": "Bengaluru"}, "working", ""),
]


@pytest.mark.asyncio
@pytest.mark.parametrize("name,arguments,expected_stage,expected_site", _CASES)
async def test_each_core_tool_reports_its_own_status(
    monkeypatch, name, arguments, expected_stage, expected_site
) -> None:
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "gemini")
    queue: asyncio.Queue = asyncio.Queue()
    token = progress.set_sink(queue)

    async def fake_dispatch(user_id, conversation_id, tool_name, tool_args, **kwargs):
        return {"ok": True, "result": {}}

    async def fake_gemini(message, *, execute_tool, **kwargs):
        if kwargs.get("max_tool_rounds") == 0:
            return "OK"
        await execute_tool(name, arguments)
        return "done"

    from app.ai.gateway import gemini_service

    monkeypatch.setattr(
        gemini_service, "generate_gemini_function_call_reply", fake_gemini
    )
    monkeypatch.setattr(tool_loop, "dispatch_tool", fake_dispatch)

    try:
        answer = await tool_loop.run_tool_loop(
            f"u-{name}", "c1", "test status", history=[]
        )
    finally:
        progress.reset_sink(token)

    assert answer == "done"

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    tool_events = [
        event
        for event in events
        if event.get("type") == "status" and event.get("tool") == name
    ]
    assert len(tool_events) == 1, f"{name} must emit exactly one status event"
    event = tool_events[0]
    assert event["stage"] == expected_stage
    assert event["site"] == expected_site
    if name not in {"search_web", "web_fetch_page"}:
        assert event["detail"] == name


@pytest.mark.asyncio
async def test_a_calculator_status_never_claims_to_search(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "gemini")
    queue: asyncio.Queue = asyncio.Queue()
    token = progress.set_sink(queue)

    async def fake_dispatch(user_id, conversation_id, tool_name, tool_args, **kwargs):
        return {"ok": True, "result": {}}

    async def fake_gemini(message, *, execute_tool, **kwargs):
        if kwargs.get("max_tool_rounds") == 0:
            return "OK"
        await execute_tool("calculator", {"expression": "2+2"})
        return "4"

    from app.ai.gateway import gemini_service

    monkeypatch.setattr(
        gemini_service, "generate_gemini_function_call_reply", fake_gemini
    )
    monkeypatch.setattr(tool_loop, "dispatch_tool", fake_dispatch)

    try:
        await tool_loop.run_tool_loop("u-calc", "c1", "what is 2+2", history=[])
    finally:
        progress.reset_sink(token)

    events = []
    while not queue.empty():
        events.append(queue.get_nowait())

    status_events = [
        event
        for event in events
        if event.get("type") == "status" and event.get("tool")
    ]
    assert status_events
    for event in status_events:
        assert event["tool"] == "calculator"
        assert event["stage"] != "searching"
