"""The person's own details: save them, and read them back.

They are stored in the memory store, which is the same place the model's context is built from, so
there is one copy and not two. The details are also exposed as a tool - `get_profile` - because a
profile is not something every message needs. Sending it with every request costs tokens on turns that
never ask about it; asking for it costs one call on the turns that do.
"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.capabilities.connectors.store import list_memories, upsert_memory

router = APIRouter(tags=["profile"])

# The four fields that are the person's profile. Anything else in the memory store is something the
# model learned in conversation, and is not edited here.
FIELDS = ("name", "nickname", "profession", "default_language")


class ProfileRequest(BaseModel):
    name: str = Field(default="", max_length=80)
    nickname: str = Field(default="", max_length=80)
    profession: str = Field(default="", max_length=80)
    default_language: str = Field(default="", max_length=20)


def _owner(request: Request) -> str:
    owner = str(getattr(request.state, "principal_id", "")).strip()
    if not owner:
        raise HTTPException(status_code=401, detail="authenticated user required")
    return owner


def read_profile(user_id: str) -> dict[str, str]:
    """What is stored, field by field. Missing fields are empty strings, never guessed."""
    out = {field: "" for field in FIELDS}
    try:
        rows = list_memories(str(user_id or "").strip(), limit=40)
    except Exception:
        return out

    for row in rows:
        key = str(row.get("key") or "").strip().casefold()
        if key in out and not out[key]:
            out[key] = " ".join(str(row.get("value") or "").split()).strip()[:80]
    return out


@router.get("/profile")
async def get_profile(request: Request) -> dict[str, object]:
    return read_profile(_owner(request))


@router.post("/profile")
async def save_profile(request: Request, body: ProfileRequest) -> dict[str, object]:
    owner = _owner(request)

    saved: dict[str, str] = {}
    for field in FIELDS:
        value = str(getattr(body, field) or "").strip()
        if not value:
            continue
        upsert_memory(owner, field, value, 1.0, "profile")
        saved[field] = value

    return {"saved": saved, "profile": read_profile(owner)}
