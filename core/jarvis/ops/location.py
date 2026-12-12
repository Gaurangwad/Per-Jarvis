"""Where am I? Windows location -> one OpenStreetMap (Nominatim) lookup a day.

- Coordinates come from the Windows location service (Wi-Fi based) through
  PowerShell's GeoCoordinateWatcher: no extra packages, no admin rights.
  Turn it on in Settings > Privacy & security > Location ("Let desktop apps
  access your location").
- Nominatim usage policy: a custom User-Agent, at most 1 request a second,
  and cache results. Jarvis makes at most one lookup per day per ~1 km area
  and sends coordinates rounded to 2 decimals (about 1 km).
- Any failure falls back to the fixed point in settings (central Bengaluru).
"""

from __future__ import annotations

import asyncio
import logging
import re
import subprocess
from dataclasses import dataclass
from datetime import date
from typing import Any

import httpx

from .. import __version__

log = logging.getLogger(__name__)

NOMINATIM = "https://nominatim.openstreetmap.org/reverse"
USER_AGENT = f"JarvisJrProMax/{__version__} (personal desktop assistant; one lookup a day)"

PS_SCRIPT = r"""
Add-Type -AssemblyName System.Device
$w = New-Object System.Device.Location.GeoCoordinateWatcher
$null = $w.TryStart($false, [TimeSpan]::FromSeconds(8))
$deadline = (Get-Date).AddSeconds(8)
while (($w.Status -ne 'Ready' -or $w.Position.Location.IsUnknown) -and (Get-Date) -lt $deadline) { Start-Sleep -Milliseconds 200 }
$l = $w.Position.Location
$inv = [Globalization.CultureInfo]::InvariantCulture
if ($l.IsUnknown) { "none|$($w.Permission)|$($w.Status)" } else { "ok|{0}|{1}|{2}" -f $l.Latitude.ToString($inv), $l.Longitude.ToString($inv), $l.HorizontalAccuracy.ToString($inv) }
$w.Stop()
"""


@dataclass
class Place:
    label: str
    lat: float
    lon: float
    source: str  # windows | settings


def windows_location(timeout: float = 15.0) -> tuple[float, float] | None:
    """(lat, lon) from the Windows location service, or None if it's off or unknown."""
    try:
        out = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", PS_SCRIPT],
            capture_output=True, text=True, timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout.strip().splitlines()
    except (OSError, subprocess.TimeoutExpired) as exc:
        log.info("windows location unavailable: %s", type(exc).__name__)
        return None
    line = out[-1] if out else ""
    parts = line.split("|")
    if parts[0] != "ok" or len(parts) < 3:
        log.info("windows location unavailable: %s", line or "no output")
        return None
    try:
        return float(parts[1]), float(parts[2])
    except ValueError:
        return None


def _similar(a: str, b: str) -> bool:
    a, b = a.lower(), b.lower()
    return a in b or b in a or a.split()[0][:6] == b.split()[0][:6]


def locality_from(address: dict[str, Any]) -> str | None:
    """'HSR Layout, Bengaluru' from a Nominatim address block.

    Skips a town that just repeats the locality ('Electronics City Phase 1, Electronic City')
    in favour of the district ('Bengaluru Urban' -> 'Bengaluru').
    """
    near = next((address[k] for k in ("suburb", "neighbourhood", "quarter", "city_district", "village")
                 if address.get(k)), None)
    cities = [re.sub(r"\s+(Urban|Rural|District)$", "", address[k])
              for k in ("city", "town", "state_district", "county") if address.get(k)]
    city = next((c for c in cities if not near or not _similar(near, c)), None)
    if near and city:
        return f"{near}, {city}"
    return near or (cities[0] if cities else None)


async def reverse_lookup(lat: float, lon: float, transport: httpx.AsyncBaseTransport | None = None) -> str | None:
    params = {"format": "jsonv2", "lat": f"{lat:.2f}", "lon": f"{lon:.2f}", "zoom": 14, "addressdetails": 1}
    async with httpx.AsyncClient(timeout=10, transport=transport, headers={"User-Agent": USER_AGENT}) as client:
        r = await client.get(NOMINATIM, params=params)
        r.raise_for_status()
        return locality_from(r.json().get("address", {}))


async def current_place(settings: dict[str, Any], store: Any, *, today: date | None = None,
                        locate=windows_location, transport: httpx.AsyncBaseTransport | None = None) -> Place:
    loc = settings["location"]
    fallback = Place(loc.get("label", "Bengaluru"), float(loc["lat"]), float(loc["lon"]), "settings")
    if not loc.get("auto", True):
        return fallback
    day = (today or date.today()).isoformat()
    cached = store.kv_get("location:today")
    if cached and cached.get("day") == day:
        return Place(cached["label"], cached["lat"], cached["lon"], "windows")
    coords = await asyncio.to_thread(locate)
    if not coords:
        return fallback
    lat, lon = coords
    label = None
    try:
        label = await reverse_lookup(lat, lon, transport)
    except Exception as exc:
        log.info("nominatim lookup failed: %s", type(exc).__name__)
    place = Place(label or fallback.label, lat, lon, "windows")
    store.kv_set("location:today", {"day": day, "label": place.label, "lat": lat, "lon": lon})
    return place
