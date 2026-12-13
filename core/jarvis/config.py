"""Paths and user settings.

Everything the user owns (settings, logs, history, daily summaries) lives in
Documents\\Jarvis, never in the project folder. Secrets live in Windows
Credential Manager (see secrets.py), never in settings.json.
"""

from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path
from typing import Any


def data_dir() -> Path:
    override = os.environ.get("JARVIS_DATA_DIR")
    base = Path(override) if override else Path.home() / "Documents" / "Jarvis"
    base.mkdir(parents=True, exist_ok=True)
    (base / "daily").mkdir(exist_ok=True)
    return base


DEFAULT_SETTINGS: dict[str, Any] = {
    # sarcasm: off | sometimes | often. Only on trivial questions, never when it matters.
    # tone: british (dry wit, a dash of Gen Z slang) | genz. Wit off means plain.
    "persona": {"wit": True, "tone": "british", "sarcasm": "sometimes"},
    "voice": {
        "mode": "text",  # "text" | "vocal"
        "accent": "british",  # british | american | indian | chinese
        "voice": "bm_george",
        "speed": 1.0,
        "stt": "local",  # local (faster-whisper) | groq
        "stt_model": "small.en",  # small.en (accurate, default) | base.en (quicker)
        "kokoro_quality": "int8",  # int8 (fast) | fp32
        "barge_in": True,
        "input_device": None,
    },
    "clap": {},  # thresholds written by `python -m jarvis.audio.calibrate`
    "mail": {
        "summarizer": "local",  # local (Ollama, else rules; mail never leaves the laptop) | gemini
        "hours": 24,
    },
    "calendar": {
        "work_start": "09:30",
        "work_end": "18:30",
        "workdays": [0, 1, 2, 3, 4],  # Mon-Fri
        "default_minutes": 30,
    },
    "brain": {
        "providers": ["gemini", "groq", "ollama"],
        "gemini_model": "gemini-flash-latest",
        "groq_model": "openai/gpt-oss-120b",
        "groq_backup_model": "openai/gpt-oss-20b",  # own rate limit: takes over on a 429
        "ollama_model": "llama3.2:3b",
        "history_turns": 20,
        "max_tool_rounds": 5,
    },
    "location": {
        "auto": True,  # Windows location -> one OpenStreetMap lookup a day; else the fixed point below
        "label": "Bengaluru",
        "lat": 12.97,
        "lon": 77.59,
        "timezone": "Asia/Kolkata",
    },
    "look": {
        "theme": "auto",  # auto (follows the season) | sandstorm | winter-dunes | ... (hud/src/themes/seasons.ts)
        "orb": "maw",  # maw | rings
        "density": "comfortable",
        "radius": 16,
    },
    "behaviour": {
        "hotkey": "Ctrl+Alt+J",
        "clap_enabled": True,
        "hide_on_blur": True,  # the HUD hides itself when you click into another app
        "clap_sensitivity": 5,  # 1..10
        "followup_seconds": 8,
        "morning_brief": "10:00",
        "nightly_summary": "21:00",
        "brief_enabled": True,
        "brief_spoken": True,  # say the brief out loud when the laptop is awake
        "summary_enabled": True,
        "meeting_prep": True,  # a prep card 10 minutes before each meeting
        "meeting_prep_spoken": True,  # and a one-line spoken heads-up
        "focus_minutes": 45,  # "focus mode" with no length given
        "focus_allow_prep": True,  # meeting prep still comes through during focus
        "dock": True,  # dismissed, Jarvis shrinks to a sand strip at the screen's edge instead of vanishing
        "dock_position": "right",  # left | centre | right, just above the taskbar
        "hog_watch": True,  # name the app when the laptop runs hot or memory fills (ops/hogs.py)
        "hog_spoken": True,  # and say it once, out loud (never during focus)
        "wormsign": True,  # the dock rumbles after an hour of reels/Shorts/YouTube in work hours
        "doomscroll_minutes": 60,
        "bedtime": "00:30",  # from here until 5 AM the maw yawns and the desert dims ("" = off)
    },
    "cricket": {
        "enabled": True,  # live scores when the team below is playing
        "team": "India",  # men's national side, as ESPN names it
        "star": "Kohli",  # the batter whose arrival, 50 and 100 wake the worm
        "spoken": True,  # say wickets and milestones out loud (never during focus)
    },
    "notify": {
        "channel": "auto",  # auto (Telegram, else ntfy) | telegram | ntfy | both | off
        "ntfy_server": "https://ntfy.sh",
        # Categories: what pings the phone. Pushes are short status lines, never email text.
        "brief": True,
        "summary": True,
        "booked": True,
        "digest": True,
        "account": True,  # Google sign-in expired
        "prep": False,  # "Meeting in 10 min: <title>" (off by default: the laptop already tells you)
        "cricket": False,  # "Kohli 50*. India 187/3" (off by default)
    },
}


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in patch.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


class Settings:
    """settings.json with defaults filled in. Thread-safe, saved on every update."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "settings.json"
        self._lock = threading.Lock()
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            try:
                stored = json.loads(self.path.read_text(encoding="utf-8"))
                return _deep_merge(DEFAULT_SETTINGS, stored)
            except (OSError, json.JSONDecodeError):
                pass
        return copy.deepcopy(DEFAULT_SETTINGS)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._data = _deep_merge(self._data, patch)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=2), encoding="utf-8")
            tmp.replace(self.path)
            return copy.deepcopy(self._data)
