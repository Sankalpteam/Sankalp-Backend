"""The MCP endpoints the web calls.

Add, list, remove, and one that asks a server what it can do. The last one is the reason MCP is worth
having: the tools arrive when they are asked for, not with every message.
"""
from __future__ import annotations

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.user.plugins.mcp import servers

router = APIRouter(prefix="/mcp", tags=["mcp"])

# A server that has not answered in this long is not going to answer in a conversation either.
_TIMEOUT = httpx.Timeout(8.0, connect=4.0)


class CreateServerRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    url: str = Field(min_length=1, max_length=500)
    token: str = Field(default="", max_length=2000)


def _owner(request: Request) -> str:
    owner = str(getattr(request.state, "principal_id", "")).strip()
    if not owner:
        raise HTTPException(status_code=401, detail="authenticated user required")
    return owner


@router.get("/servers")
async def list_servers(request: Request) -> dict[str, object]:
    return {"servers": servers.list_for(_owner(request))}


@router.post("/servers")
async def create_server(request: Request, body: CreateServerRequest) -> dict[str, object]:
    try:
        return servers.create(_owner(request), body.name, body.url, body.token)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/servers/{server_id}/remove")
async def remove_server(request: Request, server_id: str) -> dict[str, object]:
    if not servers.remove(_owner(request), server_id):
        raise HTTPException(status_code=404, detail="no such server")
    return {"removed": True, "id": server_id}


@router.post("/servers/{server_id}/tools")
async def server_tools(request: Request, server_id: str) -> dict[str, object]:
    """Ask the server what it offers, now, rather than carrying it in every prompt.

    This is a JSON-RPC `tools/list` over HTTP, which is the transport MCP uses. A server that does not
    answer is reported as unreachable with its own words, because "could not connect" tells a person
    nothing they can act on.
    """
    owner = _owner(request)
    token = servers.token_for(owner, server_id)

    match = [s for s in servers.list_for(owner) if s["id"] == server_id]
    if not match:
        raise HTTPException(status_code=404, detail="no such server")

    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"

    payload = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            response = await client.post(match[0]["url"], json=payload, headers=headers)
    except httpx.HTTPError as exc:
        servers.record_error(owner, server_id, f"did not answer: {exc}")
        raise HTTPException(status_code=502, detail=f"the server did not answer: {exc}") from exc

    if response.status_code >= 400:
        servers.record_error(owner, server_id, f"answered {response.status_code}")
        raise HTTPException(
            status_code=502,
            detail=f"the server answered {response.status_code}",
        )

    try:
        body = response.json()
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="the server did not answer with JSON") from exc

    raw_tools = ((body or {}).get("result") or {}).get("tools") or []

    tools = [
        {
            "name": str(tool.get("name") or ""),
            "description": str(tool.get("description") or "")[:400],
        }
        for tool in raw_tools
        if isinstance(tool, dict) and str(tool.get("name") or "").strip()
    ]

    # Cached so the chat screen can show what this server offers without calling it on every load.
    # A refresh asks the server again, so the cache can never be the only answer.
    servers.save_tools(owner, server_id, tools)

    return {"id": server_id, "name": match[0]["name"], "tools": tools}
