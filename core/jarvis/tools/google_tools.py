"""Mail and calendar tools for the brain.

Privacy rules baked in here:
- With mail.summarizer = "local" (the default), mail tools build the digest
  on the laptop, show it to the user as a card, and hand the cloud model only
  counts. Email text never reaches Gemini unless the user opts in.
- No tool can book a meeting. The model can propose and choose; booking
  happens only when the user confirms (see server.Core._local).
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from ..google.auth import NeedsGoogleAuth
from ..mail.digest import build_digest, digest_text, summarise_thread
from . import Tool, ToolResult

if TYPE_CHECKING:
    from ..server import Core


def auth_card(message: str) -> ToolResult:
    return ToolResult(
        content={"error": message, "note": "A 'Connect Google' button is shown to the user."},
        card={"kind": "google_auth", "data": {"message": message}},
    )


def _local_mail(settings: dict[str, Any]) -> bool:
    return settings.get("mail", {}).get("summarizer", "local") != "gemini"


async def run_digest(core: "Core", hours: int | None = None) -> tuple[str, dict[str, Any]]:
    """Shared by the tool and the local 'summarise my email' intent."""
    settings = core.settings.get()
    hours = int(hours or settings.get("mail", {}).get("hours", 24))
    since = datetime.now().astimezone() - timedelta(hours=hours)
    messages = await core.google.unread_since(since)
    digest = await build_digest(messages, {**settings, "mail": {**settings.get("mail", {}), "hours": hours}})
    counts = {k: len(v) for k, v in digest["groups"].items()}
    core.store.log_task("email digest", {"unread": digest["total"], **counts})
    # Counts only: no sender, subject or text ever goes in a push.
    reply = counts.get("needs_reply", 0)
    await core.notifier.push("digest", f"Mail digest ready: {digest['total']} unread, {reply} need{'s' if reply == 1 else ''} a reply")
    # The card holds the full digest; the reply is the short spoken-style summary.
    return digest_text(digest, vocal=True), {"kind": "digest", "data": digest}


async def run_read_from(core: "Core", person: str) -> tuple[str, dict[str, Any] | None]:
    settings = core.settings.get()
    meta = await core.google.latest_from(person)
    if meta is None:
        return f"I couldn't find an email from {person}.", None
    vocal = settings["voice"].get("mode") == "vocal"
    summary = await summarise_thread(meta, settings, vocal)
    core.store.log_task("email summarised", {"from": meta["from_name"]})
    card = {"kind": "email", "data": {"from": meta["from_name"], "email": meta["from_email"],
                                      "subject": meta["subject"], "date": meta["date"], "summary": summary}}
    return summary, card


def google_tools(core: "Core") -> list[Tool]:
    async def upcoming_events(days: int = 2) -> ToolResult:
        settings = core.settings.get()
        tzname = settings["location"].get("timezone", "Asia/Kolkata")
        tz = ZoneInfo(tzname)
        now = datetime.now(tz)
        end = datetime.combine(now.date() + timedelta(days=max(1, min(int(days), 14))), time.min, tz)
        try:
            events = await core.google.events(now, end, tzname)
        except NeedsGoogleAuth as exc:
            return auth_card(str(exc))
        return ToolResult(
            content={"now": now.isoformat(timespec="minutes"), "events": events},
            card={"kind": "meetings", "data": {"events": events[:8]}},
        )

    async def find_meeting_slots(person: str, duration_minutes: int = 30, when: str = "this_week", title: str = "") -> ToolResult:
        try:
            return await core.scheduler.propose(person, duration_minutes, when, title)
        except NeedsGoogleAuth as exc:
            return auth_card(str(exc))

    async def choose_meeting_slot(option: int, proposal_id: str = "") -> ToolResult:
        return core.scheduler.choose(int(option) - 1, proposal_id or None)

    async def email_digest(hours: int = 24) -> ToolResult:
        try:
            text, card = await run_digest(core, hours)
        except NeedsGoogleAuth as exc:
            return auth_card(str(exc))
        if _local_mail(core.settings.get()):
            counts = {k: len(v) for k, v in card["data"]["groups"].items()}
            return ToolResult(
                content={"shown_to_user": True, "unread": card["data"]["total"], "counts": counts,
                         "note": "The digest was made on the laptop and is on screen. Email text stays private: give a one-line pointer to it, don't invent details."},
                card=card,
            )
        return ToolResult(content={"digest": text}, card=card)

    async def read_email_from(person: str) -> ToolResult:
        try:
            text, card = await run_read_from(core, person)
        except NeedsGoogleAuth as exc:
            return auth_card(str(exc))
        if card and _local_mail(core.settings.get()):
            return ToolResult(content={"shown_to_user": True, "from": card["data"]["from"],
                                       "note": "Summary made on the laptop and shown on screen; the text stays private."},
                              card=card)
        return ToolResult(content={"summary": text}, card=card)

    return [
        Tool("upcoming_events", "List the user's calendar events from now through the next `days` days (default 2: today and tomorrow), with times and join links.",
             {"type": "object", "properties": {"days": {"type": "integer"}}}, upcoming_events),
        Tool("find_meeting_slots",
             "Find the first 3 free slots shared with a person (looked up in contacts) inside working hours. Does NOT book. "
             "`when`: today, tomorrow, this_week, next_week, or YYYY-MM-DD.",
             {"type": "object", "properties": {
                 "person": {"type": "string", "description": "Name or email"},
                 "duration_minutes": {"type": "integer"},
                 "when": {"type": "string"},
                 "title": {"type": "string", "description": "Optional meeting title"},
             }, "required": ["person"]}, find_meeting_slots),
        Tool("choose_meeting_slot",
             "Select option 1-3 from the latest proposal and show the invite card. Does NOT book: the user must then say or click confirm.",
             {"type": "object", "properties": {"option": {"type": "integer"}, "proposal_id": {"type": "string"}},
              "required": ["option"]}, choose_meeting_slot),
        Tool("email_digest", "Summarise unread email from the last `hours` hours (default 24), grouped into needs reply / FYI / promotions.",
             {"type": "object", "properties": {"hours": {"type": "integer"}}}, email_digest),
        Tool("read_email_from", "Find the latest email from a person and summarise the thread.",
             {"type": "object", "properties": {"person": {"type": "string"}}, "required": ["person"]}, read_email_from),
    ]
