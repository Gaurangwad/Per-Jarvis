"""The morning brief: weather, chance of rain, the first 3 meetings, unread mail count.

Pushed to the phone (Telegram, else ntfy) and spoken if the laptop is awake.
Mail appears only as a count: no senders, subjects or text.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from ..google.auth import NeedsGoogleAuth
from ..tools.weather import fetch_weather
from .location import current_place

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)


@dataclass
class Brief:
    spoken: str
    push: str
    card: dict[str, Any]
    auth_needed: bool = False
    problems: list[str] = field(default_factory=list)


def clock(iso: str) -> str:
    """'2026-12-14T11:00:00+05:30' -> '11:00 am'; a bare date -> 'all day'."""
    if "T" not in iso:
        return "all day"
    t = datetime.fromisoformat(iso)
    return t.strftime("%I:%M %p").lstrip("0").lower()


def greeting(now: datetime) -> str:
    if now.hour < 12:
        return "Good morning"
    if now.hour < 17:
        return "Good afternoon"
    return "Good evening"


def compose(now: datetime, weather: dict[str, Any] | None, events: list[dict[str, Any]] | None,
            unread: int | None, auth_needed: bool, place_label: str) -> tuple[str, str]:
    """(spoken text, push text). Pure, so it's easy to test."""
    said: list[str] = [f"{greeting(now)}."]
    lines: list[str] = [f"Morning brief · {place_label}" if now.hour < 12 else f"Brief · {place_label}"]

    if weather:
        said.append(
            f"It's {weather['temperature']} degrees and {weather['conditions']} in {weather['location']}, "
            f"with a high of {weather['high']} and a low of {weather['low']}."
        )
        lines.append(f"{weather['temperature']}°, {weather['conditions']} (H {weather['high']} / L {weather['low']})")
        if weather.get("rain_chance", 0) >= 30:
            when = f" around {weather['rain_time']}" if weather.get("rain_time") else ""
            tail = ", carry an umbrella" if weather.get("umbrella") else ""
            said.append(f"{weather['rain_chance']}% chance of rain{when}{tail}.")
            lines.append(f"Rain {weather['rain_chance']}%{when}{tail}")
        else:
            said.append("Rain is unlikely.")
            lines.append("Rain unlikely")
    else:
        said.append("I couldn't get the weather just now.")
        lines.append("Weather unavailable")

    if events is not None:
        if not events:
            said.append("No more meetings today.")
            lines.append("No more meetings today")
        else:
            first = events[0]
            n = len(events)
            noun = "meeting" if n == 1 else "meetings"
            said.append(f"You have {n} {noun} left today; the first is {first['title']} at {clock(first['start'])}.")
            shown = ", ".join(f"{clock(e['start'])} {e['title']}" for e in events[:3])
            more = f" (+{n - 3} more)" if n > 3 else ""
            lines.append(f"{n} {noun}: {shown}{more}")
    if unread is not None:
        said.append(f"{unread:,} unread email{'s' if unread != 1 else ''} in your inbox." if unread else "Your inbox has no unread email.")
        lines.append(f"{unread:,} unread email{'s' if unread != 1 else ''}")
    if auth_needed:
        said.append("Google needs you to sign in again, so I've left out calendar and mail.")
        lines.append("Google sign-in expired: open Jarvis to reconnect")
    return " ".join(said), "\n".join(lines)


async def build_brief(core: "Core", now: datetime | None = None) -> Brief:
    settings = core.settings.get()
    tzname = settings["location"].get("timezone", "Asia/Kolkata")
    tz = ZoneInfo(tzname)
    now = now or datetime.now(tz)
    problems: list[str] = []

    end = datetime.combine(now.date() + timedelta(days=1), time.min, tz)

    async def place_and_weather():
        place = await current_place(settings, core.store, today=now.date())
        try:
            return place, await fetch_weather(place.lat, place.lon, tzname, place.label)
        except Exception as exc:
            problems.append(f"weather: {type(exc).__name__}")
            return place, None

    async def calendar_and_mail():
        try:
            evs, count = await asyncio.gather(core.google.events(now, end, tzname), core.google.unread_count())
            return [e for e in evs if not e.get("all_day")], count, False
        except NeedsGoogleAuth:
            return None, None, True
        except Exception as exc:
            problems.append(f"google: {type(exc).__name__}")
            return None, None, False

    # Location + weather and the Google calls don't depend on each other: run them together.
    (place, weather), (events, unread, auth_needed) = await asyncio.gather(place_and_weather(), calendar_and_mail())

    spoken, push = compose(now, weather, events, unread, auth_needed, place.label)
    card = {
        "kind": "brief",
        "data": {
            "date": now.strftime("%a %d %b"),
            "greeting": greeting(now),
            "location": place.label,
            "located": place.source == "windows",
            "weather": weather,
            "events": (events or [])[:3],
            "more": max(0, len(events or []) - 3),
            "unread": unread,
            "auth_needed": auth_needed,
        },
    }
    if problems:
        log.info("brief built with problems: %s", ", ".join(problems))
    return Brief(spoken, push, card, auth_needed, problems)


async def run_brief(core: "Core", *, push: bool) -> Brief:
    """Build the brief, log it and (for the scheduled run) push it to the phone."""
    brief = await build_brief(core)
    sent = "not pushed"
    if push:
        result = await core.notifier.push("brief", brief.push)
        sent = "pushed via " + ", ".join(result.sent) if result.ok else (result.skipped or "push failed")
        if brief.auth_needed:
            today = datetime.now().date().isoformat()
            if core.store.kv_get("push:account") != today:
                core.store.kv_set("push:account", today)
                await core.notifier.push("account", "Google sign-in expired. Open Jarvis and press Connect Google.", "high")
    core.store.log_task("morning brief", sent)
    return brief
