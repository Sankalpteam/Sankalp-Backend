"""Tests for the model registry, default-model setting and moved clients."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.models import registry
from app.ai.models.gemini import client as gemini_client
from app.ai.models.sarvam import client as sarvam_client


def test_registry_lists_both_models_with_their_folder_data() -> None:
    gemini = registry.get_model("gemini")
    sarvam = registry.get_model("sarvam")

    assert gemini["client"] is gemini_client
    assert gemini["model_id"] == gemini_client.MODEL_ID == "gemma-4-26b-a4b-it"
    assert gemini["key_env"] == gemini_client.API_KEY_ENV == "GEMINI_API_KEY"
    assert set(gemini["price"]) == {"input", "output"}

    assert sarvam["client"] is sarvam_client
    assert sarvam["model_id"] == sarvam_client.MODEL_ID == "sarvam-105b"
    assert sarvam["key_env"] == sarvam_client.API_KEY_ENV == "SARVAM_API_KEY"
    assert set(sarvam["price"]) == {"input", "output"}

    assert registry.get_model("  GEMINI  ") is gemini
    assert registry.REGISTRY is registry.MODELS


def test_old_gateway_imports_are_the_same_client_modules() -> None:
    from app.ai.gateway import gemini_service, sarvam_service

    assert gemini_service is gemini_client
    assert sarvam_service is sarvam_client
    assert callable(gemini_service.generate_gemini_reply)
    assert callable(gemini_service.generate_gemini_function_call_reply)
    assert callable(sarvam_service.generate_sarvam_reply)
    assert callable(sarvam_service.generate_sarvam_function_call_reply)


@pytest.mark.parametrize(("value", "expected"), [("sarvam", "sarvam"), ("gemini", "gemini")])
def test_default_model_switches_with_the_setting(monkeypatch, value, expected) -> None:
    monkeypatch.setenv("INDOONE_DEFAULT_MODEL", value)
    assert registry.default_model() == expected
    assert registry.validate_default_model() == expected


def test_default_model_is_gemini_when_unset(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_DEFAULT_MODEL", raising=False)
    assert registry.default_model() == "gemini"


def test_unknown_default_model_raises_a_clear_error(monkeypatch) -> None:
    monkeypatch.setenv("INDOONE_DEFAULT_MODEL", "missing-model")

    with pytest.raises(registry.UnknownModelError) as error:
        registry.default_model()

    message = str(error.value)
    assert "INDOONE_DEFAULT_MODEL" in message
    assert "missing-model" in message
    assert "gemini" in message and "sarvam" in message


def test_unknown_default_model_stops_startup(monkeypatch) -> None:
    from fastapi.testclient import TestClient

    from app.main import app

    monkeypatch.setenv("INDOONE_DEFAULT_MODEL", "missing-model")

    with pytest.raises(registry.UnknownModelError, match="not a registered model"):
        with TestClient(app):
            pass


def test_gemini_client_reads_its_default_from_the_registry_and_env_override(monkeypatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    assert gemini_client._get_config() == ("test-key", registry.model_id("gemini"))

    monkeypatch.setenv("GEMINI_MODEL", "another-gemini-model")
    assert gemini_client._get_config() == ("test-key", "another-gemini-model")


def test_sarvam_client_reads_its_default_from_the_registry_and_env_override(monkeypatch) -> None:
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.delenv("SARVAM_MODEL", raising=False)
    assert sarvam_client._get_config() == ("test-key", registry.model_id("sarvam"))

    monkeypatch.setenv("SARVAM_MODEL", "another-sarvam-model")
    assert sarvam_client._get_config() == ("test-key", "another-sarvam-model")


def test_both_clients_still_make_a_request(monkeypatch) -> None:
    import httpx

    captured: list[dict[str, object]] = []

    class FakeAsyncClient:
        def __init__(self, *, timeout: object) -> None:
            self.timeout = timeout

        async def __aenter__(self) -> "FakeAsyncClient":
            return self

        async def __aexit__(self, exc_type, exc, traceback) -> None:
            return None

        async def post(self, url: str, *, headers: dict[str, str], json: dict[str, object]):
            captured.append({"url": url, "headers": headers, "json": json})
            if "generativelanguage" in url:
                body = {
                    "candidates": [
                        {"content": {"parts": [{"text": "Gemini answer"}]}}
                    ],
                    "usageMetadata": {"promptTokenCount": 2, "candidatesTokenCount": 3},
                }
            else:
                body = {
                    "choices": [{"message": {"content": "Sarvam answer"}}],
                    "usage": {"prompt_tokens": 2, "completion_tokens": 3},
                }
            return httpx.Response(200, json=body)

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-key")
    monkeypatch.setenv("SARVAM_API_KEY", "sarvam-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("SARVAM_MODEL", raising=False)
    monkeypatch.setattr(gemini_client.httpx, "AsyncClient", FakeAsyncClient)
    monkeypatch.setattr(sarvam_client.httpx, "AsyncClient", FakeAsyncClient)

    assert asyncio.run(gemini_client.generate_gemini_reply("hello")) == "Gemini answer"
    assert asyncio.run(sarvam_client.generate_sarvam_reply("hello")) == "Sarvam answer"

    assert captured[0]["url"].endswith(
        f"models/{registry.model_id('gemini')}:generateContent"
    )
    assert captured[0]["headers"]["x-goog-api-key"] == "gemini-key"
    assert captured[1]["url"] == "https://api.sarvam.ai/v2/chat/completions"
    assert captured[1]["headers"]["api-subscription-key"] == "sarvam-key"
    assert captured[1]["json"]["model"] == registry.model_id("sarvam")


@pytest.mark.asyncio
async def test_default_model_setting_changes_the_chat_provider(monkeypatch) -> None:
    from app.ai.gateway import provider_policy, service

    calls: list[str] = []

    async def fake_sarvam(*_args, **_kwargs):
        calls.append("sarvam")
        return "Sarvam answer"

    async def fake_gemini(*_args, **_kwargs):
        calls.append("gemini")
        return "Gemini answer"

    monkeypatch.delenv("INDOONE_MODEL_BACKEND", raising=False)
    monkeypatch.delenv("INDOONE_CHAT_PROVIDER", raising=False)
    monkeypatch.setattr(sarvam_client, "sarvam_available", lambda: True)
    monkeypatch.setattr(sarvam_client, "generate_sarvam_reply", fake_sarvam)
    monkeypatch.setattr(gemini_client, "generate_gemini_reply", fake_gemini)

    monkeypatch.setenv("INDOONE_DEFAULT_MODEL", "sarvam")
    assert provider_policy.chat_gemini_enabled() is False
    assert await service.generate_reply("hello") == "Sarvam answer"

    monkeypatch.setenv("INDOONE_DEFAULT_MODEL", "gemini")
    assert provider_policy.chat_gemini_enabled() is True
    assert await service.generate_reply("hello") == "Gemini answer"
    assert calls == ["sarvam", "gemini"]


@pytest.mark.asyncio
async def test_chat_provider_switch_still_overrides_the_default(monkeypatch) -> None:
    from app.ai.gateway import provider_policy, service

    async def fake_sarvam(*_args, **_kwargs):
        return "Sarvam answer"

    async def fake_gemini(*_args, **_kwargs):
        return "Gemini answer"

    monkeypatch.delenv("INDOONE_MODEL_BACKEND", raising=False)
    monkeypatch.setattr(sarvam_client, "sarvam_available", lambda: True)
    monkeypatch.setattr(sarvam_client, "generate_sarvam_reply", fake_sarvam)
    monkeypatch.setattr(gemini_client, "generate_gemini_reply", fake_gemini)

    monkeypatch.setenv("INDOONE_DEFAULT_MODEL", "gemini")
    monkeypatch.setenv("INDOONE_CHAT_PROVIDER", "sarvam")
    assert provider_policy.chat_gemini_enabled() is False
    assert await service.generate_reply("hello") == "Sarvam answer"

    monkeypatch.setenv("INDOONE_DEFAULT_MODEL", "sarvam")
    monkeypatch.setenv("INDOONE_CHAT_PROVIDER", "gemini")
    assert provider_policy.chat_gemini_enabled() is True
    assert await service.generate_reply("hello") == "Gemini answer"
