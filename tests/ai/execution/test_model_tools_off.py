"""PLAN.md: tools are OFF for the model. No tool declaration goes to Gemini.

The plugin screens still fetch Gmail / Zoho / GitHub directly on the server, with no
model call. These tests hold the default off switch across every model path.
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.execution import tool_loop
from app.ai.gateway import gemini_service, groq_tool_service
from app.ai.gateway.provider_policy import model_tools_enabled
from app.tools.web_research import tools as web_tools
from app.user.vibe import vibe as vibe_api


def _no_tools(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def test_model_tools_are_off_by_default(monkeypatch) -> None:
    _no_tools(monkeypatch)

    assert model_tools_enabled() is False
    assert tool_loop.model_tool_declarations("u1", full=True) == []
    assert web_tools.build_search_web_tools("gemma-4-26b-a4b-it") == []


def test_voice_sends_no_declarations_by_default(monkeypatch) -> None:
    _no_tools(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "test")

    assert vibe_api._voice_tool_declarations("u1") == []
    setup = vibe_api._setup_message("models/gemini-live-test", "Aoede", user_id="u1")["setup"]
    assert "tools" not in setup
    assert "read-only tools" not in setup["systemInstruction"]["parts"][0]["text"]


@pytest.mark.asyncio
async def test_run_tool_loop_calls_no_model_when_tools_are_off(monkeypatch) -> None:
    _no_tools(monkeypatch)
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "gemini")

    async def must_not_run(*args, **kwargs):
        raise AssertionError("the model must not be called for tools when tools are off")

    monkeypatch.setattr(gemini_service, "generate_gemini_function_call_reply", must_not_run)

    assert await tool_loop.run_tool_loop("u1", "c1", "branch list kodu") is None


def test_gemini_function_call_path_refuses_without_sending(monkeypatch) -> None:
    _no_tools(monkeypatch)

    class MustNotPost:
        def __init__(self, **kwargs):
            raise AssertionError("HTTP must not be called")

    monkeypatch.setattr(gemini_service.httpx, "AsyncClient", MustNotPost)

    async def unused(name, args):
        return {"ok": True}

    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(
            gemini_service.generate_gemini_function_call_reply(
                "hello",
                history=None,
                tool_declarations=[{"name": "x", "parameters": {}}],
                execute_tool=unused,
                extra_system_instruction="",
            )
        )


def test_gemini_reply_payload_has_no_tools(monkeypatch) -> None:
    _no_tools(monkeypatch)
    captured: dict[str, object] = {}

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
            captured["payload"] = json
            return FakeResponse()

    monkeypatch.setattr(gemini_service, "_get_config", lambda: ("k", "gemma-4-26b-a4b-it"))
    monkeypatch.setattr(gemini_service.httpx, "AsyncClient", FakeAsyncClient)

    reply = asyncio.run(gemini_service.generate_gemini_reply("Hi"))

    assert reply == "Hello"
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert "tools" not in payload


def test_grounded_reply_refuses_when_tools_are_off(monkeypatch) -> None:
    _no_tools(monkeypatch)
    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(gemini_service.generate_grounded_reply("latest news"))


def test_groq_function_call_path_refuses_when_tools_are_off(monkeypatch) -> None:
    _no_tools(monkeypatch)

    async def unused(name, args):
        return {"ok": True}

    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(
            groq_tool_service.generate_groq_function_call_reply(
                "hi",
                history=None,
                tool_declarations=[{"name": "x", "parameters": {}}],
                execute_tool=unused,
                extra_system_instruction="",
            )
        )


def test_email_tool_chat_is_off_without_model_call(monkeypatch) -> None:
    _no_tools(monkeypatch)
    from app.user.plugins.inbuilt.emails.shared import email_tools

    monkeypatch.setattr(email_tools, "get_pending_email_action", lambda user, conversation: None)

    async def must_not_run(*args, **kwargs):
        raise AssertionError("no model call when tools are off")

    monkeypatch.setattr(gemini_service, "generate_gemini_function_call_reply", must_not_run)

    assert (
        asyncio.run(email_tools.handle_email_chat_with_tools("u1", "c1", "check my mail"))
        is None
    )
