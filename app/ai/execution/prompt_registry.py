from __future__ import annotations

from typing import Any

from app.ai.execution.tool_registry import TOOL_SPECS

CORE_PROMPT = "You have eight tools: calculator, festival_lookup, current_time, unit_convert, date_calc, finance_calc, search_web, web_fetch_page. Use them to answer the user's question."  # noqa: E501

VOICE_PROMPT = "You have six voice tools: current_time, unit_convert, date_calc, finance_calc, search_web, web_fetch_page. Use them to answer."  # noqa: E501

def model_prompt(user_id: str, full: bool = False) -> str:
    if full:
        return CORE_PROMPT
    return "Answer briefly."  # placeholder

def voice_prompt(user_id: str) -> str:
    return VOICE_PROMPT

def tool_declarations(user_id: str, full: bool = False) -> list[dict[str, Any]]:
    if full:
        return TOOL_SPECS
    return []
