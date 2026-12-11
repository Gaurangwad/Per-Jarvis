"""Meeting proposals. The model may *propose* and *choose* a slot; only an explicit
user "confirm" (typed, spoken or clicked, matched locally, never by the model)
books it.

If the invitee's free/busy is hidden (outside your organisation), Jarvis offers
your own free slots as a draft message you send yourself. Jarvis never sends email.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable
from zoneinfo import ZoneInfo

from ..google.api import GoogleAPI
from ..tools import ToolResult
from .slots import free_slots, parse_busy, search_window


def _clock(t: datetime, ampm: bool = True) -> str:
    text = f"{t.hour % 12 or 12}:{t.minute:02d}"
    return f"{text} {'am' if t.hour < 12 else 'pm'}" if ampm else text


def fmt_slot(s: datetime, e: datetime) -> str:
    """'Fri 12 Dec, 3:30–4:00 pm' (start keeps am/pm only when it differs from the end)."""
    same = (s.hour < 12) == (e.hour < 12)
    return f"{s:%a} {s.day} {s:%b}, {_clock(s, ampm=not same)}–{_clock(e)}"


@dataclass
class Proposal:
    id: str
    person: str
    email: str | None
    minutes: int
    title: str
    options: list[tuple[datetime, datetime]]
    shared: bool  # False = invitee's calendar was hidden, options are only my free time
    chosen: int | None = None
    booked: bool = False
    created: datetime = field(default_factory=datetime.now)

    def option_dicts(self) -> list[dict[str, str]]:
        return [{"start": s.isoformat(), "end": e.isoformat(), "label": fmt_slot(s, e)} for s, e in self.options]


class Scheduler:
    def __init__(self, api: GoogleAPI, settings_getter: Callable[[], dict[str, Any]], store: Any):
        self.api = api
        self.settings_getter = settings_getter
        self.store = store
        self.proposals: dict[str, Proposal] = {}
        self.latest: str | None = None

    def _tz(self) -> tuple[ZoneInfo, str]:
        name = self.settings_getter()["location"].get("timezone", "Asia/Kolkata")
        return ZoneInfo(name), name

    def pending(self) -> Proposal | None:
        p = self.proposals.get(self.latest or "")
        if p and not p.booked and datetime.now() - p.created < timedelta(hours=2):
            return p
        return None

    async def propose(self, person: str, minutes: int = 30, when: str = "this_week", title: str = "") -> ToolResult:
        tz, tzname = self._tz()
        cal = self.settings_getter().get("calendar", {})
        minutes = max(10, min(int(minutes or cal.get("default_minutes", 30)), 240))
        now = datetime.now(tz)

        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", person.strip()):
            matches = [{"name": person.split("@")[0].title(), "email": person.strip().lower()}]
        else:
            matches = await self.api.find_email(person)
        if not matches:
            return ToolResult(content={"error": f"I couldn't find {person} in your contacts or mail."})
        first = next((m for m in matches if m["email"] == person.lower()), matches[0])
        email = first["email"]

        window = search_window(when, now)
        cals = await self.api.freebusy([email], window[0], window[1], tzname)
        mine = parse_busy(cals.get("primary", {}).get("busy", []))
        theirs_info = cals.get(email, {})
        shared = not theirs_info.get("errors")
        busy = mine + (parse_busy(theirs_info.get("busy", [])) if shared else [])
        options = free_slots(busy, window, minutes, cal)
        if not options:
            return ToolResult(content={"error": f"No {minutes}-minute gap in working hours for {when.replace('_', ' ')}."})

        p = Proposal(
            id=uuid.uuid4().hex[:8], person=first["name"], email=email, minutes=minutes,
            title=title or f"{first['name'].split()[0]} / me", options=options, shared=shared,
        )
        self.proposals[p.id] = p
        self.latest = p.id

        if not shared:
            draft = (f"Hi {first['name'].split()[0]}, could we find {minutes} minutes? I'm free "
                     + "; ".join(fmt_slot(s, e) for s, e in options) + f" ({tzname}). Does one of those work?")
            return ToolResult(
                content={"calendar_hidden": True, "person": p.person, "my_free_slots": [fmt_slot(s, e) for s, e in options],
                         "note": "Their calendar is private. A draft message with my free slots is shown for the user to send themselves. Jarvis does not send email."},
                card={"kind": "draft", "data": {"proposal": p.id, "person": p.person, "email": email, "text": draft,
                                                "options": p.option_dicts()}},
            )
        return ToolResult(
            content={"proposal_id": p.id, "person": p.person, "email": email, "minutes": minutes,
                     "options": [f"{i + 1}. {fmt_slot(s, e)}" for i, (s, e) in enumerate(options)],
                     "next": "Read the options; the user picks one (choose_meeting_slot). Booking needs the user to say or click confirm."},
            card={"kind": "slots", "data": {"proposal": p.id, "person": p.person, "email": email,
                                            "minutes": minutes, "options": p.option_dicts()}},
        )

    def choose(self, index: int, proposal_id: str | None = None) -> ToolResult:
        p = self.proposals.get(proposal_id or self.latest or "")
        if p is None or p.booked:
            return ToolResult(content={"error": "There's no meeting proposal to choose from."})
        if not 0 <= index < len(p.options):
            return ToolResult(content={"error": f"Pick an option between 1 and {len(p.options)}."})
        p.chosen = index
        s, e = p.options[index]
        return ToolResult(
            content={"invite_ready": True, "slot": fmt_slot(s, e), "with": p.person,
                     "note": "Shown as an invite card. Ask the user to confirm; nothing is booked until they do."},
            card={"kind": "invite", "data": self._invite(p)},
        )

    def _invite(self, p: Proposal) -> dict[str, Any]:
        s, e = p.options[p.chosen or 0]
        return {"proposal": p.id, "title": p.title, "person": p.person, "email": p.email,
                "start": s.isoformat(), "end": e.isoformat(), "label": fmt_slot(s, e), "minutes": p.minutes}

    async def confirm(self, proposal_id: str | None = None) -> tuple[str, dict[str, Any] | None]:
        """Books the chosen slot. Only ever called from user input (HUD click or a local 'confirm')."""
        p = self.proposals.get(proposal_id or self.latest or "")
        if p is None or p.booked:
            return "There's nothing waiting to be booked.", None
        if p.chosen is None:
            return f"Pick a time first: {', '.join(f'{i + 1}) {fmt_slot(s, e)}' for i, (s, e) in enumerate(p.options))}.", None
        if not p.shared:
            return "Their calendar is private, so send them the draft and book once they reply.", None
        _, tzname = self._tz()
        s, e = p.options[p.chosen]
        event = await self.api.create_event(p.title, s, e, tzname, [p.email] if p.email else [],
                                            description="Booked by Jarvis after you confirmed.")
        p.booked = True
        self.store.log_task("meeting booked", {"with": p.person, "start": s.isoformat(), "minutes": p.minutes})
        data = {**self._invite(p), "link": event.get("hangoutLink"), "html_link": event.get("htmlLink")}
        return f"Booked: {p.title}, {fmt_slot(s, e)}. {p.person.split()[0]} will get a calendar invite.", data

    def cancel(self, proposal_id: str | None = None) -> str:
        p = self.proposals.pop(proposal_id or self.latest or "", None)
        if self.latest == (p.id if p else None):
            self.latest = None
        return "Cancelled; nothing was booked." if p else "Nothing to cancel."
