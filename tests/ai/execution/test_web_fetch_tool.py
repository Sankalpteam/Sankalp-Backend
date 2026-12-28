"""web_fetch_page: read a public link for every user, in any language, on every surface.

The model chooses the tool; the web supervisor owns the private-network perimeter, HTML
purification and the text budget. These tests cover the declaration gate, the dispatcher and
the default fetcher's redirect and content-type rules.
"""

from __future__ import annotations

import json

import pytest

from app.ai.execution import tool_loop
from app.ai.execution.request_context import language_rule_line
from app.ai.gateway import gemini_service
from app.ai.gateway.ai_rules import tool_system_instruction
from app.tools.web_research import supervisor as web

PUBLIC = lambda host: ["93.184.216.34"]  # noqa: E731


def _off(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def test_web_fetch_page_is_a_core_declaration_when_plugin_tools_are_off(monkeypatch) -> None:
    _off(monkeypatch)

    declarations = tool_loop.model_tool_declarations("u1", full=True)
    assert [item["name"] for item in declarations] == [
        "calculator",
        "festival_lookup",
        "current_time",
        "search_web",
        "web_fetch_page",
    ]
    fetch = next(item for item in declarations if item["name"] == "web_fetch_page")
    assert fetch["parameters"]["required"] == ["url"]
    assert "url" in fetch["parameters"]["properties"]


def test_core_prompt_requests_web_fetch_page_and_supports_any_language(monkeypatch) -> None:
    _off(monkeypatch)

    prompt = tool_system_instruction()
    assert "You have five tools" in prompt
    assert "web_fetch_page" in prompt
    # Core prompt stays free of disabled plugin wording.
    for word in (
        "github", "gmail", "zoho", "instagram", "email",
        "repository", "branch", "plugin", "connector",
    ):
        assert word not in prompt.lower()

    language_rule = language_rule_line()
    assert "whatever that language is" in language_rule
    assert "Any other language" in language_rule


@pytest.mark.asyncio
async def test_dispatch_reads_a_public_link_through_the_supervisor(monkeypatch) -> None:
    _off(monkeypatch)
    requested: list[str] = []

    async def fake_fetcher(url: str) -> str:
        requested.append(url)
        return (
            "<html><head><title>IPO page</title><style>x{}</style></head>"
            "<body><script>bad()</script><nav>Home</nav>"
            "<p>The listing date is not announced.</p></body></html>"
        )

    monkeypatch.setattr(web, "_default_fetcher", lambda **kwargs: fake_fetcher)
    monkeypatch.setattr(web, "_resolver", lambda host: ["93.184.216.34"])

    result = await tool_loop.dispatch_tool(
        "u1",
        "c1",
        "web_fetch_page",
        {"url": "example.com/ipo?utm_source=chat"},
    )

    assert result["ok"] is True
    assert result["result"]["status"] == "ok"
    assert result["result"]["url"] == "https://example.com/ipo"
    assert result["result"]["domain"] == "example.com"
    assert result["result"]["text"] == "The listing date is not announced."
    assert requested == ["https://example.com/ipo"]


@pytest.mark.asyncio
async def test_dispatch_refuses_a_private_link_without_fetching(monkeypatch) -> None:
    _off(monkeypatch)
    called: list[str] = []

    async def fake_fetcher(url: str) -> str:
        called.append(url)
        return "<p>internal secret</p>"

    monkeypatch.setattr(web, "_default_fetcher", lambda **kwargs: fake_fetcher)

    result = await tool_loop.dispatch_tool(
        "u1", "c1", "web_fetch_page", {"url": "http://127.0.0.1:8000/admin"}
    )

    assert result["ok"] is False
    assert result["code"] == "FETCH_BLOCKED_URL"
    assert called == []


@pytest.mark.asyncio
async def test_dispatch_reports_a_page_with_no_readable_text(monkeypatch) -> None:
    _off(monkeypatch)

    async def fake_fetcher(url: str) -> str:
        return "<html><body><script>only JavaScript()</script></body></html>"

    monkeypatch.setattr(web, "_default_fetcher", lambda **kwargs: fake_fetcher)
    monkeypatch.setattr(web, "_resolver", lambda host: ["93.184.216.34"])

    result = await tool_loop.dispatch_tool(
        "u1", "c1", "web_fetch_page", {"url": "https://example.com/empty"}
    )

    assert result["ok"] is False
    assert result["code"] == "FETCH_EMPTY_PAGE"


@pytest.mark.asyncio
async def test_tool_loop_offers_web_fetch_page_and_runs_it_when_plugins_are_off(monkeypatch) -> None:
    _off(monkeypatch)
    monkeypatch.setenv("INDOONE_MODEL_BACKEND", "gemini")

    async def fake_fetcher(url: str) -> str:
        return "<p>Jio IPO listing date is not announced.</p>"

    monkeypatch.setattr(web, "_default_fetcher", lambda **kwargs: fake_fetcher)
    monkeypatch.setattr(web, "_resolver", lambda host: ["93.184.216.34"])

    seen: dict[str, object] = {}

    async def fake_function_reply(message, **kwargs):
        if kwargs.get("max_tool_rounds") == 0:
            return "OK"
        declarations = kwargs["tool_declarations"]()
        seen["names"] = [item["name"] for item in declarations]
        seen["result"] = await kwargs["execute_tool"](
            "web_fetch_page", {"url": "https://example.com/jio"}
        )
        return "The listing date is not announced."

    monkeypatch.setattr(gemini_service, "generate_gemini_function_call_reply", fake_function_reply)

    answer = await tool_loop.run_tool_loop(
        "u1",
        "c1",
        "ಈ ಲಿಂಕ್ ಓದು https://example.com/jio",
        history=[],
        surface="api",
    )

    assert answer == "The listing date is not announced."
    assert seen["names"] == [
        "calculator",
        "festival_lookup",
        "current_time",
        "search_web",
        "web_fetch_page",
    ]
    result = seen["result"]
    assert isinstance(result, dict)
    assert result["ok"] is True
    assert "not announced" in result["result"]["text"]


def test_voice_offers_web_fetch_page_when_plugins_are_off(monkeypatch) -> None:
    _off(monkeypatch)
    from app.user.vibe import vibe as vibe_api

    names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    assert names == ["current_time", "search_web", "web_fetch_page"]


@pytest.mark.asyncio
async def test_default_fetcher_blocks_a_redirect_to_a_private_address(monkeypatch) -> None:
    """A public URL that bounces to localhost must be stopped before the second request."""
    requests: list[str] = []

    class FakeResponse:
        status_code = 302
        headers = {"location": "http://127.0.0.1/admin"}

    class FakeStream:
        async def __aenter__(self):
            return FakeResponse()

        async def __aexit__(self, *_args):
            return None

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url):
            requests.append(url)
            return FakeStream()

    monkeypatch.setattr(web.httpx, "AsyncClient", FakeClient)

    result = await web.validate_and_execute(
        web.WebToolCall("web_fetch_page", {"url": "https://example.com/start"}),
        resolver=PUBLIC,
    )

    assert result.success is False
    assert result.error_code == "BLOCKED_URL"
    assert requests == ["https://example.com/start"]


