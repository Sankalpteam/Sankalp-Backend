"""The sign-in callback: Indo Account sends the person back with ?code=.

The code is single use and lives sixty seconds, so it is exchanged at once for tokens. Only
the identity and the backend session id go back to the caller; the Indo Account tokens stay
on the server in Firestore.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.server.security.auth import issue_session_token
from app.user.integrations.indoaccount import exchange_code
from app.user.integrations.token_store import save_tokens

logger = logging.getLogger("sankalpvibe.auth")

router = APIRouter(tags=["auth"])


class CodeBody(BaseModel):
    code: str = ""


@router.post("/v1/auth/callback")
async def sign_in_callback(body: CodeBody) -> dict[str, object]:
    code = str(body.code or "").strip()

    if not code:
        logger.error("Indo Account sign-in called without a code (body keys: %s)", sorted(body.model_dump().keys()))
        raise HTTPException(status_code=400, detail="A sign-in code is required.")

    try:
        tokens = await exchange_code(code)
    except Exception as error:
        logger.error("Indo Account sign-in failed: %s", error)
        raise HTTPException(status_code=401, detail="That sign-in is no longer valid.")

    if not tokens.get("access_token"):
        # The exchange answered, but not with a token. The keys say why (a detail message, a
        # different field name) without printing any token value.
        logger.error(
            "Indo Account sign-in answered without a token; keys: %s",
            sorted(tokens.keys()),
        )
        raise HTTPException(status_code=401, detail="That sign-in is no longer valid.")

    address = str(tokens.get("user_id") or tokens.get("eyemail_id") or "").strip().lower()
    full_name = str(tokens.get("full_name") or "").strip()

    if address:
        try:
            save_tokens(address, tokens)
        except Exception as error:
            logger.error("The sign-in tokens could not be stored: %s", error)

    # The browser holds one backend session id. Every backend call, including chat and the
    # profile read, uses this id; the browser never receives an Indo Account token or a
    # Firebase token.
    session_token = ""

    if address:
        try:
            session_token = issue_session_token(address)
        except Exception as error:
            logger.error("The backend session token could not be created: %s", error)

    return {
        "signed_in": True,
        "user_id": dict(tokens).get("user_id") or dict(tokens).get("eyemail_id") or "",
        "full_name": full_name,
        "email": address,
        "session_token": session_token,
    }
