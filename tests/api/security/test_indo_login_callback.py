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


def test_callback_issues_a_backend_session_for_the_indo_address(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_AUTH_SECRET", "x" * 32)

    async def fake_exchange(code: str):
        assert code == "TESTCODE123456"
        return _tokens()

    saved = []
    monkeypatch.setattr(indo_login, "exchange_code", fake_exchange)
    monkeypatch.setattr(indo_login, "save_tokens", lambda address, tokens: saved.append((address, tokens)))

    result = asyncio.run(
        indo_login.sign_in_callback(indo_login.CodeBody(code="TESTCODE123456"))
    )

    assert result["signed_in"] is True
    assert result["user_id"] == "tester@example.com"
    assert result["email"] == "tester@example.com"
    assert result["full_name"] == "Test User"
    assert "firebase_token" not in result
    assert extract_principal(f"Bearer {result['session_token']}") == "tester@example.com"
    assert saved[0][0] == "tester@example.com"


def test_callback_logs_when_session_secret_is_missing(monkeypatch, caplog) -> None:
    monkeypatch.delenv("INDOONE_AUTH_SECRET", raising=False)

    async def fake_exchange(code: str):
        return _tokens()

    monkeypatch.setattr(indo_login, "exchange_code", fake_exchange)
    monkeypatch.setattr(indo_login, "save_tokens", lambda *args, **kwargs: None)

    result = asyncio.run(
        indo_login.sign_in_callback(indo_login.CodeBody(code="TESTCODE123456"))
    )

    assert result["signed_in"] is True
    assert result["session_token"] == ""
    assert "backend session token could not be created" in caplog.text
