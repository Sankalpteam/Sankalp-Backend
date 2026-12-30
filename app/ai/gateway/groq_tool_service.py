import os
import json

from openai import OpenAI


client = OpenAI()


def generate_groq_function_call_reply(
    message: str,
    *,  # force keyword-only after message
    tool_declarations: callable,
    execute_tool: callable,
    max_tool_rounds: int = 3,
) -> str:
    history = []
    for _ in range(max_tool_rounds):
        response = client.chat.completions.create(
            model=os.environ.get("INDOONE_MODEL", "llama3.1"),
            messages=[
                {"role": "user", "content": message}
            ] + [
                {"role": "user", "content": json.dumps(result)} for _, result in history
            ],
            tools=tool_declarations(),
        )
        if not response.choices or not response.choices[0].message or not response.choices[0].message.content:
            break
        content = response.choices[0].message.content
        if content.startswith("{"):
            try:
                data = json.loads(content)
                if "tool_call" in data:
                    for call in data["tool_call"]:
                        result = execute_tool(call["name"], call["arguments"])
                        history.append(("user", json.dumps(result)))
                        message = f"Tool {call['name']} returned: {result}. Continue?"
                else:
                    return content
            except json.JSONDecodeError:
                return content
        else:
            return content
    return "OK"
