"""Hog watch, wormsign, Gen Z tone and the meme feed."""

import asyncio
import random
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from jarvis.brain.prompts import GENZ, MEMES, SLANG_DASH, system_prompt
from jarvis.commands import _norm, match_command
from jarvis.lines import line, tone_of
from jarvis.ops import hogs as hogs_mod
from jarvis.ops.hogs import ANY_COOLDOWN, HOT_FOR, App, Judge, describe, match_hog
from jarvis.ops.memes import SEED, clean, parse
from jarvis.ops.wormsign import TICK, classify
from jarvis.server import Core


@pytest.fixture
def core(tmp_env):
    settings, store = tmp_env
    return Core(settings=settings, store=store)


def _apps(**kw):
    out = {}
    for key, (cpu, mem_gb) in kw.items():
        out[key + ".exe"] = App(key + ".exe", cpu=cpu, mem=int(mem_gb * 2**30), pids=[1])
    return out


# ---- the judge -------------------------------------------------------------------------
def test_hot_needs_two_minutes_and_names_the_busiest_app():
    j = Judge()
    apps = _apps(chrome=(60, 3.1), code=(20, 1.0))
    t = 0
    while t < HOT_FOR:
        assert j.look(t, 92, 50, apps) is None
        t += 10
    reason, app = j.look(t, 92, 50, apps)
    assert reason == "cpu" and app.key == "chrome.exe" and round(app.cpu) == 60
    # Cooldown: the same alert doesn't repeat straight away.
    assert all(j.look(t + 10 * i, 95, 50, apps) is None for i in range(1, 20))


def test_a_cool_dip_resets_the_heat_but_a_small_one_doesnt():
    j = Judge()
    apps = _apps(chrome=(60, 1))
    j.look(0, 90, 40, apps)
    j.look(60, 80, 40, apps)  # above CPU_COOL: still hot
    assert j.look(120, 90, 40, apps)[0] == "cpu"
    j2 = Judge()
    j2.look(0, 90, 40, apps)
    j2.look(60, 40, 40, apps)  # really cooled down
    assert j2.look(120, 90, 40, apps) is None


def test_memory_full_twice_names_the_biggest_and_cooldowns_hold():
    j = Judge()
    apps = _apps(chrome=(5, 3.1), slack=(1, 0.8))
    assert j.look(0, 20, 93, apps) is None
    reason, app = j.look(10, 20, 93, apps)
    assert (reason, app.key) == ("mem", "chrome.exe")
    j.look(20, 20, 93, apps)
    assert j.look(30, 20, 93, apps) is None  # any-app cooldown
    # After the any-app cooldown, the same app is still on its own cooldown: the next one is named.
    # Memory stayed full the whole time, so the next look after it names the next app.
    reason, app = j.look(ANY_COOLDOWN + 40, 20, 93, apps)
    assert app.key == "slack.exe"


def test_the_line_reads_like_the_example():
    app = App("chrome.exe", cpu=12, mem=int(3.1 * 2**30), tabs=38)
    text = describe("mem", app, 92, {"persona": {"wit": False}})
    assert text == "Memory is nearly full (92%). Chrome is using 3.1 GB across 38 tabs."
    genz = describe("mem", app, 92, {"persona": {"wit": True, "tone": "genz"}})
    assert "Chrome" in genz and "3.1 GB across 38 tabs" in genz


def test_windows_own_processes_are_never_offered():
    assert not App("msmpeng.exe").closable and App("msmpeng.exe").note
    assert not App("explorer.exe").closable  # closing its windows could take the taskbar
    assert App("chrome.exe").closable and App("chrome.exe").name == "Chrome"
    assert App("some-tool.exe").name == "Some Tool"


@pytest.mark.parametrize("text,pending,want", [
    ("close it", True, "close"),
    ("Yes", True, "close"),
    ("yes close chrome", True, "close"),
    ("close it", False, None),  # nothing offered: not ours
    ("leave it", True, "leave"),
    ("no", True, "leave"),
    ("what's eating my laptop", False, "report"),
    ("why is my laptop so slow", False, "report"),
    ("laptop check", False, "report"),
    ("what is the capital of France", True, None),
])
def test_hog_phrases(text, pending, want):
    assert match_hog(_norm(text), pending) == want


class _FakeSampler:
    def __init__(self, apps, mem_pct=92.0):
        self.apps, self.mem = apps, mem_pct

    def sample(self):
        return 30.0, self.mem, self.apps

    def tabs(self, app):
        return 38 if app.key == "chrome.exe" else None

    def mem_pct(self):
        return 71.0


