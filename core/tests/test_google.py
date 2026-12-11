from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import httpx
import pytest

from conftest import make_provider
from jarvis.cal.slots import free_slots, search_window
from jarvis.google.api import GoogleAPI
from jarvis.mail import digest as digest_mod
from jarvis.mail.digest import build_digest, classify, digest_text
from jarvis.mail.intents import match_booking, match_mail
from jarvis.server import Core

IST = ZoneInfo("Asia/Kolkata")
CAL = {"work_start": "09:30", "work_end": "18:30", "workdays": [0, 1, 2, 3, 4]}


# ---------------------------------------------------------------- free slots
def test_free_slots_avoid_busy_and_spread_across_half_days():
    mon = datetime(2026, 12, 14, 9, 0, tzinfo=IST)  # a Monday
    busy = [(mon.replace(hour=9, minute=30), mon.replace(hour=11)), (mon.replace(hour=14), mon.replace(hour=16))]
    slots = free_slots(busy, (mon, mon + timedelta(days=5)), 30, CAL)
    labels = [(s.strftime("%a %H:%M"), e.strftime("%H:%M")) for s, e in slots]
    assert labels == [("Mon 11:00", "11:30"), ("Mon 13:00", "13:30"), ("Tue 09:30", "10:00")]


def test_free_slots_skip_weekends_and_respect_window_start():
    sat = datetime(2026, 12, 12, 15, 7, tzinfo=IST)
    s, _ = free_slots([], search_window("this_week", sat), 30, CAL)[0] if free_slots([], search_window("this_week", sat), 30, CAL) else (None, None)
    assert s is None  # rest of this week is the weekend
    nxt = free_slots([], search_window("next_week", sat), 45, CAL)
    assert nxt[0][0] == datetime(2026, 12, 14, 9, 30, tzinfo=IST)


def test_search_window_today_starts_now():
    now = datetime(2026, 12, 15, 13, 10, tzinfo=IST)
    start, end = search_window("today", now)
    assert start == now and end == datetime(2026, 12, 16, tzinfo=IST)
    slot = free_slots([], (start, end), 30, CAL)[0]
    assert slot[0] == datetime(2026, 12, 15, 13, 30, tzinfo=IST)  # aligned to the half hour


# ---------------------------------------------------------------- digest
def msg(i, name, email, subject, snippet="", labels=(), unsub=False):
    return {"id": str(i), "from_name": name, "from_email": email, "subject": subject,
            "snippet": snippet, "labels": list(labels), "unsubscribe": unsub}


MAILS = [
    msg(1, "Priya", "priya@corp.in", "Q3 budget", "Can you send the numbers by Friday?", ["IMPORTANT"]),
    msg(2, "Myntra", "offers@myntra.com", "Flat 60% off", "Sale ends tonight", ["CATEGORY_PROMOTIONS"], True),
    msg(3, "GitHub", "noreply@github.com", "[repo] CI passed", "All checks passed", ["CATEGORY_UPDATES"]),
    msg(4, "Rahul", "rahul@corp.in", "Re: demo notes", "Attached the notes from today."),
]


def test_classify_rules():
    assert [classify(m) for m in MAILS] == ["needs_reply", "promotions", "fyi", "fyi"]


async def test_digest_falls_back_to_rules_without_a_model(monkeypatch):
    async def no_model(messages, settings):
        return None
    monkeypatch.setattr(digest_mod, "refine", no_model)
    d = await build_digest(MAILS, {"mail": {"hours": 24}})
    assert d["summarizer"] == "rules" and d["total"] == 4
    assert d["groups"]["needs_reply"][0]["line"] == "Priya: Q3 budget"
    assert digest_text(d, vocal=True) == "You have 4 unread. 1 need a reply, from Priya. 2 FYI and 1 promotions."
    assert "**Needs a reply (1)**" in digest_text(d, vocal=False)


# ---------------------------------------------------------------- intents
def test_mail_and_booking_intents():
    assert match_mail("Summarise my unread mail").kind == "digest"
    assert match_mail("Jarvis, check my email from the last 3 days").hours == 72
    assert match_mail("read the one from Priya").who == "Priya"
    assert match_mail("what's the weather") is None
    assert match_booking("Yes, book it").kind == "confirm"
    assert match_booking("the second one").option == 2
    assert match_booking("never mind").kind == "cancel"
    assert match_booking("book a table at Toit") is None


