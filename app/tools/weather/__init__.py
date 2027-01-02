"""Current weather and today's forecast for a city, from Open-Meteo.

Open-Meteo needs no API key and no account. A city name is turned into
coordinates by the geocoding endpoint, then the forecast endpoint gives the
current conditions and today's high, low and rain chance.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

_GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_TIMEOUT_SECONDS = 10.0

# WMO weather interpretation codes, the condition codes Open-Meteo returns.
_WMO_CONDITIONS: dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    56: "Light freezing drizzle",
    57: "Dense freezing drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    66: "Light freezing rain",
    67: "Heavy freezing rain",
    71: "Slight snow",
    73: "Moderate snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Slight rain showers",
    81: "Moderate rain showers",
    82: "Violent rain showers",
    85: "Slight snow showers",
    86: "Heavy snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm with slight hail",
    99: "Thunderstorm with heavy hail",
}


def _describe(code: Any) -> str:
    """Turn a WMO weather code into words a person can read."""
    try:
        number = int(code)
    except (TypeError, ValueError):
        return "Unknown"
    return _WMO_CONDITIONS.get(number, "Unknown")


def _first(values: Any) -> Any:
    """The first item of a daily list, or None when Open-Meteo left it empty."""
    if isinstance(values, list) and values:
        return values[0]
    return None


async def _get_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    """Fetch one JSON object, and say plainly when the weather service fails."""
    try:
        async with httpx.AsyncClient(
            timeout=_TIMEOUT_SECONDS, follow_redirects=True
        ) as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()
    except httpx.TimeoutException as exc:
        raise ValueError(
            "The weather service took too long to answer. Try again in a moment."
        ) from exc
    except httpx.HTTPError as exc:
        raise ValueError(
            "The weather service could not be reached. Try again in a moment."
        ) from exc
    except ValueError as exc:
        raise ValueError(
            "The weather service sent an answer I could not read."
        ) from exc
    if not isinstance(data, dict):
        raise ValueError("The weather service sent an answer I could not read.")
    return data


async def weather(city: str = "") -> str:
    """Current weather and today's forecast for `city`, as JSON text."""
    place = " ".join(str(city or "").split())
    if not place:
        raise ValueError("Which city? Give a city name, for example Bengaluru.")

    geocoding = await _get_json(
        _GEOCODING_URL,
        {"name": place, "count": 1, "language": "en", "format": "json"},
    )
    results = geocoding.get("results")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        raise ValueError(
            f"No city found for {place!r}. Check the spelling, or give a nearby larger city."
        )

    location = results[0]
    try:
        latitude = float(location["latitude"])
        longitude = float(location["longitude"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(
            "The weather service sent an answer I could not read."
        ) from exc

    name = str(location.get("name") or place).strip()
    region = str(location.get("admin1") or "").strip()
    country = str(location.get("country") or "").strip()

    forecast = await _get_json(
        _FORECAST_URL,
        {
            "latitude": latitude,
            "longitude": longitude,
            "current": (
                "temperature_2m,relative_humidity_2m,apparent_temperature,"
                "weather_code,wind_speed_10m"
            ),
            "daily": (
                "weather_code,temperature_2m_max,temperature_2m_min,"
                "precipitation_probability_max"
            ),
            "timezone": "auto",
            "forecast_days": 1,
        },
    )

    current = forecast.get("current")
    if not isinstance(current, dict):
        current = {}
    daily = forecast.get("daily")
    if not isinstance(daily, dict):
        daily = {}

    return json.dumps(
        {
            "city": name,
            "region": region,
            "country": country,
            "timezone": str(forecast.get("timezone") or location.get("timezone") or ""),
            "current": {
                "observed_at": current.get("time"),
                "temperature_c": current.get("temperature_2m"),
                "feels_like_c": current.get("apparent_temperature"),
                "humidity_percent": current.get("relative_humidity_2m"),
                "wind_kph": current.get("wind_speed_10m"),
                "condition": _describe(current.get("weather_code")),
            },
            "today": {
                "date": _first(daily.get("time")),
                "condition": _describe(_first(daily.get("weather_code"))),
                "min_c": _first(daily.get("temperature_2m_min")),
                "max_c": _first(daily.get("temperature_2m_max")),
                "rain_chance_percent": _first(
                    daily.get("precipitation_probability_max")
                ),
            },
            "source": "Open-Meteo",
        },
        ensure_ascii=False,
        sort_keys=True,
    )
