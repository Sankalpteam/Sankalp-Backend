"""The developer endpoints the console calls.

The shapes are the console's, not mine: `keyList` reads `data.keys` as a map of id to fields, and
creation reads `created.key`. Changing either here breaks a screen that already works.
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from app.api.developer import keys, limits, models, usage

router = APIRouter(tags=["developer"])


class CreateKeyRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    env: str = Field(default="live", max_length=8)

    @field_validator("name", mode="before")
    @classmethod
    def _not_spaces(cls, value: object) -> object:
        text = str(value or "").strip()
        if not text:
            raise ValueError("name must contain something other than spaces")
        return text


class RevokeKeyRequest(BaseModel):
    key_id: str = Field(min_length=1, max_length=64)

    @field_validator("key_id", mode="before")
    @classmethod
    def _not_spaces(cls, value: object) -> object:
        text = str(value or "").strip()
        if not text:
            raise ValueError("key_id must contain something other than spaces")
        return text


def _owner(request: Request) -> str:
    owner = str(getattr(request.state, "principal_id", "")).strip()
    if not owner:
        raise HTTPException(status_code=401, detail="authenticated user required")
    return owner


@router.get("/keys")
async def list_keys(request: Request) -> dict[str, Any]:
    """A map of id to fields, which is what the console's keyList reads."""
    rows = keys.list_for(_owner(request))
    return {"keys": {row["id"]: {k: v for k, v in row.items() if k != "id"} for row in rows}}


@router.get("/limits")
async def get_limits(request: Request) -> dict[str, Any]:
    """What is actually enforced, from the module that enforces it."""
    _owner(request)
    return limits.report()


@router.get("/models")
async def get_models(request: Request) -> dict[str, Any]:
    """The models this deployment answers with, from its own configuration."""
    _owner(request)
    return {"data": models.catalogue()}


@router.get("/usage")
async def get_usage(request: Request) -> dict[str, Any]:
    """The months this account has spent in, from the trace rows that recorded it."""
    return {"usage": usage.for_user(_owner(request))}


@router.post("/keys")
async def create_key(request: Request, body: CreateKeyRequest) -> dict[str, Any]:
    """The only time the key itself is ever returned."""
    created = keys.create(_owner(request), body.name, env=body.env)
    return created


@router.post("/keys/revoke")
async def revoke_key(request: Request, body: RevokeKeyRequest) -> dict[str, Any]:
    if not keys.revoke(_owner(request), body.key_id):
        raise HTTPException(status_code=404, detail="no such key")
    return {"revoked": True, "key_id": body.key_id}
