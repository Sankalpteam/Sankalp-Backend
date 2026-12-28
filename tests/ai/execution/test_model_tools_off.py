"""Plugin tools are OFF for the model; calculator, calendar and web research stay ON.

The connected apps (Gmail, Zoho, GitHub, Instagram, coding, MCP) stay behind
INDOONE_MODEL_TOOLS_ENABLED. The three core tools always work: calculator,
festival_lookup (calendar) and search_web (web research).
"""

from __future__ import annotations

import asyncio

import pytest

from app.ai.execution import tool_loop
from app.ai.gateway import gemini_service, groq_tool_service
from app.ai.gateway.provider_policy import model_tools_enabled
from app.user.vibe import vibe as vibe_api


def _no_tools(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def test_plugin_tools_are_off_and_core_tools_are_on_by_default(monkeypatch) -> None:
    _no_tools(monkeypatch)

    assert model_tools_enabled() is False
    names = {item["name"] for item in tool_loop.model_tool_declarations("u1", full=True)}
    assert names == {"calculator", "festival_lookup", "current_time", "search_web", "web_fetch_page"}
    assert not any(
        name.startswith(("github_", "instagram_", "gmail_", "zoho_"))
        for name in names
    )
    assert "find_tools" not in names
    assert "execute_python_snippet" not in names


def test_voice_offers_only_core_search_by_default(monkeypatch) -> None:
    _no_tools(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "test")

    declarations = vibe_api._voice_tool_declarations("u1")
    assert [item["name"] for item in declarations] == ["current_time", "search_web", "web_fetch_page"]

    setup = vibe_api._setup_message("models/gemini-live-test", "Aoede", user_id="u1")["setup"]
    names = [item["name"] for item in setup["tools"][0]["functionDeclarations"]]
    assert names == ["current_time", "search_web", "web_fetch_page"]
    assert "Zoho Mail" not in setup["systemInstruction"]["parts"][0]["text"]


def test_run_tool_loop_executes_calculator_when_plugins_are_off(monkeypatch) -> None:
    _no_tools(monkeypatch)
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "gemini")
    seen: dict[str, object] = {}

    async def fake_function_reply(message, **kwargs):
        if kwargs.get("max_tool_rounds") == 0:
            return "OK"
        declarations = kwargs["tool_declarations"]()
        seen["names"] = {item["name"] for item in declarations}
        result = await kwargs["execute_tool"]("calculator", {"expression": "6*7"})
        seen["result"] = result
        return "The answer is 42."

    monkeypatch.setattr(gemini_service, "generate_gemini_function_call_reply", fake_function_reply)

    answer = asyncio.run(tool_loop.run_tool_loop("u1", "c1", "what is 6*7", history=[]))

    assert answer == "The answer is 42."
    assert seen["names"] == {
        "calculator", "festival_lookup", "current_time", "search_web", "web_fetch_page"
    }
    assert seen["result"] == {"ok": True, "result": 42}


def test_run_tool_loop_executes_calendar_when_plugins_are_off(monkeypatch) -> None:
    _no_tools(monkeypatch)

    result = asyncio.run(
        tool_loop.dispatch_tool(
            "u1", "c1", "festival_lookup", {"festival": "Deepavali", "year": 2026}
        )
    )

    assert result["ok"] is True
    dates = [item["date"] for item in result["result"]["matches"]]
    assert "2026-11-08" in dates


def test_run_tool_loop_executes_web_research_when_plugins_are_off(monkeypatch) -> None:
    _no_tools(monkeypatch)
    from app.tools.web_research import tools as web_tools
    from app.tools.web_research.research import ResearchResult

    async def fake_search(call):
        assert call.query == "latest news"
        return web_tools.SearchWebToolResult(
            status="ok",
            results=(
                ResearchResult(
                    title="News source",
                    url="https://example.com/news",
                    snippet="Fresh facts",
                ),
            ),
        )

    monkeypatch.setattr(web_tools, "execute_search_web_call", fake_search)

    result = asyncio.run(
        tool_loop.dispatch_tool("u1", "c1", "search_web", {"query": "latest news"})
    )

    assert result["ok"] is True
    assert result["result"]["results"][0]["url"] == "https://example.com/news"


def test_gemini_function_call_path_refuses_plugin_tools_without_sending(monkeypatch) -> None:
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
                tool_declarations=[{"name": "github_list_branches", "parameters": {}}],
                execute_tool=unused,
                extra_system_instruction="",
            )
        )


def test_gemini_function_call_path_allows_core_tool_when_plugins_are_off(monkeypatch) -> None:
    _no_tools(monkeypatch)
    monkeypatch.setattr(gemini_service, "_CACHE_ENABLED", False)
    captured: list[dict[str, object]] = []

    class FakeResponse:
        status_code = 200
        text = ""

        def __init__(self, parts):
            self.parts = parts

        def json(self):
            return {"candidates": [{"content": {"parts": self.parts}}]}

    class FakeAsyncClient:
        def __init__(self, *, timeout):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, *, headers, json):
            captured.append(json)
            if len(captured) == 1:
                return FakeResponse(
                    [
                        {
                            "functionCall": {
                                "name": "calculator",
                                "args": {"expression": "6*7"},
                            }
                        }
                    ]
                )
            return FakeResponse([{"text": "42"}])

    monkeypatch.setattr(gemini_service, "_get_config", lambda: ("k", "gemma-4-26b-a4b-it"))
    monkeypatch.setattr(gemini_service.httpx, "AsyncClient", FakeAsyncClient)

    async def unused(name, args):
        return {"ok": True}

    reply = asyncio.run(
        gemini_service.generate_gemini_function_call_reply(
            "what is 6*7",
            history=None,
            tool_declarations=[
                {
                    "name": "calculator",
                    "description": "Calculate.",
                    "parameters": {"type": "OBJECT", "properties": {}},
                }
            ],
            execute_tool=unused,
            extra_system_instruction="",
        )
    )

    assert reply == "42"
    assert captured
    payload = captured[0]
    assert isinstance(payload, dict)
    assert payload["tools"][0]["functionDeclarations"][0]["name"] == "calculator"


def test_gemini_reply_payload_has_no_plugin_tools(monkeypatch) -> None:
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


def test_grounded_reply_works_when_plugin_tools_are_off(monkeypatch) -> None:
    _no_tools(monkeypatch)
    captured: dict[str, object] = {}

    class FakeResponse:
        status_code = 200
        text = ""

        @staticmethod
        def json():
            return {
                "candidates": [
                    {
                        "content": {"parts": [{"text": "Grounded answer"}]},
                        "groundingMetadata": {
                            "groundingChunks": [
                                {"web": {"uri": "https://example.com/news", "title": "Example"}}
                            ]
                        },
                    }
                ]
            }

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

    text, sources = asyncio.run(gemini_service.generate_grounded_reply("latest news"))

    assert text == "Grounded answer"
    assert sources == [("Example", "https://example.com/news")]
    payload = captured["payload"]
    assert isinstance(payload, dict)
    assert payload["tools"] == [{"google_search": {}}]


def test_groq_function_call_path_refuses_plugin_tools_when_off(monkeypatch) -> None:
    _no_tools(monkeypatch)

    async def unused(name, args):
        return {"ok": True}

    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(
            groq_tool_service.generate_groq_function_call_reply(
                "hi",
                history=None,
                tool_declarations=[{"name": "github_list_branches", "parameters": {}}],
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
