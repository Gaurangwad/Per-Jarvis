"""Wormsign for doomscrolling: an hour of reels in work hours and the dock rumbles.

Every 15 seconds Jarvis reads one thing: which window is in front (its title
and app). If that's YouTube, Shorts, Instagram reels or TikTok in a browser
(or their Windows apps) during your work hours, the minutes add up. Titles
are matched here and thrown away; nothing is stored but the minute count,
and nothing leaves the laptop.

  60 min   the dock rumbles: "Wormsign. 62 min of YouTube. Touch sand?"
  +10 min  still at it: the worm surfaces, and again every 15 minutes after
  "close please" (typed or said to Jarvis): the worm goes back under for
           30 minutes

The rumble pauses the moment you switch to something else, and comes back if
you return. Ten minutes away and the session (and its count) is over.
"""

from __future__ import annotations

import asyncio
import ctypes
import logging
import os
import re
import time
from collections import Counter
from datetime import datetime
from typing import TYPE_CHECKING, Any, Callable
from zoneinfo import ZoneInfo

from ..lines import line

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

TICK = 15  # seconds between looks
GAP = 10 * 60  # this long away and the session is over
SURFACE_AFTER, SURFACE_EVERY = 10, 15  # minutes: first surfacing after the rumble, then repeats
SNOOZE = 30 * 60  # "close please" sends it back under for this long

BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "firefox.exe", "opera.exe", "vivaldi.exe", "arc.exe"}
APPS = {"applicationframehost.exe", "instagram.exe", "tiktok.exe", "youtube.exe"}  # Store apps live in ApplicationFrameHost
# Checked in order: a Shorts page says "#shorts - YouTube".
KINDS = [
    ("Shorts", re.compile(r"(?:^|\W)#?shorts\b", re.I)),
    ("reels", re.compile(r"\breels?\b|\binstagram\b", re.I)),
    ("TikTok", re.compile(r"\btiktok\b", re.I)),
    ("YouTube", re.compile(r"\byoutube\b", re.I)),
]
CLOSE_PLEASE = {"close please", "close pls", "close plz", "closeplease", "please close", "close please worm"}


def classify(title: str, exe: str) -> str | None:
    exe = (exe or "").lower()
    if exe not in BROWSERS and exe not in APPS:
        return None
    if not title or title.strip() == "Jarvis":
        return None
    for label, pattern in KINDS:
        if pattern.search(title):
            return label
    return None


def foreground() -> tuple[str, str] | None:
    """(window title, exe name) of the window in front."""
    if os.name != "nt":
        return None
    from ctypes import wintypes

    import psutil

    u = ctypes.windll.user32
    hwnd = u.GetForegroundWindow()
    if not hwnd:
        return None
    n = u.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    u.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        exe = psutil.Process(pid.value).name()
    except Exception:
        return None
    return buf.value, exe


def in_work_hours(settings: dict[str, Any], now: datetime) -> bool:
    cal = settings.get("calendar", {})
    if now.weekday() not in cal.get("workdays", [0, 1, 2, 3, 4]):
        return False
    hm = now.strftime("%H:%M")
    return cal.get("work_start", "09:30") <= hm < cal.get("work_end", "18:30")


class Wormsign:
    def __init__(self, core: "Core", probe: Callable[[], tuple[str, str] | None] = foreground,
                 clock: Callable[[], float] = time.time) -> None:
        self.core = core
        self.probe = probe
        self.clock = clock
        self._task: asyncio.Task | None = None
        self._reset()
        self.snoozed_until = 0.0
        self.latest: dict[str, Any] = {"active": False, "pending": False}

    def _reset(self) -> None:
        self.seconds = 0
        self.kinds: Counter[str] = Counter()
        self.last_seen: float | None = None
        self.stage = 0  # 0 nothing yet, 1 rumbled, 2 surfaced
        self.surfaced_at = 0  # minutes, at the last surfacing

    def _cfg(self) -> dict[str, Any]:
        return self.core.settings.get()

    def _now(self) -> datetime:
        tz = ZoneInfo(self._cfg()["location"].get("timezone", "Asia/Kolkata"))
        return datetime.fromtimestamp(self.clock(), tz)

    def minutes(self) -> int:
        return self.seconds // 60

    def what(self) -> str:
        return self.kinds.most_common(1)[0][0] if self.kinds else "scrolling"

    def active(self) -> bool:
        return bool(self.latest.get("active"))

    async def tick(self) -> None:
        settings = self._cfg()
        b = settings["behaviour"]
        if not b.get("wormsign", True):
            await self._show(False)
            return
        fg = await asyncio.to_thread(self.probe)
        kind = classify(*fg) if fg else None
        t = self.clock()
        now = self._now()
        if kind and in_work_hours(settings, now):
            self.seconds += TICK
            self.kinds[kind] += TICK
            self.last_seen = t
            day = f"doom:{now:%Y-%m-%d}"
            self.core.store.kv_set(day, int(self.core.store.kv_get(day, 0) or 0) + TICK)
        elif self.last_seen is not None and t - self.last_seen > GAP:
            self._reset()
        on_it = bool(kind) and self.last_seen == t
        m = self.minutes()
        threshold = int(b.get("doomscroll_minutes", 60))
        if not on_it or m < threshold or t < self.snoozed_until:
            await self._show(False)
            return
        if self.stage == 0:
            self.stage = 1
            self.surfaced_at = m
            await self._show(True, line("doom_rumble", settings, m=m, what=self.what()))
        elif m >= self.surfaced_at + (SURFACE_AFTER if self.stage == 1 else SURFACE_EVERY):
            self.stage = 2
            self.surfaced_at = m
            await self._show(True, line("doom_surface", settings, m=m, what=self.what()), surface=True)
        else:
            await self._show(True)

    async def _show(self, active: bool, text: str | None = None, surface: bool = False) -> None:
        core = self.core
        if not active:
            # "pending": the worm rumbled this session and hasn't been sent back
            # yet, so the HUD keeps its "close please" hint while you're in it.
            calm = {"active": False, "pending": self.stage > 0 and self.clock() >= self.snoozed_until}
            if calm != self.latest:
                self.latest = calm
                await core.hub.broadcast({"type": "wormsign", **calm})
                if core.shell:
                    core.shell.insist = False
            return
        new = {
            "active": True, "stage": self.stage, "minutes": self.minutes(), "what": self.what(),
            "text": text or self.latest.get("text") or line("doom_rumble", self._cfg(), m=self.minutes(), what=self.what()),
        }
        changed = new != self.latest
        self.latest = new
        if surface:
            core.store.log_task("wormsign", f"{new['minutes']} min of {new['what']}")
        if changed or surface:
            await core.hub.broadcast({"type": "wormsign", **new, "surface": surface})
        if core.shell:
            # The dock comes back to rumble even if you'd closed it, and stays
            # through fullscreen video: that's the point.
            core.shell.insist = True
            dock = core._dock_position()
            if dock and core.shell.mode != "dock" and core.shell.mode != "full":
                await asyncio.to_thread(core.shell.hide, False, dock)
                await core.hub.broadcast({"type": "window", "mode": core.shell.mode})

    async def close_please(self) -> str:
        settings = self._cfg()
        if not self.active() and self.stage == 0:
            return line("doom_nothing", settings)
        self.snoozed_until = self.clock() + SNOOZE
        self.core.store.log_task("wormsign", "sent back under")
        await self._show(False)
        return line("doom_closed", settings)

    async def run_forever(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("wormsign look failed")
            await asyncio.sleep(TICK)

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self.run_forever())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