def test_alert_offers_close_and_only_a_yes_closes(core, monkeypatch):
    async def run():
        closed = []
        monkeypatch.setattr(hogs_mod, "_windows_of", lambda pids: [1])
        monkeypatch.setattr(hogs_mod, "close_app", lambda sampler, key: closed.append(key) or "closed")
        sent = []
        core.hub.listeners.append(lambda e: sent.append(e) or asyncio.sleep(0))
        core.hogs._sampler = _FakeSampler(_apps(chrome=(10, 3.1)))
        await core.hogs._alert("mem", core.hogs.sampler.apps["chrome.exe"], 92)
        card = next(e for e in sent if e["type"] == "card")
        assert card["kind"] == "hog" and card["data"]["offer"] and card["data"]["tabs"] == 38
        assert "38 tabs" in card["data"]["text"]
        assert closed == []  # nothing closes on its own
        assert any(e["type"] == "hog" for e in sent)
        await core.handle({"type": "hog.close", "offer": card["data"]["offer"]})
        await core.current
        assert closed == ["chrome.exe"]
        tokens = "".join(e["text"] for e in sent if e["type"] == "token")
        assert "71%" in tokens
        assert not core.hogs.pending()

    asyncio.run(run())


def test_system_culprit_is_named_without_an_offer(core):
    async def run():
        core.hogs._sampler = _FakeSampler(_apps(msmpeng=(70, 0.3)))
        text, card = await core.hogs._card("cpu", core.hogs.sampler.apps["msmpeng.exe"], 50)
        assert "Defender" in text and card["data"]["offer"] is None and not core.hogs.pending()

    asyncio.run(run())


# ---- wormsign ----------------------------------------------------------------------------
@pytest.mark.parametrize("title,exe,want", [
    ("lofi beats - YouTube", "chrome.exe", "YouTube"),
    ("cat falls off table #shorts - YouTube", "msedge.exe", "Shorts"),
    ("Instagram", "chrome.exe", "reels"),
    ("Reels | Facebook", "firefox.exe", "reels"),
    ("TikTok - Make Your Day", "brave.exe", "TikTok"),
    ("Instagram", "ApplicationFrameHost.exe", "reels"),
    ("youtube_downloader.py - Visual Studio Code", "Code.exe", None),  # not a browser
    ("Quarterly plan - Google Docs", "chrome.exe", None),
    ("Jarvis", "msedge.exe", None),
])
def test_what_counts_as_doomscrolling(title, exe, want):
    assert classify(title, exe) == want


def _work_clock(start="2026-12-14T11:00"):
    t = [datetime.fromisoformat(start).replace(tzinfo=ZoneInfo("Asia/Kolkata")).timestamp()]
    return t


