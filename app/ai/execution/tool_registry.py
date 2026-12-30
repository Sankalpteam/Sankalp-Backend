"""The canonical tool spec and the declarations the model sees.

A tool is either a core tool (always offered) or a plugin tool (behind INDOONE_MODEL_TOOLS_ENABLED).

Core tools: calculator, festival_lookup, current_time, unit_convert, date_calc, finance_calc, search_web, web_fetch_page.
Plugin tools: github_*, instagram_*, gmail_*, zoho_*, coding_*, mcp__*.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

TOOL_SPECS: list[Any] = [
    # Core tools
    {"name": "calculator", "description": "Calculate expressions.", "parameters": {"type": "object", "properties": {"expression": {"type": "string", "description": "Math expression."}}, "required": ["expression"]}},
    {"name": "festival_lookup", "description": "Look up festivals.", "parameters": {"type": "object", "properties": {"festival": {"type": "string"}, "year": {"type": "integer"}}, "required": ["festival"]}},
    {"name": "current_time", "description": "Current date and time in any city or timezone.", "parameters": {"type": "object", "properties": {"place": {"type": "string"}}, "required": []}},
    {"name": "unit_convert", "description": "Convert units.", "parameters": {"type": "object", "properties": {"value": {"type": "number"}, "from_unit": {"type": "string"}, "to_unit": {"type": "string"}, "category": {"type": "string"}}, "required": ["value", "from_unit", "to_unit", "category"]}},
    {"name": "date_calc", "description": "Date calculations.", "parameters": {"type": "object", "properties": {"target_date": {"type": "string"}, "action": {"type": "string"}, "n": {"type": "integer"}}, "required": ["target_date", "action"]}},
    {"name": "finance_calc", "description": "Financial calculations.", "parameters": {"type": "object", "properties": {"principal": {"type": "number"}, "rate_percent": {"type": "number"}, "years": {"type": "number"}, "compound": {"type": "boolean"}}, "required": ["principal", "rate_percent", "years"]}},
    {"name": "search_web", "description": "Search the live web.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}, "freshness": {"type": "string", "enum": ["day", "week", "month", "year"]}, "limit": {"type": "integer", "default": 5}}, "required": ["query"]}},
    {"name": "web_fetch_page", "description": "Read a page as clean text.", "parameters": {"type": "object", "properties": {"url": {"type": "string"}, "extract_main_text": {"type": "boolean", "default": True}}, "required": ["url"]}},
]

EMAIL_TOOL_DECLARATIONS = []
SEARCH_WEB_DECLARATION = {"name": "search_web", "description": "Search the live web.", "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}
WEB_FETCH_DECLARATION = {"name": "web_fetch_page", "description": "Read a page as clean text.", "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}
