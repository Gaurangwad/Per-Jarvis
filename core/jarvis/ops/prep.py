"""Meeting prep: ten minutes before a meeting, a card with who's coming and your
last email with each of them.

Read-only and local: calendar events and Gmail headers + snippets, shown on the
HUD only. Nothing goes to the cloud model, and a phone push (off by default)
carries only the meeting title, never email text.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from ..google.auth import GoogleAuth, NeedsGoogleAuth

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

LEAD = timedelta(minutes=10)
FETCH_EVERY = timedelta(minutes=2)
MAX_PEOPLE = 4


def _start(e: dict[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(e["start"])
    except (KeyError, TypeError, ValueError):
        return None


def due(events: list[dict[str, Any]], now: datetime, done: set[str]) -> list[dict[str, Any]]:
    """Timed meetings starting within the next ten minutes that haven't been prepped."""
    out = []
    for e in events:
        s = _start(e)
        if e.get("all_day") or s is None:
            continue
        if not [a for a in e.get("attendees", []) if not a.get("self")]:
            continue  # a block on your own calendar needs no prep
        key = f"{e.get('id')}@{e['start']}"
        if key not in done and now < s <= now + LEAD:
            out.append(e)
    return out


async def build_card(core: "Core", event: dict[str, Any]) -> dict[str, Any]:
    people = [a for a in event.get("attendees", []) if not a.get("self")][:MAX_PEOPLE]

    async def last(person: dict[str, Any]) -> dict[str, Any]:
        try:
            m = await core.google.last_with(person["email"])
        except Exception:
            log.exception("prep: mail lookup failed for one attendee")
            m = None
        return {
            **person,
            "last": None if not m else {
                "subject": m["subject"], "date": m["date"], "snippet": m["snippet"][:220],
                "from_me": m["from_email"] != person["email"],
            },
        }

    return {
        "kind": "prep",
        "data": {
            "title": event["title"], "start": event["start"], "link": event.get("link"),
            "location": event.get("location"),
            "people": list(await asyncio.gather(*(last(p) for p in people))),
            "more": max(0, len([a for a in event.get("attendees", []) if not a.get("self")]) - MAX_PEOPLE),
        },
    }


class MeetingPrep:
    def __init__(self, core: "Core") -> None:
        self.core = core
        self._events: list[dict[str, Any]] = []
        self._fetched: datetime | None = None

    async def tick(self, now: datetime) -> list[str]:
        core = self.core
        behaviour = core.settings.get()["behaviour"]
        if not behaviour.get("meeting_prep", True) or not GoogleAuth.signed_in():
            return []
        if self._fetched is None or now - self._fetched >= FETCH_EVERY:
            tz = core.settings.get()["location"].get("timezone", "Asia/Kolkata")
            try:
                self._events = await core.google.events(now, now + LEAD + FETCH_EVERY, tz)
            except NeedsGoogleAuth:
                return []
            self._fetched = now
        if core.focus.active() and not behaviour.get("focus_allow_prep", True):
            return []  # held back; the meeting still shows in the calendar card
        done = set(core.store.kv_get("prep:done", []))
        prepped = []
        for e in due(self._events, now, done):
            key = f"{e.get('id')}@{e['start']}"
            done.add(key)
            core.store.kv_set("prep:done", sorted(done)[-50:])  # mark first: never repeat on a crash
            card = await build_card(core, e)
            mins = max(1, round((_start(e) - now).total_seconds() / 60))
            line = f"{e['title']} starts in {mins} minutes."
            await core.announce("Meeting prep", line, card)
            core.store.log_task("meeting_prep", {"title": e["title"], "start": e["start"]})
            if core.may_speak("prep") and behaviour.get("meeting_prep_spoken", True) \
                    and core.settings.get()["voice"].get("mode") != "vocal":
                core.voice.say_now(f"Heads up: {line} Your prep is on screen.")
            await core.notifier.push("prep", f"Meeting in {mins} min: {e['title']}")
            prepped.append(e["title"])
        return prepped
