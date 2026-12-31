"""The tool loop sends the answer rules once, and the answer check stays small."""

from __future__ import annotations

import asyncio

from app.ai.execution import prompt_registry, tool_loop_helpers
from app.ai.gateway import gemini_service
from app.ai.gateway.ai_rules import ANSWER_SYSTEM_INSTRUCTION


def test_tool_instruction_does_not_repeat_the_answer_rules(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)

    text, version = prompt_registry.tool_instruction_with_version("Today is a day.")

    assert ANSWER_SYSTEM_INSTRUCTION not in text
    assert "You have these tools" in text
    assert "Today is a day." in text
    assert f"Prompt version: {version}." in text


def test_gemini_tool_payload_has_the_answer_rules_once(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)
    monkeypatch.setattr(gemini_service, "_CACHE_ENABLED", False)
    captured: list[dict[str, object]] = []

    class FakeResponse:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {"candidates": [{"content": {"parts": [{"text": "Hello"}]}}]}

    class FakeAsyncClient:
        def __init__(self, *, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, *, headers, json):
            captured.append(json)
            return FakeResponse()

    monkeypatch.setattr(gemini_service, "_get_config", lambda: ("k", "gemma-4-26b-a4b-it"))
    monkeypatch.setattr(gemini_service.httpx, "AsyncClient", FakeAsyncClient)

    extra, _version = prompt_registry.tool_instruction_with_version("Today is a day.")
    declarations = tool_loop_helpers._NO_TOOL_DECLARATION

    async def unused(name, args):
        return {"ok": True}

    reply = asyncio.run(
        gemini_service.generate_gemini_function_call_reply(
            "hello",
            history=None,
            tool_declarations=[declarations],
            execute_tool=unused,
            extra_system_instruction=extra,
            tool_mode="AUTO",
            return_none_when_no_tool=True,
            reuse_first_text_when_no_tool=True,
        )
    )

    assert reply == "Hello"
    system = captured[0]["systemInstruction"]["parts"][0]["text"]
    assert system.count(ANSWER_SYSTEM_INSTRUCTION) == 1


def test_answer_check_sends_no_history_and_only_its_own_prompt(monkeypatch) -> None:
    seen: dict[str, object] = {}

    async def fake(message, **kwargs):
        seen.update(kwargs)
        seen["message"] = message
        return "OK"

    monkeypatch.setattr(gemini_service, "generate_gemini_function_call_reply", fake)

    async def unused_execute(name, args):
        return {"ok": True}

    checked = asyncio.run(
        tool_loop_helpers._verify_against_tools(
            "The answer is 42.",
            [("calculator", '{"ok": true, "result": 42}')],
            shared={
                "history": [("user", "old message"), ("assistant", "old answer")],
                "execute_tool": unused_execute,
            },
        )
    )

    assert checked == "The answer is 42."
    assert seen["history"] is None
    assert seen["max_tool_rounds"] == 0
    assert seen["system_instruction_only"] is True
    assert seen["extra_system_instruction"] == tool_loop_helpers._VERIFY_PROMPT
    assert "old answer" not in str(seen["message"])
