import json
import os

from google import genai
from google.genai import types


MODEL = os.environ.get("INDOONE_MODEL", "gemini-2.0-flash")

client = genai.Client()


def generate_gemini_function_call_reply(
    message: str,
    *,  # force keyword-only after message
    tool_declarations: callable,
    execute_tool: callable,
    max_tool_rounds: int = 3,
) -> str:
    history = []
    for _ in range(max_tool_rounds):
        response = client.models.generate_content(
            model=MODEL,
            contents=message,
            config=types.GenerateContentConfig(
                tools=tool_declarations(),
                tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(mode="ANY")),
            ),
        )
        if not response.candidates or not response.candidates[0].content or not response.candidates[0].content.parts:
            break
        part = response.candidates[0].content.parts[0]
        if part.text:
            return part.text
        tool_calls = part.function_call
        if not tool_calls:
            break
        for call in tool_calls.args or {}:
            result = execute_tool(call.name, call.args)
            history.append(("user", json.dumps(result)))
            message = f"Tool {call.name} returned: {result}. Continue?"
    return "OK"
