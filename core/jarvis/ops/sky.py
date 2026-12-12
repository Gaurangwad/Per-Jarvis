"""The real sky for the HUD's scene: sunrise, sunset and the weather right now.

One Open-Meteo call (no key) every 15 minutes, broadcast as a `sky` event. The
HUD works out the sun's position itself, so the scene still moves from dawn to
night when the laptop is offline; this only adds rain, cloud, fog and storms.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

EVERY_SECONDS = 15 * 60


def conditions(code: int | None) -> str:
    """WMO weather code -> what the scene draws."""
    if code is None:
        return "clear"
    if code in (95, 96, 99):
        return "storm"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return "rain"
    if code in (45, 48):
        return "fog"
    if code == 3:
        return "overcast"
    if code == 2:
        return "cloudy"
    return "clear"


async def fetch_sky(lat: float, lon: float, tz: str) -> dict[str, Any]:
    params = {
        "latitude": lat, "longitude": lon, "timezone": tz,
        "current": "weather_code,cloud_cover,is_day",
        "daily": "sunrise,sunset", "forecast_days": 1,
    }
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get("https://api.open-meteo.com/v1/forecast", params=params)
        r.raise_for_status()
        j = r.json()
    cur, daily = j["current"], j["daily"]
    return {
        "conditions": conditions(cur.get("weather_code")),
        "cloud": cur.get("cloud_cover"),
        "sunrise": daily["sunrise"][0],
        "sunset": daily["sunset"][0],
        "utc_offset": j.get("utc_offset_seconds", 0),
    }


class SkyWatcher:
    def __init__(self, core: "Core") -> None:
        self.core = core
        self.latest: dict[str, Any] | None = None
        self._task: asyncio.Task | None = None

    async def refresh(self) -> None:
        loc = self.core.settings.get()["location"]
        try:
            self.latest = await fetch_sky(loc["lat"], loc["lon"], loc.get("timezone", "Asia/Kolkata"))
        except Exception as exc:
            log.info("sky refresh failed: %s", exc)
            return
        await self.core.hub.broadcast({"type": "sky", **self.latest})

    async def run_forever(self) -> None:
        while True:
            await self.refresh()
            await asyncio.sleep(EVERY_SECONDS)

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self.run_forever())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
