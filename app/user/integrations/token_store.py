"""Where a signed-in person's Indo Account tokens live.

Firestore, under the person's own document. The tokens never reach a browser: the browser
holds a session id and the server looks the tokens up.
"""

from __future__ import annotations

import base64
import binascii
import json
import logging
import os

logger = logging.getLogger("sankalpvibe.auth")

_app = None

# The web and Android apps sign in to this Firebase project. A custom token minted from a
# service account in another project is refused by the browser, so a different project id is
# worth a clear line in the log instead of a silent "Please sign in again" later.
_WEB_FIREBASE_PROJECT_ID = "sankalp-2140d"

# Env names that may hold the service account. A deployment dashboard usually gives one env
# var; the value may be a file path or the JSON content itself (pasted as one line or base64).
_CREDENTIAL_ENV_NAMES = (
    "INDOONE_FIREBASE_CREDENTIALS",
    "FIREBASE_CREDENTIALS",
    "FIREBASE_SERVICE_ACCOUNT",
    "FIREBASE_SERVICE_ACCOUNT_JSON",
    "GOOGLE_APPLICATION_CREDENTIALS",
)


def _service_account_dict(text: str) -> dict:
    data = json.loads(text)

    if not isinstance(data, dict):
        raise ValueError("service account JSON must be an object")

    private_key = data.get("private_key")

    if isinstance(private_key, str) and "\\n" in private_key:
        # A JSON file pasted into one env line keeps the escapes instead of newlines.
        data["private_key"] = private_key.replace("\\n", "\n")

    return data


def _credential_from_value(raw: str):
    """Build a Firebase credential from a file path, JSON text, or base64 JSON text."""
    from firebase_admin import credentials

    value = str(raw or "").strip()

    if not value:
        raise ValueError("empty value")

    if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
        value = value[1:-1].strip()

    if value.startswith("{"):
        return credentials.Certificate(_service_account_dict(value))

    candidate = os.path.expanduser(value)

    if os.path.isfile(candidate):
        return credentials.Certificate(candidate)

    try:
        decoded = base64.b64decode(value, validate=True).decode("utf-8")
    except (ValueError, binascii.Error, UnicodeDecodeError):
        decoded = ""

    if decoded.lstrip().startswith("{"):
        return credentials.Certificate(_service_account_dict(decoded))

    raise FileNotFoundError(f"service account file not found: {candidate}")


def firebase_configured() -> bool:
    """Whether any Firebase service account env var is set."""
    return any(os.getenv(name, "").strip() for name in _CREDENTIAL_ENV_NAMES)


def firebase_app():
    """The Firebase Admin app, built once from the service account."""
    import firebase_admin

    if firebase_admin._apps:
        return firebase_admin.get_app()

    problems: list[str] = []

    for name in _CREDENTIAL_ENV_NAMES:
        raw = os.getenv(name, "").strip()

        if not raw:
            continue

        try:
            credential = _credential_from_value(raw)
            app = firebase_admin.initialize_app(credential)
        except Exception as error:  # noqa: BLE001 - keep looking at the other env names
            problems.append(f"{name}: {error}")
            continue

        project_id = str(getattr(app, "project_id", "") or getattr(credential, "project_id", "") or "")
        logger.info("Firebase Admin initialized from %s (project %s).", name, project_id or "unknown")

        if project_id and project_id != _WEB_FIREBASE_PROJECT_ID:
            logger.warning(
                "Firebase Admin project %s differs from the web project %s; the browser can "
                "refuse custom tokens minted for another project. Use the service account of "
                "the %s project.",
                project_id,
                _WEB_FIREBASE_PROJECT_ID,
                _WEB_FIREBASE_PROJECT_ID,
            )

        return app

    if problems:
        raise RuntimeError(
            "Firebase Admin credentials could not be loaded ("
            + "; ".join(problems)
            + "). Set INDOONE_FIREBASE_CREDENTIALS to the service account JSON file path or its JSON content."
        )

    raise RuntimeError(
        "INDOONE_FIREBASE_CREDENTIALS is not configured. Set it to the Firebase service account "
        "JSON file path or its JSON content."
    )


def _firestore():
    """The Firestore client, built once from the service account file."""
    global _app

    if _app is not None:
        return _app

    firebase_app()

    from firebase_admin import firestore

    _app = firestore.client()
    return _app


def firestore_client():
    """The Firestore client used by the server for conversations and tokens."""
    return _firestore()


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
