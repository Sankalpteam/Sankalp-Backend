"""Calls into Indo Account for the login identity and this app's own section.

Indo Account holds the login identity only (address, created_at). Everything this app owns
for a person - plan, planEndsAt, planRenewalAt, status - is written into this app's own
section there and read back from it.

Every call carries two headers: the shared internal key and the account kind. The key is a
server secret and never reaches a browser.
"""

from __future__ import annotations

import os
from typing import Any

import httpx

DEFAULT_BASE_URL = "https://zst2ls3svytwsqa7mzg6yeet6a0vxdpy.lambda-url.ap-southeast-2.on.aws"
CLIENT_ID = "SANKALPA"
ACCOUNT_KIND = "personal"

# The fields this app is allowed to write. Anything else is dropped by Indo Account, so a
# typo would show up as a field that never comes back.
WRITABLE_FIELDS = ("plan", "planEndsAt", "planRenewalAt", "status")

_TIMEOUT_SECONDS = 10.0


def base_url() -> str:
    return (os.getenv("INDOONE_INDOACCOUNT_URL") or DEFAULT_BASE_URL).rstrip("/")


def _headers() -> dict[str, str]:
    key = os.getenv("INDOONE_INTERNAL_API_KEY", "").strip()

    if not key:
        raise RuntimeError("Indo Account is not configured: INDOONE_INTERNAL_API_KEY is missing.")

    return {"X-Internal-Key": key, "X-Account-Kind": ACCOUNT_KIND}


def _address(address: str) -> str:
    return str(address or "").strip().lower()


async def profile(address: str) -> dict[str, Any] | None:
    """The login identity Indo Account holds. None when the address has no account."""
    address = _address(address)

    if not address:
        return None

    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.get(
            f"{base_url()}/api/v1/internal/profile/{address}", headers=_headers()
        )

    if response.status_code == 404:
        return None

    response.raise_for_status()
    return response.json()


async def app_section(address: str) -> dict[str, Any]:
    """This app's own section for the person: plan, planEndsAt, planRenewalAt, status."""
    address = _address(address)

    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.get(
            f"{base_url()}/api/v1/internal/apps/sankalpa/{address}", headers=_headers()
        )

    if response.status_code == 404:
        return {}

    response.raise_for_status()
    return response.json() or {}


async def save_app_section(address: str, fields: dict[str, Any]) -> dict[str, Any]:
    """Write the fields this app owns. Unknown fields are dropped here, not sent."""
    address = _address(address)
    body = {name: fields[name] for name in WRITABLE_FIELDS if name in fields}

    if not body:
        return {}

    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.patch(
            f"{base_url()}/api/v1/internal/apps/sankalpa/{address}",
            headers=_headers(),
            json=body,
        )

    response.raise_for_status()
    return response.json() or {}


async def exchange_code(code: str) -> dict[str, Any]:
    """Turn the ?code= Indo Account sent the person back with into tokens.

    The access token lasts an hour and the refresh token 30 days; both stay on the server.
    """
    code = str(code or "").strip()

    if not code:
        raise RuntimeError("A sign-in code is required.")

    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.post(
            f"{base_url()}/api/v1/internal/token",
            headers=_headers(),
            json={"code": code, "client_id": CLIENT_ID},
        )

    response.raise_for_status()
    return response.json() or {}


async def refresh_tokens(refresh_token: str) -> dict[str, Any]:
    """A new access token and a new refresh token. The one sent dies."""
    refresh_token = str(refresh_token or "").strip()

    if not refresh_token:
        raise RuntimeError("A refresh token is required.")

    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.post(
            f"{base_url()}/api/v1/internal/token/refresh",
            headers=_headers(),
            json={"refresh_token": refresh_token, "client_id": CLIENT_ID},
        )

    response.raise_for_status()
    return response.json() or {}


async def token_is_valid(access_token: str) -> dict[str, Any] | None:
    """Who this access token belongs to, or None when it is no longer valid."""
    access_token = str(access_token or "").strip()

    if not access_token:
        return None

    headers = dict(_headers())
    headers["Authorization"] = f"Bearer {access_token}"

    async with httpx.AsyncClient(timeout=_TIMEOUT_SECONDS) as client:
        response = await client.get(f"{base_url()}/api/v1/internal/token", headers=headers)

    if response.status_code == 401:
        return None

    response.raise_for_status()
    return response.json() or None
