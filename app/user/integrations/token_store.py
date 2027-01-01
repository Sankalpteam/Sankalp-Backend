"""Where a signed-in person's Indo Account tokens live.

Firestore, under the person's own document. The tokens never reach a browser: the browser
holds a session id and the server looks the tokens up.
"""

from __future__ import annotations

import logging
import os

logger = logging.getLogger("sankalpvibe.auth")

_app = None


def firebase_app():
    """The Firebase Admin app, built once from the service account file."""
    import firebase_admin
    from firebase_admin import credentials

    if firebase_admin._apps:
        return firebase_admin.get_app()

    path = os.getenv("INDOONE_FIREBASE_CREDENTIALS", "").strip()

    if not path:
        raise RuntimeError("INDOONE_FIREBASE_CREDENTIALS is not configured.")

    return firebase_admin.initialize_app(credentials.Certificate(path))


def _firestore():
    """The Firestore client, built once from the service account file."""
    global _app

    if _app is not None:
        return _app

    firebase_app()

    from firebase_admin import firestore

    _app = firestore.client()
    return _app


def save_tokens(user_id: str, tokens: dict) -> None:
    """Store the access and refresh token for one person, replacing what was there."""
    user_id = str(user_id or "").strip().lower()

    if not user_id:
        raise RuntimeError("A user id is required to store tokens.")

    document = _firestore().collection("users").document(user_id)

    document.set(
        {
            "indo_account": {
                "access_token": str(tokens.get("access_token") or ""),
                "refresh_token": str(tokens.get("refresh_token") or ""),
                "expires_in": int(tokens.get("expires_in") or 0),
            }
        },
        merge=True,
    )


def read_tokens(user_id: str) -> dict:
    """The stored tokens for one person, or an empty dict when there are none."""
    user_id = str(user_id or "").strip().lower()

    if not user_id:
        return {}

    snapshot = _firestore().collection("users").document(user_id).get()

    if not snapshot.exists:
        return {}

    return dict((snapshot.to_dict() or {}).get("indo_account") or {})
