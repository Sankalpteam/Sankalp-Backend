from app.ai.execution.tool_registry import TOOL_SPECS

CORE_TOOLS = [t["name"] for t in TOOL_SPECS if t.get("model_facing", True)]

VOICE_CORE_TOOLS = ["current_time", "unit_convert", "date_calc", "finance_calc", "search_web", "web_fetch_page"]
