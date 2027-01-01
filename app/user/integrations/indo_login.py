"""The sign-in callback: Indo Account sends the person back with ?code=.

The code is single use and lives sixty seconds, so it is exchanged at once for tokens. Only
the identity goes back to the caller; the tokens stay on the server.
"""

from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.server.security.auth import issue_session_token
from app.user.integrations.indoaccount import exchange_code
from app.user.integrations.token_store import firebase_app, save_tokens

logger = logging.getLogger("sankalpvibe.auth")

router = APIRouter(tags=["auth"])


def _firebase_sign_in(email: str, full_name: str = "") -> tuple[str, str]:
    """Find or create the Firebase Authentication user and return (uid, custom token).

    Indo Account holds the login identity, but the app, chat and Firestore all use a
    Firebase session. Without a real Firebase user the browser had no email and no ID
    token, so sending a message failed and the profile showed no address.
    """
    from firebase_admin import auth as firebase_auth

    firebase_app()
    display_name = str(full_name or "").strip() or None

    try:
        user = firebase_auth.get_user_by_email(email)
    except firebase_auth.UserNotFoundError:
        try:
            user = firebase_auth.create_user(
                email=email,
                email_verified=True,
                display_name=display_name,
            )
        except firebase_auth.EmailAlreadyExistsError:
            user = firebase_auth.get_user_by_email(email)

    updates: dict[str, object] = {}

    if not getattr(user, "email_verified", False):
        updates["email_verified"] = True

    if display_name and not str(getattr(user, "display_name", "") or "").strip():
        updates["display_name"] = display_name

    if updates:
        user = firebase_auth.update_user(user.uid, **updates)

    custom_token = firebase_auth.create_custom_token(user.uid)

    if isinstance(custom_token, bytes):
        custom_token = custom_token.decode("utf-8")

    return str(user.uid), str(custom_token)


def _remember_login_profile(owner: str, address: str, full_name: str) -> None:
    """Save the name Indo Account gave to the store the assistant reads.

    Firestore is not where the model reads the profile from: the backend memory store is.
    The callback already returns the person's name, so writing it here lets the first chat
    message know who it is talking to - even when Firebase Admin is not configured and the
    Profile screen was never opened. When Firebase changes the session owner from the email
    to the uid, the profile is copied across so the name is not lost.
    """
    from app.user.profile import copy_profile, seed_profile

    try:
        if "@" in address and owner and owner != address:
            copy_profile(address, owner)
            copy_profile(owner, address)

        if full_name:
            seed_profile(owner, full_name)

            if "@" in address and owner != address:
                seed_profile(address, full_name)
    except Exception as error:  # noqa: BLE001 - a sign-in must not fail over the profile copy
        logger.warning("The sign-in profile could not be saved: %s", error)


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

    try:
        save_tokens(address, tokens)
    except Exception as error:
        logger.error("The sign-in tokens could not be stored: %s", error)

    firebase_uid = ""
    firebase_token = ""

    if "@" in address:
        try:
            firebase_uid, firebase_token = await asyncio.to_thread(
                _firebase_sign_in, address, full_name
            )
        except Exception as error:
            logger.error("The Firebase sign-in could not be created: %s", error)

    # The browser cannot always become a Firebase user - credentials may be missing, or the
    # service account may belong to a different project than the web app. The signed backend
    # session token keeps chat and the other API calls working in that case. When Firebase did
    # work, both tokens carry the same uid.
    session_token = ""
    session_user = firebase_uid or address

    if session_user:
        try:
            session_token = issue_session_token(session_user)
        except Exception as error:
            logger.error("The backend session token could not be created: %s", error)

    if session_user:
        _remember_login_profile(session_user, address, full_name)

    return {
        "signed_in": True,
        "user_id": dict(tokens).get("user_id") or dict(tokens).get("eyemail_id") or "",
        "full_name": full_name,
        "email": address,
        "firebase_uid": firebase_uid,
        "firebase_token": firebase_token,
        "session_token": session_token,
    }
