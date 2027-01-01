"""The signed-in person's account details, read on demand from Indo Account.

No copy is kept here: the name and email come from Indo Account, and the plan comes from
this app's own section in Indo Account (apps/sankalpa/{address}). The backend SQLite store
holds none of these fields.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from app.user.integrations import indoaccount

router = APIRouter(tags=["profile"])


def account_address(principal: str) -> str:
    """The Indo Account address for a session principal, or '' when it is not an address."""
    value = str(principal or "").strip().lower()
    return value if "@" in value else ""


async def read_me(address: str) -> dict[str, str]:
    """full_name, email and plan, fetched from Indo Account on every call."""
    address = str(address or "").strip().lower()
    profile = await indoaccount.profile(address) or {}
    section = await indoaccount.app_section(address) or {}

    full_name = str(
        profile.get("full_name")
        or profile.get("name")
        or profile.get("display_name")
        or ""
    ).strip()
    email = str(
        profile.get("email")
        or profile.get("eyemail_id")
        or profile.get("address")
        or address
    ).strip().lower()
    plan = str(section.get("plan") or profile.get("plan") or "").strip()

    return {"full_name": full_name, "email": email, "plan": plan}


async def full_name_for(principal: str) -> str:
    """The person's real name for the model's instruction, or '' when unavailable."""
    address = account_address(principal)

    if not address:
        return ""

    try:
        profile = await indoaccount.profile(address) or {}
    except Exception:
        return ""

    return str(
        profile.get("full_name")
        or profile.get("name")
        or profile.get("display_name")
        or ""
    ).strip()


@router.get("/v1/me")
async def get_me(request: Request) -> dict[str, str]:
    principal = str(getattr(request.state, "principal_id", "")).strip()
    address = account_address(principal)

    if not address:
        raise HTTPException(status_code=401, detail="Please sign in again.")

    try:
        return await read_me(address)
    except HTTPException:
        raise
    except Exception as error:
        raise HTTPException(status_code=502, detail="Your Indo Account could not be read.") from error
