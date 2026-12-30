"""A person's MCP servers, as tools the model can choose.

Nothing here inspects the message. The declarations go to the model with the request, exactly like the
built-in tools, and the model decides whether any of them answers the question. That is the whole point
of the exercise: no keyword matching, no letter checks - a decision made by the model, not by us.

Names are prefixed so a server tool can never shadow a built-in one.
"""
from __future__ import annotations

import re
from typing import Any

import httpx

from app.ai.gateway.provider_policy import model_tools_enabled
from app.user.plugins.mcp import servers

PREFIX = "mcp__"

# A server that has not answered in this long will not answer inside a conversation either.
_TIMEOUT = httpx.Timeout(15.0, connect=5.0)

_SAFE = re.compile(r"[^a-zA-Z0-9_]")


def _slug(value: str, limit: int = 24) -> str:
    cleaned = _SAFE.sub("_", value).strip("_").lower()
    return (cleaned or "server")[:limit]


def tool_name(server_name: str, server_id: str, tool: str) -> str:
    """A name that is stable, unique and legal for a function declaration."""
    return f"{PREFIX}{_slug(server_name)}_{_slug(server_id, 8)}__{_slug(tool, 40)}"


def declarations_for(user_id: str) -> list[dict[str, Any]]:
    """Every tool from every connected server, in the model's own format.

    Servers that have never answered contribute nothing: a declaration whose tool cannot be called is
    worse than no declaration, because the model would choose it and then fail.
    """
    if not model_tools_enabled():
        return []
    owner = str(user_id or "").strip()
    if not owner:
        return []

    out: list[dict[str, Any]] = []
    for server in servers.list_for(owner):
        if not server.get("enabled", True):
            continue
        for tool in server.get("tools") or []:
            name = str(tool.get("name") or "").strip()
            if not name:
                continue
            out.append(
                {
                    "name": tool_name(str(server.get("name") or ""), str(server.get("id") or ""), name),
                    "description": (str(tool.get("description") or "").strip() or name)[:400],
                    # The model supplies arguments; the server validates them. Declaring an empty
                    # object would tell the model it takes none, which is a lie for most tools.
                    "parameters": {
                        "type": "object",
                        "properties": {},
                        "additionalProperties": True,
                    },
                }
            )
    return out


def _resolve(user_id: str, name: str) -> tuple[dict[str, Any], str] | None:
    """Which server and which tool a prefixed name refers to."""
    for server in servers.list_for(user_id):
        for tool in server.get("tools") or []:
            candidate = tool_name(str(server.get("name") or ""), str(server.get("id") or ""), str(tool.get("name") or ""))
            if candidate == name:
                return server, str(tool.get("name") or "")
    return None


async def call(user_id: str, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
    """Ask the server to run the tool the model chose.

    A JSON-RPC `tools/call` over HTTP, which is what MCP uses. The server's own answer is returned
    unchanged - summarising it here would be this layer deciding what matters.
    """
    if not model_tools_enabled():
        return {"ok": False, "code": "UNKNOWN_TOOL", "error": "tool is not available"}
    found = _resolve(str(user_id or "").strip(), name)
    if found is None:
        return {"ok": False, "error": "no such tool"}

    server, tool = found
    token = servers.token_for(user_id, str(server.get("id") or ""))

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": arguments or {}},
    }

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(str(server.get("url") or ""), json=payload, headers=headers)
    except httpx.HTTPError as exc:
        return {"ok": False, "error": f"{server.get('name')} did not answer: {exc}"}

    if response.status_code >= 400:
        return {"ok": False, "error": f"{server.get('name')} answered {response.status_code}"}

    try:
        body = response.json()
    except ValueError:
        return {"ok": False, "error": f"{server.get('name')} did not answer with JSON"}

    if (body or {}).get("error"):
        return {"ok": False, "error": str((body or {}).get("error"))[:300]}

    return {"ok": True, "result": (body or {}).get("result")}
