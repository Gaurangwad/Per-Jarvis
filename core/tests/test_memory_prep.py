from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from jarvis.brain.prompts import system_prompt
from jarvis.brain.router import build_providers
from jarvis.memory import memory_tools, relevant
from jarvis.ops import prep
from jarvis.server import Core

IST = ZoneInfo("Asia/Kolkata")


# ---------------------------------------------------------------- memory
async def test_remember_recall_forget_round_trip(tmp_env):
    settings, store = tmp_env
    core = Core(settings, store, providers_factory=lambda s: [])
    tools = {t.name: t for t in memory_tools(core)}
    await tools["remember"].fn(text="Passport expires in May 2027.")
    await tools["remember"].fn(text="Spare house key is with Ravi.")
    assert [m["text"] for m in store.memories()] == ["Spare house key is with Ravi.", "Passport expires in May 2027."]

    hit = (await tools["recall"].fn(query="when does my passport expire")).content
    assert hit["memories"][0].startswith("Passport expires in May 2027.")

    gone = (await tools["forget"].fn(query="the passport note")).content
    assert gone == {"forgotten": "Passport expires in May 2027."}
    assert [m["text"] for m in store.memories()] == ["Spare house key is with Ravi."]


def test_only_related_memories_reach_the_prompt():
    items = [
        {"id": 1, "ts": "2026-12-12T10:00:00", "text": "Passport expires in May 2027."},
        {"id": 2, "ts": "2026-12-12T10:01:00", "text": "Allergic to peanuts."},
    ]
    assert relevant(items, "what's the weather like") == []
    assert relevant(items, "when do I need to renew my passports?") == ["Passport expires in May 2027. (noted 2026-12-12)"]
    settings = {"location": {"timezone": "Asia/Kolkata"}, "persona": {"wit": False}, "voice": {"mode": "text"}}
    prompt = system_prompt(settings, memories=relevant(items, "passport renewal"))
    assert "Passport expires" in prompt and "peanuts" not in prompt


def test_groq_backup_model_follows_the_main_one(monkeypatch):
    import jarvis.brain.router as router

    monkeypatch.setattr(router, "get_secret", lambda name: "k" if name == "GROQ_API_KEY" else None)
    brain = {"providers": ["gemini", "groq", "ollama"], "gemini_model": "g", "groq_model": "big",
             "groq_backup_model": "small", "ollama_model": "o"}
    got = [(p.name, p.model) for p in build_providers({"brain": brain})]
    assert got == [("groq", "big"), ("groq-backup", "small"), ("ollama", "o")]


# ---------------------------------------------------------------- meeting prep
def _event(start: datetime, **kw):
    return {
        "id": "ev1", "title": "Design review", "start": start.isoformat(), "all_day": False,
        "attendees": [
            {"name": "Me", "email": "me@x.com", "self": True},
            {"name": "Priya", "email": "priya@x.com", "self": False},
        ],
        **kw,
    }


def test_due_window_and_solo_blocks():
    now = datetime(2026, 12, 14, 14, 50, tzinfo=IST)
    soon = _event(now + timedelta(minutes=10))
    later = _event(now + timedelta(minutes=11), id="ev2")
    solo = _event(now + timedelta(minutes=5), id="ev3", attendees=[{"name": "Me", "email": "me@x.com", "self": True}])
    assert [e["id"] for e in prep.due([soon, later, solo], now, set())] == ["ev1"]
    assert prep.due([soon], now, {f"ev1@{soon['start']}"}) == []


class _FakeGoogle:
    def __init__(self, events):
        self._events = events
        self.calls = 0

    async def events(self, start, end, tz):
        self.calls += 1
        return self._events

    async def last_with(self, email):
        return {"subject": "Mockups v3", "date": "Fri, 11 Dec 2026", "snippet": "Attached the new flows",
                "from_email": email}


async def test_prep_announces_once_with_last_thread(tmp_env, monkeypatch):
    settings, store = tmp_env
    monkeypatch.setattr(prep.GoogleAuth, "signed_in", staticmethod(lambda: True))
    now = datetime(2026, 12, 14, 14, 50, tzinfo=IST)
    core = Core(settings, store, providers_factory=lambda s: [])
    core.google = _FakeGoogle([_event(now + timedelta(minutes=9))])
    sent = []

    async def capture(event):
        sent.append(event)
    core.hub.broadcast = capture
    pushes = []

    async def push(category, text, **kw):
        pushes.append((category, text))
    core.notifier.push = push

    runner = prep.MeetingPrep(core)
    assert await runner.tick(now) == ["Design review"]
    assert await runner.tick(now + timedelta(seconds=30)) == []  # once per meeting
    card = next(e for e in sent if e["type"] == "card")
    person = card["data"]["people"][0]
    assert card["kind"] == "prep" and person["name"] == "Priya" and person["last"]["subject"] == "Mockups v3"
    assert pushes == [("prep", "Meeting in 9 min: Design review")]  # a title, never email text
    assert core.google.calls == 1  # fetched at most every two minutes


def test_birthday_command_sets_persona():
    from jarvis.commands import match_command

    for text, want in [
        ("My birthday is 14 March", "03-14"),
        ("my birthday is March 14th", "03-14"),
        ("My birthday is on the 3rd of June", "06-03"),
    ]:
        result = match_command(text)
        assert result is not None and result.patch == {"persona": {"birthday": want}}
    assert match_command("my birthday is soon") is None
