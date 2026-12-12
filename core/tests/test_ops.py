"""Phase 5: phone pushes, the morning brief, the nightly summary and the daily clock."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace as NS
from zoneinfo import ZoneInfo

import httpx
import pytest

from conftest import make_provider, rate_limit
from jarvis.google.api import GoogleAPI
from jarvis.ops import brief as brief_mod
from jarvis.ops.brief import compose
from jarvis.ops.daily import DailyRunner
from jarvis.ops.intents import match_ops
from jarvis.ops.location import current_place, locality_from
from jarvis.ops.notify import Notifier
from jarvis.ops.summary import build_summary, safe_facts
from jarvis.server import Core
from test_google import fake_google, run_ask

IST = ZoneInfo("Asia/Kolkata")
SECRETS = {"TELEGRAM_BOT_TOKEN": "123:abc", "TELEGRAM_CHAT_ID": "42", "NTFY_TOPIC": "jarvis-test-topic"}
WEATHER = {"location": "HSR Layout, Bengaluru", "temperature": 27, "feels_like": 29, "conditions": "partly cloudy",
           "high": 30, "low": 21, "rain_chance": 70, "rain_time": "4 pm", "umbrella": True}


def phone(sent: list, telegram_status: int = 200):
    """A fake Telegram + ntfy that records what would reach the phone."""
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.telegram.org":
            body = json.loads(request.content)
            sent.append(("telegram", body["text"], body["disable_notification"]))
            return httpx.Response(telegram_status, json={"ok": telegram_status == 200, "description": "nope"})
        sent.append(("ntfy", request.content.decode(), request.headers["Priority"]))
        return httpx.Response(200, json={})
    return httpx.MockTransport(handler)


def notifier(settings, sent, secrets=SECRETS, telegram_status=200):
    return Notifier(settings.get, transport=phone(sent, telegram_status), secret=secrets.get)


# ---------------------------------------------------------------- pushes
async def test_auto_uses_telegram_and_ntfy_only_as_backup(tmp_env):
    settings, _ = tmp_env
    sent: list = []
    result = await notifier(settings, sent).push("brief", "hello")
    assert result.sent == ["telegram"] and [s[0] for s in sent] == ["telegram"]

    sent.clear()
    result = await notifier(settings, sent, telegram_status=500).push("booked", "Meeting booked", "high")
    assert result.sent == ["ntfy"] and "telegram" in result.failed
    assert sent[-1] == ("ntfy", "Meeting booked", "high")
    assert "123:abc" not in json.dumps(result.failed)  # the bot token never shows up in errors


async def test_push_respects_channel_and_categories(tmp_env):
    settings, _ = tmp_env
    sent: list = []
    settings.update({"notify": {"digest": False}})
    assert (await notifier(settings, sent).push("digest", "x")).skipped
    settings.update({"notify": {"channel": "off"}})
    assert (await notifier(settings, sent).push("brief", "x")).skipped
    settings.update({"notify": {"channel": "both"}})
    assert (await notifier(settings, sent).push("brief", "x")).sent == ["telegram", "ntfy"]
    assert (await notifier(settings, [], secrets={}).push("brief", "x")).skipped == "no push channel set up"


async def test_pushes_never_carry_email_text(tmp_env):
    settings, store = tmp_env
    settings.update({"location": {"timezone": "Asia/Kolkata"}})
    core = Core(settings, store, providers_factory=lambda s: [make_provider("gemini", [])],
                google_api=GoogleAPI(lambda: "tok", fake_google([])))
    sent: list = []
    core.notifier = notifier(settings, sent)
    await run_ask(core, "summarise my email")
    assert len(sent) == 1
    text = sent[0][1]
    assert text.startswith("Mail digest ready: 1 unread")
    for private in ("Hello", "Outside Person", "someone@outside.org", "hello"):
        assert private not in text

    sent.clear()
    await core.scheduler.propose("Rahul", 30, "next_week")
    await run_ask(core, "option 1")
    await run_ask(core, "confirm")
    assert len(sent) == 1 and sent[0][1].startswith("Meeting booked:") and "Rahul Mehta" in sent[0][1]


# ---------------------------------------------------------------- brief
def test_compose_brief_text():
    now = datetime(2026, 12, 14, 10, 0, tzinfo=IST)
    events = [{"title": f"Call {i}", "start": f"2026-12-14T1{i + 1}:00:00+05:30", "all_day": False} for i in range(4)]
    spoken, push = compose(now, WEATHER, events, 12, False, "HSR Layout, Bengaluru")
    assert spoken.startswith("Good morning. It's 27 degrees and partly cloudy")
    assert "70% chance of rain around 4 pm, carry an umbrella." in spoken
    assert "4 meetings left today; the first is Call 0 at 11:00 am" in spoken
    assert push.splitlines() == [
        "Morning brief · HSR Layout, Bengaluru",
        "27°, partly cloudy (H 30 / L 21)",
        "Rain 70% around 4 pm, carry an umbrella",
        "4 meetings: 11:00 am Call 0, 12:00 pm Call 1, 1:00 pm Call 2 (+1 more)",
        "12 unread emails",
    ]


async def test_brief_with_expired_google_still_goes_and_asks_to_sign_in_once(tmp_env, monkeypatch):
    settings, store = tmp_env
    settings.update({"location": {"auto": False}})

    async def weather(*a):
        return dict(WEATHER, location="Bengaluru")
    monkeypatch.setattr(brief_mod, "fetch_weather", weather)
    expired = httpx.MockTransport(lambda r: httpx.Response(401))
    core = Core(settings, store, providers_factory=lambda s: [], google_api=GoogleAPI(lambda: "tok", expired))
    sent: list = []
    core.notifier = notifier(settings, sent)

    b = await brief_mod.run_brief(core, push=True)
    assert b.auth_needed and b.card["data"]["weather"]["temperature"] == 27
    assert "sign in again" in b.spoken
    assert [s[1].splitlines()[-1] for s in sent] == [
        "Google sign-in expired: open Jarvis to reconnect",
        "Google sign-in expired. Open Jarvis and press Connect Google.",
    ]
    assert sent[1][2] is False  # high priority: makes a sound

    sent.clear()
    await brief_mod.run_brief(core, push=True)
    assert len(sent) == 1  # the sign-in reminder goes once a day
    assert store.tasks_for_day(date.today().isoformat())[-1]["task"] == "morning brief"


async def test_brief_me_is_local_and_never_pushes(tmp_env, monkeypatch):
    settings, store = tmp_env
    settings.update({"location": {"auto": False, "timezone": "Asia/Kolkata"}})

    async def weather(*a):
        return WEATHER
    monkeypatch.setattr(brief_mod, "fetch_weather", weather)
    core = Core(settings, store, providers_factory=lambda s: [], google_api=GoogleAPI(lambda: "tok", fake_google([])))
    sent: list = []
    core.notifier = notifier(settings, sent)
    ev = await run_ask(core, "brief me")
    assert any(e["type"] == "card" and e["kind"] == "brief" for e in ev)
    assert [e for e in ev if e["type"] == "done"][0]["provider"] == "local"
    assert "".join(e["text"] for e in ev if e["type"] == "token") == ""  # text mode: the card is the answer
    assert "27 degrees" in store.recent_messages(1)[-1]["content"]  # but follow-ups still have context
    assert sent == []


# ---------------------------------------------------------------- location
def test_locality_names():
    assert locality_from({"suburb": "HSR Layout", "city": "Bengaluru"}) == "HSR Layout, Bengaluru"
    assert locality_from({"city": "Bengaluru"}) == "Bengaluru"
    assert locality_from({"quarter": "Electronics City Phase 1", "town": "Electronic City",
                          "county": "Bangalore South", "state_district": "Bengaluru Urban"}) == "Electronics City Phase 1, Bengaluru"


async def test_location_is_looked_up_once_a_day_with_rounded_coords(tmp_env):
    settings, store = tmp_env
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"address": {"suburb": "Koramangala", "city": "Bengaluru"}})
    calls = []

    def locate():
        calls.append(1)
        return (12.934567, 77.626543)
    s = settings.get()
    place = await current_place(s, store, today=date(2026, 12, 14), locate=locate, transport=httpx.MockTransport(handler))
    again = await current_place(s, store, today=date(2026, 12, 14), locate=locate, transport=httpx.MockTransport(handler))
    assert place.label == again.label == "Koramangala, Bengaluru"
    assert len(calls) == 1 and len(seen) == 1
    assert seen[0].url.params["lat"] == "12.93" and seen[0].url.params["lon"] == "77.63"
    assert seen[0].headers["User-Agent"].startswith("JarvisJrProMax/")

    off = await current_place(s, store, today=date(2026, 12, 15), locate=lambda: None)
    assert off.source == "settings" and off.label == "Bengaluru"


# ---------------------------------------------------------------- summary
def _log(store, day, rows):
    for ts, task, result in rows:
        with store._lock:
            store._db.execute("INSERT INTO task_log (ts, task, result) VALUES (?, ?, ?)",
                              (f"{day}T{ts}", task, result if isinstance(result, str) else json.dumps(result)))
            store._db.commit()


ROWS = [
    ("09:01:00", "wake", "double clap"),
    ("10:00:05", "morning brief", "pushed via telegram"),
    ("11:20:00", "email digest", {"unread": 6, "needs_reply": 2, "fyi": 3, "promotions": 1}),
    ("11:25:00", "email summarised", {"from": "Priya Sharma"}),
    ("15:00:00", "meeting booked", {"with": "Rahul Mehta", "start": "2026-12-15T11:00:00+05:30", "minutes": 30}),
]


def test_safe_facts_hide_email_senders():
    facts = safe_facts([{"ts": f"x{t}", "task": k, "result": r if isinstance(r, str) else json.dumps(r)} for t, k, r in ROWS],
                       {"groq": 5})
    text = " ".join(facts)
    assert "Priya" not in text and "Summarised 1 email thread(s)" in text
    assert "Booked a 30-minute meeting with Rahul Mehta for Tuesday at 11:00 am" in text
    assert "Answered 5 question(s)" in text


async def test_summary_uses_the_model_and_keeps_the_log_local(tmp_env):
    settings, store = tmp_env
    day = date(2026, 12, 14)
    _log(store, day.isoformat(), ROWS)
    reply = NS(choices=[NS(message=NS(content="A steady day: one meeting booked and the inbox under control."))])
    provider = make_provider("groq", [reply])
    core = Core(settings, store, providers_factory=lambda s: [provider])
    s = await build_summary(core, day)
    assert s.source == "groq" and s.recap.startswith("A steady day")
    sent_to_model = json.dumps(provider.client.calls[0]["messages"])
    assert "Priya" not in sent_to_model
    md = s.path.read_text(encoding="utf-8")
    assert s.path.name == "2026-12-14.md"
    assert "## Recap" in md and "## Log" in md and "from Priya Sharma" in md  # full detail stays on the laptop


async def test_summary_falls_back_to_rules(tmp_env):
    settings, store = tmp_env
    day = date(2026, 12, 14)
    _log(store, day.isoformat(), ROWS[:3])
    core = Core(settings, store, providers_factory=lambda s: [make_provider("gemini", [rate_limit()])])
    s = await build_summary(core, day)
    assert s.source == "rules" and s.recap.startswith("Today Jarvis made 1 email digest(s)")
    empty = await build_summary(core, date(2026, 12, 13))
    assert empty.recap == "A quiet day: nothing was logged." and "Nothing logged today." in empty.markdown


# ---------------------------------------------------------------- the clock
async def test_daily_runner_fires_once_inside_the_grace_window(tmp_env):
    settings, store = tmp_env
    core = Core(settings, store, providers_factory=lambda s: [])
    runner = DailyRunner(core)
    ran = []

    async def fake_run(name, day=None, push=True):
        ran.append((name, day))
    runner.run_job = fake_run
    d = datetime(2026, 12, 14, 9, 59, tzinfo=IST)
    assert await runner.tick(d) == []
    assert await runner.tick(d + timedelta(minutes=1)) == ["brief"]
    assert await runner.tick(d + timedelta(minutes=31)) == []  # once a day
    late = datetime(2026, 12, 15, 14, 0, tzinfo=IST)  # laptop woke 4 h late: too late for a morning brief
    assert await runner.tick(late) == []
    assert await runner.tick(datetime(2026, 12, 15, 13, 59, tzinfo=IST)) == ["brief"]
    assert await runner.tick(datetime(2026, 12, 15, 23, 50, tzinfo=IST)) == ["summary"]
    settings.update({"behaviour": {"summary_enabled": False, "morning_brief": "08:30"}})
    assert await runner.tick(datetime(2026, 12, 16, 8, 30, tzinfo=IST)) == ["brief"]
    assert await runner.tick(datetime(2026, 12, 16, 21, 0, tzinfo=IST)) == []
    assert ran[0] == ("brief", date(2026, 12, 14))


async def test_missed_summary_is_written_quietly_next_day(tmp_env):
    settings, store = tmp_env
    core = Core(settings, store, providers_factory=lambda s: [])
    sent: list = []
    core.notifier = notifier(settings, sent)
    _log(store, "2026-12-14", ROWS[:1])
    runner = DailyRunner(core)
    assert await runner.catch_up(datetime(2026, 12, 15, 9, 0, tzinfo=IST))
    assert sent == []
    assert not await runner.catch_up(datetime(2026, 12, 15, 9, 5, tzinfo=IST))  # file exists now


@pytest.mark.parametrize("text,job", [
    ("brief me", "brief"), ("Jarvis, morning brief", "brief"), ("give me my briefing", "brief"),
    ("summarise my day", "summary"), ("daily summary", "summary"),
    ("summarise my email", None), ("brief history of rome", None),
])
def test_ops_phrases(text, job):
    assert match_ops(text) == job
