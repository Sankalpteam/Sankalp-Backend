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


def seed_profile(user_id: str, name: str) -> bool:
    """Save a name the sign-in identity gave, but only when the profile has none yet.

    The assistant reads the profile from this store, not from Firestore. The Indo Account
    callback already knows the person's name, so writing it here means the first message can be
    answered by name - even before the Profile screen is opened. A name the person saved
    themselves is never overwritten by a later sign-in.
    """
    owner = str(user_id or "").strip()
    clean = " ".join(str(name or "").split()).strip()[:80]

    if not owner or not clean:
        return False

    try:
        if read_profile(owner).get("name"):
            return False
        upsert_memory(owner, "name", clean, 1.0, "profile")
        return True
    except Exception:
        return False


def copy_profile(source_user: str, target_user: str) -> int:
    """Copy profile fields to another id where the target has none.

    The session token is keyed by the Firebase uid when the Firebase sign-in worked and by the
    Indo Account email when it did not. When that changes between two sign-ins, the profile has
    to follow the person or the assistant forgets a name that was already saved.
    """
    source = str(source_user or "").strip()
    target = str(target_user or "").strip()

    if not source or not target or source == target:
        return 0

    try:
        values = read_profile(source)
        existing = read_profile(target)
    except Exception:
        return 0

    copied = 0
    for field in FIELDS:
        value = values.get(field) or ""

        if not value or existing.get(field):
            continue

        try:
            upsert_memory(target, field, value, 1.0, "profile")
            copied += 1
        except Exception:
            continue
    return copied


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
