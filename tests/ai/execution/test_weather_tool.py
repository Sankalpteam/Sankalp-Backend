"""weather: current conditions and today's forecast for a city, from Open-Meteo.

The tool needs no API key, so it is a core tool: offered with the plugin switch
off, on every surface, and in voice.
"""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.ai.execution import tool_loop
from app.ai.execution.tool_registry import get_tool_spec
from app.ai.execution.tools import TOOLS
from app.ai.gateway.ai_rules import tool_system_instruction
from app.ai.gateway.provider_policy import CORE_MODEL_TOOL_NAMES
from app.tools import weather as weather_tool


def _off(monkeypatch) -> None:
    monkeypatch.delenv("INDOONE_MODEL_TOOLS_ENABLED", raising=False)


def _fake_open_meteo(monkeypatch) -> list[tuple[str, dict[str, object]]]:
    calls: list[tuple[str, dict[str, object]]] = []

    async def fake_get_json(url: str, params: dict[str, object]) -> dict[str, object]:
        calls.append((url, dict(params)))
        if "geocoding-api.open-meteo.com" in url:
            return {
                "results": [
                    {
                        "name": "Bengaluru",
                        "admin1": "Karnataka",
                        "country": "India",
                        "latitude": 12.97,
                        "longitude": 77.59,
                        "timezone": "Asia/Kolkata",
                    }
                ]
            }
        return {
            "timezone": "Asia/Kolkata",
            "current": {
                "time": "2027-01-02T11:30",
                "temperature_2m": 27.5,
                "apparent_temperature": 28.1,
                "relative_humidity_2m": 54,
                "weather_code": 2,
                "wind_speed_10m": 9.4,
            },
            "daily": {
                "time": ["2027-01-02"],
                "weather_code": [61],
                "temperature_2m_max": [29.0],
                "temperature_2m_min": [18.2],
                "precipitation_probability_max": [40],
            },
        }

    monkeypatch.setattr(weather_tool, "_get_json", fake_get_json)
    return calls


def test_weather_is_core_and_registered() -> None:
    assert "weather" in CORE_MODEL_TOOL_NAMES
    spec = get_tool_spec("weather")
    assert spec is not None and spec.name == "weather"
    assert "weather" in TOOLS


def test_weather_is_a_core_declaration_when_plugin_tools_are_off(monkeypatch) -> None:
    _off(monkeypatch)

    declarations = tool_loop.model_tool_declarations("u1", full=True)
    assert [item["name"] for item in declarations] == [
        "calculator",
        "festival_lookup",
        "current_time",
        "unit_convert",
        "date_calc",
        "finance_calc",
        "weather",
        "search_web",
        "web_fetch_page",
    ]
    weather = next(item for item in declarations if item["name"] == "weather")
    assert "city" in weather["parameters"]["properties"]
    assert weather["parameters"]["required"] == ["city"]


def test_core_prompt_names_weather_and_excludes_plugins(monkeypatch) -> None:
    _off(monkeypatch)

    prompt = tool_system_instruction()
    assert "weather" in prompt
    for word in ("github", "gmail", "zoho", "instagram", "email", "repository", "branch"):
        assert word not in prompt.lower()


def test_weather_returns_current_conditions_and_today_forecast(monkeypatch) -> None:
    calls = _fake_open_meteo(monkeypatch)

    result = json.loads(asyncio.run(weather_tool.weather("Bengaluru")))

    assert result["city"] == "Bengaluru"
    assert result["region"] == "Karnataka"
    assert result["country"] == "India"
    assert result["timezone"] == "Asia/Kolkata"
    assert result["source"] == "Open-Meteo"
    assert result["current"]["temperature_c"] == 27.5
    assert result["current"]["feels_like_c"] == 28.1
    assert result["current"]["humidity_percent"] == 54
    assert result["current"]["wind_kph"] == 9.4
    assert result["current"]["condition"] == "Partly cloudy"
    assert result["today"]["date"] == "2027-01-02"
    assert result["today"]["condition"] == "Slight rain"
    assert result["today"]["min_c"] == 18.2
    assert result["today"]["max_c"] == 29.0
    assert result["today"]["rain_chance_percent"] == 40

    assert len(calls) == 2
    assert calls[0][1]["name"] == "Bengaluru"
    assert calls[1][1]["latitude"] == 12.97
    assert calls[1][1]["longitude"] == 77.59
    assert calls[1][1]["forecast_days"] == 1


def test_weather_asks_for_a_city() -> None:
    with pytest.raises(ValueError, match="Which city"):
        asyncio.run(weather_tool.weather("   "))


def test_weather_refuses_a_city_it_cannot_find(monkeypatch) -> None:
    async def fake_get_json(url: str, params: dict[str, object]) -> dict[str, object]:
        return {"results": []}

    monkeypatch.setattr(weather_tool, "_get_json", fake_get_json)

    with pytest.raises(ValueError, match="No city found"):
        asyncio.run(weather_tool.weather("Atlantis"))


def test_weather_says_when_the_service_cannot_be_reached(monkeypatch) -> None:
    class FailingClient:
        def __init__(self, **kwargs) -> None:
            pass

        async def __aenter__(self) -> "FailingClient":
            return self

        async def __aexit__(self, *exc: object) -> bool:
            return False

        async def get(self, url: str, params: dict[str, object] | None = None):
            raise httpx.ConnectError("service down")

    monkeypatch.setattr(weather_tool.httpx, "AsyncClient", FailingClient)

    with pytest.raises(ValueError, match="could not be reached"):
        asyncio.run(weather_tool.weather("Bengaluru"))


def test_dispatch_runs_weather_for_a_city(monkeypatch) -> None:
    _off(monkeypatch)
    _fake_open_meteo(monkeypatch)

    result = asyncio.run(
        tool_loop.dispatch_tool("u1", "c1", "weather", {"city": "Bengaluru"})
    )

    assert result["ok"] is True
    assert result["result"]["current"]["condition"] == "Partly cloudy"
    assert result["result"]["today"]["max_c"] == 29.0


def test_voice_offers_weather_when_plugins_are_off(monkeypatch) -> None:
    _off(monkeypatch)
    from app.user.vibe import vibe as vibe_api

    names = [item["name"] for item in vibe_api._voice_tool_declarations("u1")]
    assert "weather" in names
