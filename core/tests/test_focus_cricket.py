"""Focus mode and live cricket: the parsing, the moments, the muting."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from jarvis.commands import _norm
from jarvis.ops.cricket import IDLE_EVERY, LIVE_EVERY, PRE_EVERY, events, find_match, parse_summary
from jarvis.ops.focus import match_focus, parse_minutes
from jarvis.server import Core as _Core


@pytest.fixture(autouse=True)
def _isolated(tmp_env):
    """Every Core here works in a temp folder, never Documents\\Jarvis."""
    global Core
    settings, store = tmp_env

    def make():
        return _Core(settings=settings, store=store)

    Core = make
    yield


Core = None  # set per test by _isolated


# ---- focus ---------------------------------------------------------------------------
@pytest.mark.parametrize("text,kind,minutes", [
    ("Focus for 45 minutes", "start", 45),
    ("focus mode", "start", None),
    ("Jarvis, focus for an hour", "start", 60),
    ("I need to focus for 1 hour 30 minutes", "start", 90),
    ("deep work for 2 hours", "start", 120),
    ("focus 25 min", "start", 25),
    ("End focus", "stop", None),
    ("How long left?", "status", None),
])
def test_focus_phrases(text, kind, minutes):
    intent = match_focus(_norm(text))
    assert intent is not None and intent.kind == kind and intent.minutes == minutes


@pytest.mark.parametrize("text", ["focus on the budget report", "what is focus", "focus for 900 minutes"])
def test_focus_leaves_other_questions_alone(text):
    assert match_focus(_norm(text)) is None


def test_parse_minutes():
    assert parse_minutes("half an hour") == 30
    assert parse_minutes("1.5 hours") == 90
    assert parse_minutes("soon") is None


class FakeVoice:
    busy = False

    def __init__(self):
        self.said = []

    def say_now(self, text):
        self.said.append(text)


def test_focus_mutes_pushes_and_speech(tmp_path):
    async def go():
        core = Core()
        core.voice = FakeVoice()
        events_seen = []

        async def listen(e):
            events_seen.append(e)

        core.hub.listeners.append(listen)
        reply = await core.focus.start(45)
        assert "45 minutes" in reply and core.focus.active()
        assert any(e["type"] == "focus" and e["until"] for e in events_seen)
        assert core._push_muted("brief") and core._push_muted("cricket")
        assert not core._push_muted("prep")  # meeting prep is let through by default
        assert not core.may_speak("cricket") and core.may_speak("prep")
        result = await core.notifier.push("brief", "hello")
        assert result.skipped == "focus mode is on"
        reply = await core.focus.stop()
        assert reply.startswith("Focus off") and not core.focus.active()
        assert core.may_speak("cricket")

    asyncio.run(go())


def test_focus_ends_on_time(tmp_path):
    async def go():
        core = Core()
        core.voice = FakeVoice()
        await core.focus.start(1)
        until = core.focus.until()
        core.focus.now = lambda: until + timedelta(seconds=1)  # the clock jumps past the end
        core.focus._arm(until)
        await asyncio.sleep(0.05)
        assert not core.focus.active()
        assert core.voice.said == ["Time's up. The storm has cleared."]

    asyncio.run(go())


def test_focus_command_goes_through_ask(tmp_path):
    async def go():
        core = Core()
        seen = []

        async def listen(e):
            seen.append(e)

        core.hub.listeners.append(listen)
        await core._ask("focus for 20 minutes")
        assert any(e["type"] == "token" and "20 minutes" in e["text"] for e in seen)
        assert core.focus.active()

    asyncio.run(go())


# ---- cricket -------------------------------------------------------------------------
NOW = datetime(2026, 12, 13, 10, 0, tzinfo=timezone.utc)


def header(state="in", team="India", date="2026-12-13T08:00:00Z"):
    return {"sports": [{"leagues": [{"id": "24900", "events": [
        {"id": "999", "title": "1st ODI", "status": state, "date": date,
         "fullStatus": {"summary": "India won by 5 wickets" if state == "post" else "", "type": {"state": state}},
         "competitors": [{"displayName": team, "abbreviation": "IND", "score": "", "isNational": True},
                         {"displayName": "Sri Lanka", "abbreviation": "SL", "score": "", "isNational": True}]},
        {"id": "1", "title": "Only Test", "status": "in", "date": date,
         "competitors": [{"displayName": "India Women", "abbreviation": "IND-W", "isNational": True},
                         {"displayName": "South Africa Women", "abbreviation": "SA-W", "isNational": True}]},
    ]}]}]}


def summary(batting="India", wickets=2, score="98/2 (18 ov)", rows=(), state="in", status=""):
    other = "Sri Lanka" if batting == "India" else "India"
    abbr = {"India": "IND", "Sri Lanka": "SL"}

    def comp(name):
        b = name == batting
        return {"team": {"displayName": name, "abbreviation": abbr[name]}, "score": score if b else "",
                "linescores": [{"period": 1, "isCurrent": 1, "isBatting": b, "wickets": wickets if b else 0,
                                "score": score if b else None}]}

    return {
        "header": {"competitions": [{"description": "1st ODI",
                                     "status": {"summary": status, "type": {"state": state}},
                                     "competitors": [comp("India"), comp("Sri Lanka")]}]},
        "matchcards": [{"headline": "Batting", "teamName": batting, "playerDetails": [
            {"playerName": n, "dismissal": d, "runs": str(r), "ballsFaced": str(b)} for n, d, r, b in rows]},
            {"headline": "Bowling", "teamName": other, "playerDetails": []}],
    }


MATCH = {"id": "999", "title": "1st ODI", "state": "in"}


def test_find_match_skips_womens_and_picks_live():
    m = find_match(header(), "India", NOW)
    assert m["id"] == "999" and m["league"] == "24900" and m["state"] == "in"
    assert find_match(header(team="Australia"), "India", NOW) is None
    old = header(state="pre", date="2026-12-20T08:00:00Z")
    assert find_match(old, "India", NOW) is None  # a week away: not today's business


def test_kohli_walks_in_and_reaches_fifty():
    base = [("RG Sharma", "caught", 40, 38), ("Shubman Gill", "not out", 30, 40)]
    s1 = parse_summary(summary(rows=base + [("V Kohli", "", 0, 0)]), MATCH, "Kohli")
    s2 = parse_summary(summary(wickets=3, score="99/3 (19 ov)",
                               rows=base[:1] + [("Shubman Gill", "bowled", 30, 41), ("V Kohli", "not out", 0, 1)]),
                       MATCH, "Kohli")
    got = events(s1, s2, "India", "Kohli")
    assert [e["kind"] for e in got] == ["wicket", "star_in"]
    assert got[0]["text"] == "India lose Gill for 30. IND 99/3 (19 ov)."
    assert got[1]["text"] == "Kohli walks in. IND 99/3 (19 ov)."
    s3 = parse_summary(summary(wickets=3, score="160/3 (30 ov)",
                               rows=base[:1] + [("Shubman Gill", "bowled", 30, 41), ("V Kohli", "not out", 52, 48)]),
                       MATCH, "Kohli")
    got = events(s2, s3, "India", "Kohli")
    assert [e["kind"] for e in got] == ["star_50"]
    assert got[0]["text"].startswith("Fifty for Kohli. 52 off 48.")
    assert s3.at_crease == [{"name": "V Kohli", "runs": 52, "balls": 48}]


def test_wicket_when_india_bowl_and_the_result():
    rows = [("P Nissanka", "not out", 20, 25), ("K Mendis", "not out", 10, 12)]
    s1 = parse_summary(summary(batting="Sri Lanka", wickets=0, score="30/0 (6 ov)", rows=rows), MATCH, "Kohli")
    s2 = parse_summary(summary(batting="Sri Lanka", wickets=1, score="34/1 (7 ov)",
                               rows=[("P Nissanka", "caught", 22, 28), rows[1]]), MATCH, "Kohli")
    got = events(s1, s2, "India", "Kohli")
    assert got == [{"kind": "wicket", "text": "Wicket! Nissanka for 22 gone. SL 34/1 (7 ov)."}]
    done = parse_summary(summary(batting="Sri Lanka", wickets=1, score="34/1 (7 ov)", state="post",
                                 status="India won by 5 wickets", rows=rows), MATCH, "Kohli")
    assert events(s2, done, "India", "Kohli")[-1] == {"kind": "result", "text": "India won by 5 wickets."}


def test_first_look_is_only_a_baseline():
    s = parse_summary(summary(rows=[("V Kohli", "not out", 77, 60)]), MATCH, "Kohli")
    assert events(None, s, "India", "Kohli") == []


def test_watcher_polls_and_announces(monkeypatch):
    async def go():
        core = Core()
        core.voice = FakeVoice()
        seen = []

        async def listen(e):
            seen.append(e)

        core.hub.listeners.append(listen)
        pages = [summary(rows=[("V Kohli", "", 0, 0)]),
                 summary(wickets=3, rows=[("V Kohli", "not out", 0, 1)], score="99/3 (19 ov)")]

        async def fake_get(url, **params):
            return header() if "header" in url else pages.pop(0)

        monkeypatch.setattr(core.cricket, "_get", fake_get)
        assert await core.cricket.poll(NOW) == LIVE_EVERY
        assert core.cricket.latest["title"] == "1st ODI"
        assert await core.cricket.poll(NOW) == LIVE_EVERY
        kinds = [e["kind"] for e in seen if e["type"] == "cricket.event"]
        assert kinds == ["wicket", "star_in"]
        assert core.voice.said[-1].startswith("Kohli walks in")

        # During focus the score still updates, but nothing surfaces or speaks.
        await core.focus.start(30)
        pages.append(summary(wickets=3, rows=[("V Kohli", "not out", 51, 40)], score="150/3 (28 ov)"))
        said = len(core.voice.said)
        await core.cricket.poll(NOW)
        assert [e["kind"] for e in seen if e["type"] == "cricket.event"] == ["wicket", "star_in"]
        assert len(core.voice.said) == said
        assert "150/3" in core.cricket.latest["teams"][0]["score"]

    asyncio.run(go())


def test_watcher_idle_and_pre(monkeypatch):
    async def go():
        core = Core()

        async def none(url, **params):
            return header(team="Australia")

        monkeypatch.setattr(core.cricket, "_get", none)
        assert await core.cricket.poll(NOW) == IDLE_EVERY and core.cricket.latest is None

        async def pre(url, **params):
            return header(state="pre", date="2026-12-13T12:00:00Z")

        monkeypatch.setattr(core.cricket, "_get", pre)
        assert await core.cricket.poll(NOW) == PRE_EVERY and core.cricket.latest["state"] == "pre"

    asyncio.run(go())
