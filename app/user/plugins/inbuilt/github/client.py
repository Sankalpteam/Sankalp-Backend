"""Every request to GitHub goes through here.

One place for the base URL, the headers and the token, so a tool file never repeats them and never
holds a token of its own.
"""

from __future__ import annotations

from typing import Any

import httpx

from app.capabilities.connectors.store import get_integration_token

BASE_URL = "https://api.github.com"
TIMEOUT_SECONDS = 20.0


class GitHubNotConnected(ValueError):
    """No stored GitHub token for this account.

    A ValueError, not a RuntimeError, because every route already catches ValueError and answers 400 -
    "GitHub is not connected for this account". A RuntimeError walked past those handlers and became a
    500, which tells the person the server broke when nothing did.
    """


def headers(access_token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {access_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def token_for(user_id: str) -> str:
    """The account's GitHub token, or a refusal that says why."""
    user = (user_id or "").strip()
    if not user:
        raise ValueError("user_id is required")
    row = get_integration_token(user, "github")
    if row is None:
        raise GitHubNotConnected(
            "GitHub is not connected for this account. Open Plugins, connect GitHub, then retry."
        )
    # The stored value is encrypted at rest. Returning it as it sits would send ciphertext to GitHub
    # in an Authorization header - a 401 for every call, and a token that looks present everywhere it
    # is checked. This is the one line that must not be skipped when the token read is rewritten.
    from app.capabilities.connectors.integrations import _fernet

    stored = getattr(row, "access_token", None)
    if stored is None and isinstance(row, dict):
        stored = row.get("access_token")
    if not stored:
        raise GitHubNotConnected(
            "The saved GitHub authorization is empty. Open Plugins, choose GitHub, reconnect, then retry."
        )
    try:
        return _fernet().decrypt(bytes(stored)).decode("utf-8")
    except Exception as exc:  # noqa: BLE001 - any failure here means the same thing to the person
        raise GitHubNotConnected(
            "The saved GitHub authorization cannot be read. Open Plugins, choose GitHub, reconnect."
        ) from exc


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=TIMEOUT_SECONDS)


async def get(user_id: str, path: str, **params: Any) -> Any:
    """A GET against the API, parsed. Raises httpx.HTTPStatusError on a refusal."""
    async with client() as http:
        response = await http.get(f"{BASE_URL}{path}", headers=headers(token_for(user_id)), params=params)
        response.raise_for_status()
        return response.json()


async def send(user_id: str, method: str, path: str, payload: dict[str, Any] | None = None) -> Any:
    """A write against the API. The caller decides what the body means."""
    async with client() as http:
        response = await http.request(
            method, f"{BASE_URL}{path}", headers=headers(token_for(user_id)), json=payload
        )
        response.raise_for_status()
        return response.json() if response.content else {}
