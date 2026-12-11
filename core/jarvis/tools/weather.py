"""Weather via Open-Meteo (no key). wttr.in is the fallback.

Location comes from settings for now (default central Bengaluru). Phase 5
adds Windows location + one Nominatim reverse lookup per day.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

import httpx

from . import Tool, ToolResult

WMO = {
    0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast",
    45: "fog", 48: "rime fog", 51: "light drizzle", 53: "drizzle", 55: "heavy drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains",
    80: "light showers", 81: "showers", 82: "violent showers",
    95: "thunderstorm", 96: "thunderstorm with hail", 99: "thunderstorm with hail",
}


def summarise_forecast(data: dict[str, Any], label: str) -> dict[str, Any]:
    """Turn an Open-Meteo response into the weather card payload."""
    cur = data["current"]
    daily = data["daily"]
    hourly = data["hourly"]
    today = daily["time"][0]
    now_hour = cur["time"][:13]

    # Peak chance of rain for the rest of today.
    peak_pct, peak_time = 0, None
    for t, p in zip(hourly["time"], hourly["precipitation_probability"]):
        if t.startswith(today) and t[:13] >= now_hour and p is not None and p > peak_pct:
            peak_pct, peak_time = p, t
    peak_label = None
    if peak_time:
        peak_label = datetime.fromisoformat(peak_time).strftime("%I %p").lstrip("0").lower()

    return {
        "location": label,
        "temperature": round(cur["temperature_2m"]),
        "feels_like": round(cur["apparent_temperature"]),
        "conditions": WMO.get(cur["weather_code"], "unknown"),
        "high": round(daily["temperature_2m_max"][0]),
        "low": round(daily["temperature_2m_min"][0]),
        "rain_chance": peak_pct,
        "rain_time": peak_label,
        "umbrella": peak_pct >= 50,
    }


async def fetch_weather(lat: float, lon: float, timezone: str, label: str) -> dict[str, Any]:
    params = {
        "latitude": lat,
        "longitude": lon,
        "timezone": timezone,
        "current": "temperature_2m,apparent_temperature,weather_code",
        "hourly": "precipitation_probability",
        "daily": "temperature_2m_max,temperature_2m_min",
        "forecast_days": 1,
    }
    async with httpx.AsyncClient(timeout=10) as client:
        try:
            r = await client.get("https://api.open-meteo.com/v1/forecast", params=params)
            r.raise_for_status()
            return summarise_forecast(r.json(), label)
        except Exception:
            # Fallback: wttr.in
            r = await client.get(f"https://wttr.in/{lat},{lon}", params={"format": "j1"})
            r.raise_for_status()
            j = r.json()
            cur = j["current_condition"][0]
            day = j["weather"][0]
            rain = max(int(h.get("chanceofrain", 0)) for h in day["hourly"])
            return {
                "location": label,
                "temperature": int(cur["temp_C"]),
                "feels_like": int(cur["FeelsLikeC"]),
                "conditions": cur["weatherDesc"][0]["value"].lower(),
                "high": int(day["maxtempC"]),
                "low": int(day["mintempC"]),
                "rain_chance": rain,
                "rain_time": None,
                "umbrella": rain >= 50,
            }


def make_weather_tool(settings_getter: Callable[[], dict[str, Any]]) -> Tool:
    async def get_weather() -> ToolResult:
        loc = settings_getter()["location"]
        try:
            card = await fetch_weather(loc["lat"], loc["lon"], loc["timezone"], loc["label"])
        except Exception as exc:
            return ToolResult(content={"error": f"weather unavailable: {exc}"})
        return ToolResult(content=card, card={"kind": "weather", "data": card})

    return Tool(
        name="get_weather",
        description="Current weather and today's forecast (temperature, high/low, conditions, peak chance of rain) for the user's location.",
        parameters={"type": "object", "properties": {}},
        fn=get_weather,
    )