def test_an_hour_of_reels_rumbles_then_surfaces_then_close_please(core):
    async def run():
        t = _work_clock()  # a Monday, 11:00
        window = [("lofi beats - YouTube", "chrome.exe")]
        core.wormsign.probe = lambda: window[0]
        core.wormsign.clock = lambda: t[0]
        sent = []
        core.hub.listeners.append(lambda e: sent.append(e) or asyncio.sleep(0))

        async def minutes(n):
            for _ in range(n * 60 // TICK):
                t[0] += TICK
                await core.wormsign.tick()

        await minutes(59)
        assert not core.wormsign.active()
        await minutes(1)
        ws = [e for e in sent if e["type"] == "wormsign"]
        assert ws[-1]["active"] and ws[-1]["stage"] == 1
        assert "60 min" in ws[-1]["text"] and "YouTube" in ws[-1]["text"]  # either wording
        # Switch to work: the rumble pauses at once, but the worm is still waiting.
        window[0] = ("Quarterly plan - Google Docs", "chrome.exe")
        await minutes(1)
        assert not core.wormsign.active() and core.wormsign.latest["pending"]
        # Back to YouTube: it resumes, and ten minutes later the worm surfaces.
        window[0] = ("more lofi - YouTube", "chrome.exe")
        await minutes(10)
        assert any(e["type"] == "wormsign" and e.get("surface") for e in sent)
        # "close please" sends it back under.
        await core.handle({"type": "ask", "text": "Close please"})
        await core.current
        assert not core.wormsign.active()
        await minutes(5)
        assert not core.wormsign.active()  # snoozed

    asyncio.run(run())


def test_no_wormsign_outside_work_hours(core):
    async def run():
        t = _work_clock("2026-12-14T21:00")
        core.wormsign.probe = lambda: ("lofi - YouTube", "chrome.exe")
        core.wormsign.clock = lambda: t[0]
        for _ in range(90 * 60 // TICK):
            t[0] += TICK
            await core.wormsign.tick()
        assert core.wormsign.minutes() == 0 and not core.wormsign.active()

    asyncio.run(run())


def test_close_please_with_no_worm(core):
    async def run():
        sent = []
        core.hub.listeners.append(lambda e: sent.append(e) or asyncio.sleep(0))
        await core.handle({"type": "ask", "text": "close please"})
        await core.current
        assert "asleep" in "".join(e.get("text", "") for e in sent if e["type"] == "token")

    asyncio.run(run())


# ---- tone ----------------------------------------------------------------------------------
def _settings(**persona):
    return {
        "persona": {"wit": True, "sarcasm": "off", **persona},
        "voice": {"mode": "text"},
        "location": {"timezone": "Asia/Kolkata", "label": "Bengaluru"},
    }


class _Roll(random.Random):
    def __init__(self, value):
        super().__init__()
        self.value = value

    def random(self):
        return self.value


def test_genz_tone_and_a_dash_of_slang_in_british():
    genz = system_prompt(_settings(tone="genz"), rng=_Roll(0.99))
    assert GENZ in genz and "British wit" not in genz
    brit = system_prompt(_settings(), rng=_Roll(0.99))
    assert "British wit" in brit and SLANG_DASH in brit
    plain = system_prompt(_settings(wit=False), rng=_Roll(0.0), memes=SEED)
    assert "No jokes" in plain and MEMES not in plain


def test_memes_only_sometimes_and_only_with_wit():
    lucky = system_prompt(_settings(tone="genz"), rng=_Roll(0.1), memes=SEED)
    assert MEMES in lucky and "Tung Tung Tung Sahur" in lucky
    unlucky = system_prompt(_settings(tone="genz"), rng=_Roll(0.9), memes=SEED)
    assert MEMES not in unlucky


def test_tone_commands():
    assert match_command("gen z mode").patch == {"persona": {"wit": True, "tone": "genz"}}
    assert match_command("Jarvis, talk normal").patch["persona"]["tone"] == "british"
    assert tone_of({"persona": {"wit": True, "tone": "genz"}}) == "genz"
    assert tone_of({"persona": {"wit": False, "tone": "genz"}}) == "plain"
    assert "bestie" in line("doom_rumble", {"persona": {"tone": "genz"}}, rng=_Roll(0.0), m=62, what="reels")


# ---- memes ------------------------------------------------------------------------------------
def test_meme_parsing_drops_the_crude_and_the_malformed():
    text = 'Sure! [{"term": "Tung Tung Tung Sahur", "meaning": "log with a bat"}, {"term": "gyatt", "meaning": "x"},' \
           ' {"term": "", "meaning": "empty"}, {"term": "tung tung tung sahur", "meaning": "dupe"}, "junk"]'
    assert parse(text) == [{"term": "Tung Tung Tung Sahur", "meaning": "log with a bat"}]
    assert parse("no json here") == []
    assert len(clean([{"term": f"m{i}", "meaning": "x"} for i in range(30)])) == 12


def test_fresh_memes_come_first_and_refresh_uses_the_brain(core, monkeypatch):
    async def run():
        from jarvis.tools import ToolResult
        import jarvis.tools.web as web

        async def fake_search(q, n=5):
            return ToolResult(content={"results": [{"title": "Brr Brr Patapim is everywhere", "snippet": "new brainrot"}]})

        async def fake_complete(prompt):
            assert "Brr Brr Patapim" in prompt
            return '[{"term": "Brr Brr Patapim", "meaning": "a forest creature with big feet"},' \
                   ' {"term": "Strawberry Elephant", "meaning": "x"}, {"term": "Chimpanzini", "meaning": "y"}]'

        monkeypatch.setattr(web, "web_search", fake_search)
        core.brain.complete = fake_complete
        assert await core.memes.refresh()
        cur = core.memes.current()
        assert cur[0]["term"] == "Brr Brr Patapim" and any(m["term"] == "6 7" for m in cur)
        assert core.store.kv_get("memes:next")

    asyncio.run(run())
