"""Gemma 4 optional search function, implemented with keyless public providers."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import re
from typing import Any

import httpx

logger = logging.getLogger("sankalpvibe.research")

from app.tools.web_research.research import ResearchResult, build_free_research_provider
from app.ai.gateway.ai_rules import SEARCH_INVALID_QUERY, SEARCH_NO_RESULTS, SEARCH_UNAVAILABLE
from app.ai.gateway.provider_policy import model_tools_enabled

MAX_SEARCH_QUERY_LENGTH = 500
MAX_SEARCH_RESULTS = 8
_SEARCH_TOOL_NAME = "search_web"
_PRIVATE_QUERY_PATTERNS = (
    re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
    re.compile(r"\b(?:password|api[_ -]?key|access[_ -]?token|secret)\s*[:=]", re.IGNORECASE),
)


# "web research maadu", "search the web for ...", "internet alli huduku", "ಜಾಲದಲ್ಲಿ ಹುಡುಕು".
# A message that asks for research or names the web is asking for a search, and the
# declaration must not depend on the model choosing to discover the tool first - it did not,
# and answered from training memory instead.
#
# Kannada is matched without word boundaries: it agglutinates, so "ಜಾಲ" arrives as
# "ಜಾಲದಲ್ಲಿ" and a \b on either side of the stem would never fire.
@dataclass(frozen=True)
class SearchWebToolCall:
    query: str
    model_content: dict[str, Any]
    call_id: str | None = None
    site: str = ""


@dataclass(frozen=True)
class SearchWebToolResult:
    status: str
    results: tuple[ResearchResult, ...] = ()


# The model families that accept function declarations on this API. Gemma 4 was the only one
# while the account was on the free tier; the paid tier serves Gemini, so a check that only
# names gemma-4- silently took the search tool away from the model the moment the account was
# upgraded - the model could no longer decide to search, and nothing said so.
_FUNCTION_CALLING_FAMILIES = ("gemma-4-", "gemini-2.5-", "gemini-2.0-", "gemini-3")


def build_search_web_tools(model: str) -> list[dict[str, Any]]:
    """Expose a search tool to the models configured for Sankalp.

    Web research is a core tool: it stays on when the plugin tools are off, the same as the
    calculator and the calendar. Gating it on that switch is what left a live question with no
    search behind it.
    """
    name = model.strip().casefold()

    if not name.startswith(_FUNCTION_CALLING_FAMILIES):
        return []
    return [{
        "functionDeclarations": [{
            "name": _SEARCH_TOOL_NAME,
            "description": (
                "Search public web sources when the user needs current or recent facts, latest news, "
                "prices, availability, or explicitly requests online research. Festival and holiday dates, "
                "religious dates, auspicious times (muhurta), tithi and panchang are current information "
                "because they change every year - search for them rather than refusing. Do not call for "
                "stable evergreen questions. Never search private messages, email addresses, passwords, "
                "API keys, access tokens, or secrets."
            ),
            "parameters": {
                "type": "OBJECT",
                "properties": {
                    "query": {
                        "type": "STRING",
                        "description": "A concise public web query for the user's question.",
                    }
                },
                "required": ["query"],
            },
        }]
    }]


def extract_search_web_call(response_data: dict[str, Any]) -> SearchWebToolCall | None:
    """Parse a model-selected search_web call and preserve its full content."""
    candidates = response_data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return None
    candidate = candidates[0]
    if not isinstance(candidate, dict):
        return None
    content = candidate.get("content")
    if not isinstance(content, dict):
        return None
    parts = content.get("parts")
    if not isinstance(parts, list):
        return None
    for part in parts:
        if not isinstance(part, dict):
            continue
        fn = part.get("functionCall")
        if not isinstance(fn, dict) or fn.get("name") != _SEARCH_TOOL_NAME:
            continue
        args = fn.get("args")
        raw_query = args.get("query") if isinstance(args, dict) else None
        query = raw_query.strip() if isinstance(raw_query, str) else ""
        raw_id = fn.get("id")
        call_id = raw_id.strip() if isinstance(raw_id, str) and raw_id.strip() else None
        return SearchWebToolCall(query=query, model_content=content, call_id=call_id)
    return None


async def execute_search_web_call(call: SearchWebToolCall) -> SearchWebToolResult:
    """Run one bounded query with keyless public providers only."""
    query = " ".join(call.query.split())
    if (
        not query
        or len(query) > MAX_SEARCH_QUERY_LENGTH
        or any(pattern.search(query) for pattern in _PRIVATE_QUERY_PATTERNS)
    ):
        return SearchWebToolResult(status="invalid_query")
    try:
        provider = build_free_research_provider()
        # Which providers this process actually built decides what a failure means: if the
        # paid ones are absent, the key never reached the server, and no amount of retrying
        # will produce news.
        logger.info(
            "research providers built: %s query=%r",
            [type(item).__name__ for item in getattr(provider, "providers", [])],
            query[:80],
        )
        results = await provider.search(query, limit=MAX_SEARCH_RESULTS)
    except (RuntimeError, ValueError, httpx.HTTPError) as exc:
        logger.warning("research unavailable: query=%r error=%s", query[:80], exc)
        return SearchWebToolResult(status="unavailable")
    logger.info("research finished: results=%d query=%r", len(results), query[:80])
    # The model named a site: keep only that host's results, so "search the Gemini docs"
    # answers from those pages. Only a real host name counts - "Gemini docs" is a name, not a
    # domain, and filtering by it emptied every answer. If the filter leaves nothing the
    # unfiltered results are kept, because an empty list is worse than a wider search.
    host = str(call.site or "").strip().lower()
    host = host.removeprefix("https://").removeprefix("http://").split("/")[0].strip(".")

    if host and re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", host):
        kept = [item for item in results if host in item.url.lower()]
        if kept:
            results = kept

    return SearchWebToolResult(
        status="ok" if results else "no_results",
        results=tuple(results[:MAX_SEARCH_RESULTS]),
    )


def build_search_web_function_response(
    call: SearchWebToolCall,
    result: SearchWebToolResult,
) -> dict[str, Any]:
    """Format public search evidence as a Gemini function-response turn."""
    response: dict[str, Any] = {
        "status": result.status,
        "results": [
            {"title": item.title, "url": item.url, "snippet": item.snippet}
            for item in result.results
        ],
    }
    if result.status == "unavailable":
        response["message"] = SEARCH_UNAVAILABLE
    elif result.status == "no_results":
        response["message"] = SEARCH_NO_RESULTS
    elif result.status == "invalid_query":
        response["message"] = SEARCH_INVALID_QUERY
    function_response: dict[str, Any] = {"name": _SEARCH_TOOL_NAME, "response": response}
    if call.call_id:
        function_response["id"] = call.call_id
    # GenerateContent expects function responses inside a user-role Content turn.
    return {"role": "user", "parts": [{"functionResponse": function_response}]}
