from app.ai.execution.tool_registry import TOOL_SPECS
from app.tools.finance_calc import calculate as finance_calc
from app.tools.date_calc import calculate as date_calc
from app.tools.units import convert as unit_convert

def dispatch_tool(name, arguments):
    if name == "finance_calc":
        return finance_calc(**arguments)
    if name == "date_calc":
        return date_calc(**arguments)
    if name == "unit_convert":
        return unit_convert(**arguments)
    raise ValueError(f"unknown tool: {name}")