# ---------------------------------------------------------------- Google REST client
def fake_google(record: list):
    def handler(request: httpx.Request) -> httpx.Response:
        record.append((request.method, request.url.path, dict(request.url.params)))
        path = request.url.path
        if path.endswith("/people:searchContacts") or path.endswith("/otherContacts:search"):
            q = request.url.params.get("query")
            if q and "rahul" in q.lower() and "searchContacts" in path:
                return httpx.Response(200, json={"results": [{"person": {
                    "names": [{"displayName": "Rahul Mehta"}], "emailAddresses": [{"value": "Rahul@Corp.in"}]}}]})
            return httpx.Response(200, json={})
        if path.endswith("/freeBusy"):
            body = json.loads(request.content)
            ids = [i["id"] for i in body["items"]]
            out = {"primary": {"busy": []}}
            for i in ids[1:]:
                out[i] = {"errors": [{"reason": "notFound"}]} if "outside" in i else {"busy": []}
            return httpx.Response(200, json={"calendars": out})
        if path.endswith("/calendars/primary/events") and request.method == "POST":
            return httpx.Response(200, json={"id": "evt1", "hangoutLink": "https://meet.google.com/abc-defg-hij",
                                             "htmlLink": "https://calendar.google.com/x"})
        if path.endswith("/messages") and "people" not in path:
            return httpx.Response(200, json={"messages": [{"id": "m1"}]})
        if "/messages/m1" in path:
            return httpx.Response(200, json={"id": "m1", "threadId": "t1", "snippet": "Hi &amp; hello",
                                             "labelIds": ["UNREAD"], "payload": {"headers": [
                                                 {"name": "From", "value": "Outside Person <someone@outside.org>"},
                                                 {"name": "Subject", "value": "Hello"}]}})
        return httpx.Response(404)
    return httpx.MockTransport(handler)


async def test_api_parses_messages_and_contacts():
    calls = []
    api = GoogleAPI(lambda: "tok", fake_google(calls))
    meta = await api.message_meta("m1")
    assert meta["from_name"] == "Outside Person" and meta["snippet"] == "Hi & hello"
    assert await api.find_email("Rahul") == [{"name": "Rahul Mehta", "email": "rahul@corp.in"}]


# ---------------------------------------------------------------- booking needs the user's confirm
def make_core(tmp_env, calls):
    settings, store = tmp_env
    settings.update({"location": {"timezone": "Asia/Kolkata"}})
    return Core(settings, store, providers_factory=lambda s: [make_provider("gemini", [])],
                google_api=GoogleAPI(lambda: "tok", fake_google(calls)))


async def run_ask(core, text):
    events = []
    core.hub.listeners.append(lambda e: asyncio.sleep(0, events.append(e)))
    await core.start_ask(text)
    await core.current
    core.hub.listeners.clear()
    return events


async def test_booking_only_happens_after_confirm(tmp_env):
    calls = []
    core = make_core(tmp_env, calls)
    result = await core.scheduler.propose("Rahul", 30, "next_week")
    assert result.card["kind"] == "slots" and len(result.card["data"]["options"]) == 3

    tool_names = {t for t in core.brain.tools}
    assert not any("book" in t or "confirm" in t for t in tool_names)  # the model has no way to book

    ev = await run_ask(core, "the second one")
    assert any(e["type"] == "card" and e["kind"] == "invite" for e in ev)
    assert not [c for c in calls if c[0] == "POST" and c[1].endswith("/events")]

    ev = await run_ask(core, "confirm")
    booked = [e for e in ev if e["type"] == "card" and e["kind"] == "booked"]
    assert booked and booked[0]["data"]["link"].startswith("https://meet.google.com/")
    posts = [c for c in calls if c[0] == "POST" and c[1].endswith("/events")]
    assert len(posts) == 1 and posts[0][2]["sendUpdates"] == "all"
    assert any(e["type"] == "toast" and e["message"] == "Meeting booked" for e in ev)

    ev = await run_ask(core, "confirm")  # nothing pending now: goes to the brain, never books twice
    assert len([c for c in calls if c[0] == "POST" and c[1].endswith("/events")]) == 1


async def test_private_calendar_offers_a_draft_instead(tmp_env):
    core = make_core(tmp_env, [])
    result = await core.scheduler.propose("someone@outside.org", 30, "next_week")
    assert result.card["kind"] == "draft" and "free" in result.card["data"]["text"]
    reply, data = await core.scheduler.confirm()
    assert data is None


@pytest.mark.parametrize("text", ["summarise my email", "read the one from Priya"])
async def test_mail_without_google_shows_connect_card(tmp_env, text, monkeypatch):
    from jarvis.google.auth import GoogleAuth, NeedsGoogleAuth

    def no_auth(self):
        raise NeedsGoogleAuth("Google isn't connected yet.")
    monkeypatch.setattr(GoogleAuth, "access_token", no_auth)
    settings, store = tmp_env
    core = Core(settings, store, providers_factory=lambda s: [])
    ev = await run_ask(core, text)
    assert any(e["type"] == "card" and e["kind"] == "google_auth" for e in ev)
    assert store.recent_messages(1)[-1]["content"].startswith("(Shown on screen")