@pytest.mark.asyncio
async def test_default_fetcher_refuses_binary_content(monkeypatch) -> None:
    class FakeResponse:
        status_code = 200
        headers = {"content-type": "application/pdf"}

    class FakeStream:
        async def __aenter__(self):
            return FakeResponse()

        async def __aexit__(self, *_args):
            return None

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url):
            return FakeStream()

    monkeypatch.setattr(web.httpx, "AsyncClient", FakeClient)

    result = await web.validate_and_execute(
        web.WebToolCall("web_fetch_page", {"url": "https://example.com/file.pdf"}),
        resolver=PUBLIC,
    )

    assert result.success is False
    assert result.error_code == "UNSUPPORTED_CONTENT"


@pytest.mark.asyncio
async def test_default_fetcher_reads_public_html(monkeypatch) -> None:
    requests: list[str] = []

    class FakeResponse:
        status_code = 200
        headers = {"content-type": "text/html; charset=utf-8"}

        async def aiter_bytes(self):
            yield b"<html><body><p>Readable page text.</p></body></html>"

    class FakeStream:
        async def __aenter__(self):
            return FakeResponse()

        async def __aexit__(self, *_args):
            return None

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        def stream(self, method, url):
            requests.append(url)
            return FakeStream()

    monkeypatch.setattr(web.httpx, "AsyncClient", FakeClient)

    result = await web.validate_and_execute(
        web.WebToolCall("web_fetch_page", {"url": "https://example.com/page"}),
        resolver=PUBLIC,
    )

    assert result.success is True
    assert result.sanitized_output == "Readable page text."
    assert requests == ["https://example.com/page"]


def test_declaration_list_is_json_serialisable(monkeypatch) -> None:
    _off(monkeypatch)
    declarations = tool_loop.model_tool_declarations("u1", full=True)
    assert "web_fetch_page" in json.dumps(declarations)
