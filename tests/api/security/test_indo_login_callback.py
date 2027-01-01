import asyncio

from app.server.security.auth import extract_principal
from app.user.integrations import indo_login


def _tokens(**overrides):
    tokens = {
        "access_token": "access-abc",
        "refresh_token": "refresh-abc",
        "expires_in": 3600,
        "user_id": "tester@example.com",
        "full_name": "Test User",
    }
    tokens.update(overrides)
    return tokens


def test_callback_creates_firebase_sign_in(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_AUTH_SECRET", "x" * 32)

    async def fake_exchange(code: str):
        assert code == "TESTCODE123456"
        return _tokens()

    monkeypatch.setattr(indo_login, "exchange_code", fake_exchange)
    monkeypatch.setattr(indo_login, "save_tokens", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        indo_login,
        "_firebase_sign_in",
        lambda email, full_name="": ("firebase-uid-1", "custom-token-1"),
    )

    result = asyncio.run(
        indo_login.sign_in_callback(indo_login.CodeBody(code="TESTCODE123456"))
    )

    assert result["signed_in"] is True
    assert result["user_id"] == "tester@example.com"
    assert result["email"] == "tester@example.com"
    assert result["full_name"] == "Test User"
    assert result["firebase_uid"] == "firebase-uid-1"
    assert result["firebase_token"] == "custom-token-1"
    # The fallback session token uses the same uid when Firebase succeeded.
    assert extract_principal(f"Bearer {result['session_token']}") == "firebase-uid-1"


def test_callback_still_signs_in_when_firebase_is_not_configured(monkeypatch, caplog) -> None:
    monkeypatch.setenv("INDOONE_AUTH_SECRET", "x" * 32)

    async def fake_exchange(code: str):
        return _tokens()

    def fail_firebase(email: str, full_name: str = ""):
        raise RuntimeError("INDOONE_FIREBASE_CREDENTIALS is not configured.")

    monkeypatch.setattr(indo_login, "exchange_code", fake_exchange)
    monkeypatch.setattr(indo_login, "save_tokens", lambda *args, **kwargs: None)
    monkeypatch.setattr(indo_login, "_firebase_sign_in", fail_firebase)

    result = asyncio.run(
        indo_login.sign_in_callback(indo_login.CodeBody(code="TESTCODE123456"))
    )

    assert result["signed_in"] is True
    assert result["firebase_uid"] == ""
    assert result["firebase_token"] == ""
    assert "The Firebase sign-in could not be created" in caplog.text
    # Chat still gets a working bearer token, keyed by the Indo Account address.
    assert extract_principal(f"Bearer {result['session_token']}") == "tester@example.com"


def test_callback_logs_when_session_secret_is_missing(monkeypatch, caplog) -> None:
    monkeypatch.delenv("INDOONE_AUTH_SECRET", raising=False)

    async def fake_exchange(code: str):
        return _tokens()

    monkeypatch.setattr(indo_login, "exchange_code", fake_exchange)
    monkeypatch.setattr(indo_login, "save_tokens", lambda *args, **kwargs: None)
    monkeypatch.setattr(
        indo_login,
        "_firebase_sign_in",
        lambda email, full_name="": ("firebase-uid-1", "custom-token-1"),
    )

    result = asyncio.run(
        indo_login.sign_in_callback(indo_login.CodeBody(code="TESTCODE123456"))
    )

    assert result["signed_in"] is True
    assert result["session_token"] == ""
    assert "backend session token could not be created" in caplog.text


def test_firebase_sign_in_creates_missing_user(monkeypatch) -> None:
    import sys
    import types

    calls = []

    class UserNotFoundError(Exception):
        pass

    class EmailAlreadyExistsError(Exception):
        pass

    class FakeUser:
        uid = "new-uid"
        email_verified = True
        display_name = "Test User"

    def get_user_by_email(email: str):
        calls.append(("get", email))
        raise UserNotFoundError()

    def create_user(**kwargs):
        calls.append(("create", kwargs))
        return FakeUser()

    def create_custom_token(uid: str):
        calls.append(("token", uid))
        return b"custom-token-bytes"

    fake_auth = types.SimpleNamespace(
        UserNotFoundError=UserNotFoundError,
        EmailAlreadyExistsError=EmailAlreadyExistsError,
        get_user_by_email=get_user_by_email,
        create_user=create_user,
        create_custom_token=create_custom_token,
    )
    fake_admin = types.ModuleType("firebase_admin")
    fake_admin.auth = fake_auth
    monkeypatch.setitem(sys.modules, "firebase_admin", fake_admin)
    monkeypatch.setitem(sys.modules, "firebase_admin.auth", fake_auth)
    monkeypatch.setattr(indo_login, "firebase_app", lambda: object())

    uid, token = indo_login._firebase_sign_in("tester@example.com", "Test User")

    assert uid == "new-uid"
    assert token == "custom-token-bytes"
    assert ("get", "tester@example.com") in calls
    assert (
        "create",
        {"email": "tester@example.com", "email_verified": True, "display_name": "Test User"},
    ) in calls
