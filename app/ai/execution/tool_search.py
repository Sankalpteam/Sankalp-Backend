from __future__ import annotations

from typing import Any

from app.ai.execution.tool_registry import TOOL_SPECS


def search_tools(query: str) -> list[dict[str, Any]]:
    query_lower = query.lower()
    return [
        tool for tool in TOOL_SPECS
        if query_lower in tool.get("name", "").lower()
        or query_lower in tool.get("description", "").lower()
    ]
