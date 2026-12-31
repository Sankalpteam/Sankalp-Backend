"""Indo Account calls here when a person deletes their Indo Account.

The call carries the shared internal key and the address of the deleted account. Everything
this app keeps for that address is removed, so nothing is left behind for an account that no
longer exists.
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, Header, HTTPException, Request

from app.ai.memory.conversation_store import ConversationStore

logger = logging.getLogger("sankalpvibe.account")

router = APIRouter(tags=["integrations"])

_PAGE_SIZE = 100


def _authorized(headers_internal: str | None, headers_api_key: str | None) -> bool:
    """Both header spellings are accepted: Indo Account's own delete call uses X-API-Key."""
    expected = os.getenv("INDOONE_INTERNAL_API_KEY", "").strip()

    if not expected:
        logger.error("Account deletion refused: INDOONE_INTERNAL_API_KEY is not configured.")
        return False

    return expected in {(headers_internal or "").strip(), (headers_api_key or "").strip()}


@router.post("/v1/internal/account-deleted")
async def account_deleted(
    request: Request,
    x_internal_key: str | None = Header(default=None),
    x_api_key: str | None = Header(default=None),
) -> dict[str, object]:
    if not _authorized(x_internal_key, x_api_key):
        raise HTTPException(status_code=401, detail="Not authorized.")

    try:
        body = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="A JSON body is required.")

    address = str((body or {}).get("eyemail_id") or "").strip().lower()

    if not address:
        raise HTTPException(status_code=400, detail="eyemail_id is required.")

    store = ConversationStore()
    removed = 0

    while True:
        threads = store.list_for_user(address, limit=_PAGE_SIZE)

        if not threads:
            break

        for thread in threads:
            store.delete(str(thread["conversation_id"]), address)
            removed += 1

    logger.warning("Account deleted for %s: %s conversations removed.", address, removed)
    return {"deleted": True, "conversations_removed": removed}
