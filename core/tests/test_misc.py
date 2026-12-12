from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from conftest import _Stream, chunk, make_provider
from jarvis.commands import match_command
from jarvis.hotkey import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT, parse_hotkey
from jarvis.server import Core, create_app
from jarvis.tools.weather import summarise_forecast


def test_commands():
    assert match_command("Vocal").patch == {"voice": {"mode": "vocal"}}
    assert match_command("Jarvis, text mode.").patch == {"voice": {"mode": "text"}}
    r = match_command("Jarvis, switch to Indian accent")
    assert r.patch == {"voice": {"accent": "indian", "voice": "en-IN-PrabhatNeural"}}
    assert match_command("new chat").clear_history
    assert match_command("what's the weather") is None


def test_parse_hotkey():
    assert parse_hotkey("Ctrl+Alt+J") == (MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("J"))
    with pytest.raises(ValueError):
        parse_hotkey("Ctrl+Alt")


def test_summarise_forecast_picks_peak_rain():
    data = {
        "current": {"time": "2026-12-11T10:00", "temperature_2m": 24.4,
                    "apparent_temperature": 25.1, "weather_code": 2},
        "daily": {"time": ["2026-12-11"], "temperature_2m_max": [28.6], "temperature_2m_min": [17.2]},
        "hourly": {
            "time": ["2026-12-11T08:00", "2026-12-11T12:00", "2026-12-11T16:00", "2026-12-12T16:00"],
            "precipitation_probability": [90, 20, 70, 100],
        },
    }
    card = summarise_forecast(data, "Bengaluru")
    assert card["temperature"] == 24 and card["high"] == 29 and card["low"] == 17
    assert card["conditions"] == "partly cloudy"
    # 08:00 is in the past and tomorrow doesn't count.
    assert card["rain_chance"] == 70 and card["rain_time"] == "4 pm" and card["umbrella"]


def test_websocket_round_trip(tmp_env):
    settings, store = tmp_env
    provider = make_provider("gemini", [_Stream([chunk("Hi from "), chunk("Jarvis")])])
    core = Core(settings, store, providers_factory=lambda s: [provider])
    app = create_app(core, enable_hotkey=False)
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            assert ws.receive_json()["type"] == "hello"
            ws.send_json({"type": "ask", "text": "hello"})
            events = []
            while True:
                e = ws.receive_json()
                events.append(e)
                if e["type"] == "usage":
                    break
            types = [e["type"] for e in events]
            assert types[0] == "ask" and "done" in types
            assert "".join(e["text"] for e in events if e["type"] == "token") == "Hi from Jarvis"

            ws.send_json({"type": "ask", "text": "vocal"})
            events = [ws.receive_json() for _ in range(4)]
            assert any(e["type"] == "settings" and e["settings"]["voice"]["mode"] == "vocal" for e in events)


def test_websocket_rejects_foreign_origin(tmp_env):
    settings, store = tmp_env
    app = create_app(Core(settings, store, providers_factory=lambda s: []), enable_hotkey=False)
    with TestClient(app) as client:
        with pytest.raises(Exception):
            with client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_json()


class _FakeDock:
    def __init__(self) -> None:
        self.frames: list[tuple[int, int, int]] = []

    def set_frame(self, w: int, h: int, rgba: bytes) -> None:
        self.frames.append((w, h, len(rgba)))


class _FakeShell:
    def __init__(self) -> None:
        self.hides: list[bool] = []
        self.docks: list[str | None] = []
        self.mode = "full"
        self.dock = _FakeDock()

    def hide(self, refocus: bool = True, dock: str | None = None) -> None:
        self.hides.append(refocus)
        self.docks.append(dock)
        self.mode = "dock" if dock else "hidden"

    def show(self) -> bool:
        self.mode = "full"
        return True

    def away(self) -> None:
        self.mode = "hidden"


@pytest.mark.parametrize("msg, expected", [
    ({"type": "window.hide"}, True),  # Esc: hand the keyboard back to your previous app
    ({"type": "window.hide", "refocus": False}, False),  # clicked into another app: stay there
])
async def test_window_hide_refocus(tmp_path, msg, expected):
    from jarvis.config import Settings
    from jarvis.store import Store

    core = Core(Settings(tmp_path / "settings.json"), Store(tmp_path / "store"), providers_factory=lambda s: [])
    core.shell = _FakeShell()
    await core.handle(msg)
    assert core.shell.hides == [expected]


async def test_dismiss_docks_by_default_and_the_dock_comes_back(tmp_path):
    from jarvis.config import Settings
    from jarvis.store import Store

    core = Core(Settings(tmp_path / "settings.json"), Store(tmp_path / "store"), providers_factory=lambda s: [])
    core.shell = _FakeShell()
    seen = []

    async def listen(e):
        seen.append(e)

    core.hub.listeners.append(listen)
    await core.handle({"type": "window.hide", "refocus": False})
    assert core.shell.docks == ["right"] and seen[-1] == {"type": "window", "mode": "dock"}
    import base64

    await core.handle({"type": "dock.frame", "w": 2, "h": 1, "rgba": base64.b64encode(bytes(8)).decode()})
    await core.handle({"type": "dock.frame", "w": 2, "h": 1, "rgba": "not base64!"})
    assert core.shell.dock.frames == [(2, 1, 8)]
    await core.handle({"type": "window.show"})
    assert [e["type"] for e in seen[-2:]] == ["window", "summon"] and seen[-1]["via"] == "dock"
    await core.handle({"type": "window.away"})
    assert core.shell.mode == "hidden"
    core.settings.update({"behaviour": {"dock": False}})
    await core.handle({"type": "window.hide"})
    assert core.shell.docks[-1] is None  # dock off: a plain hide


def test_hide_on_blur_defaults_on(tmp_path):
    from jarvis.config import Settings

    assert Settings(tmp_path / "settings.json").get()["behaviour"]["hide_on_blur"] is True


def _prompt_settings(sarcasm: str, wit: bool = True) -> dict:
    return {
        "location": {"timezone": "Asia/Kolkata", "label": "Bengaluru"},
        "persona": {"wit": wit, "sarcasm": sarcasm},
        "voice": {"mode": "text"},
    }


class _Roll:
    def __init__(self, value: float) -> None:
        self.value = value

    def random(self) -> float:
        return self.value


@pytest.mark.parametrize("sarcasm, wit, roll, licensed", [
    ("sometimes", True, 0.1, True),
    ("sometimes", True, 0.9, False),  # most answers stay straight
    ("often", True, 0.7, True),
    ("off", True, 0.0, False),
    ("often", False, 0.0, False),  # wit off means no sarcasm either
])
def test_sarcasm_license(sarcasm, wit, roll, licensed):
    from jarvis.brain.prompts import system_prompt

    prompt = system_prompt(_prompt_settings(sarcasm, wit), rng=_Roll(roll))
    assert ("Sarcasm is allowed" in prompt) is licensed


def test_sarcasm_commands():
    assert match_command("be sarcastic").patch == {"persona": {"wit": True, "sarcasm": "often"}}
    assert match_command("no sarcasm").patch == {"persona": {"sarcasm": "off"}}


def test_dock_pixels_are_premultiplied_bgra():
    from jarvis.dock import premultiplied_bgra

    # One opaque red pixel, one half-transparent white pixel.
    out = premultiplied_bgra(bytes([255, 0, 0, 255, 255, 255, 255, 128]), 2, 1)
    assert list(out) == [0, 0, 255, 255, 128, 128, 128, 128]
