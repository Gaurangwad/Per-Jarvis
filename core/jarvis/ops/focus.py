"""Focus mode: "focus for 45 minutes" mutes Jarvis's interruptions until time's up.

While focus is on:
- phone pushes are held back (Notifier asks `active()` before sending)
- Jarvis doesn't speak up on its own (morning brief, cricket, meeting prep)
- live cricket keeps the score quietly, without the worm or a spoken line
- the HUD runs a slow sandstorm with the time left

Meeting prep still comes through by default (behaviour.focus_allow_prep): a
meeting in ten minutes is the one thing worth breaking focus for.

The end time lives in SQLite, so a restart mid-focus picks the timer back up.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

KEY = "focus:until"
MIN_MINUTES, MAX_MINUTES = 1, 240

_UNITS = r"(?:h|hr|hrs|hour|hours|m|min|mins|minute|minutes)"
_START = re.compile(
    r"^(?:(?:i need to|i want to|let me|help me|time to|lets) )?"
    r"(?:start |begin |enter |turn on )?(?:a |the )?"
    r"(?:focus|deep work)(?: mode| session| time)?(?: on)?"
    r"(?: (?:for )?(?P<dur>.+))?$"
)
_STOP = {
    "stop focus", "end focus", "cancel focus", "focus off", "turn off focus", "exit focus",
    "stop focus mode", "end focus mode", "exit focus mode", "focus mode off", "cancel focus mode",
    "im done focusing", "done focusing", "stop the focus", "end the focus session", "stop focusing",
}
_STATUS = {"how long left", "how much time is left", "how much focus time is left", "focus status", "time left"}


@dataclass(frozen=True)
class FocusIntent:
    kind: str  # start | stop | status
    minutes: int | None = None


def parse_minutes(text: str) -> int | None:
    """'45 minutes', 'an hour', 'half an hour', '1.5 hours', '1 hour 30 minutes', '25'."""
    t = text.strip().removeprefix("for ").strip()
    if t in {"an hour", "a hour", "one hour", "1 hour", "hour"}:
        return 60
    if t in {"half an hour", "half hour", "30"}:
        return 30
    if t in {"an hour and a half", "hour and a half", "one and a half hours"}:
        return 90
    total = 0.0
    found = False
    for num, unit in re.findall(rf"(\d+(?:\.\d+)?)\s*({_UNITS})\b", t):
        total += float(num) * (60 if unit.startswith("h") else 1)
        found = True
    if not found:
        m = re.fullmatch(r"(\d+)", t)
        if not m:
            return None
        total = float(m.group(1))
    minutes = round(total)
    return minutes if MIN_MINUTES <= minutes <= MAX_MINUTES else None


def match_focus(t: str) -> FocusIntent | None:
    """`t` is normalised text (commands._norm): lower case, no punctuation."""
    if t in _STOP:
        return FocusIntent("stop")
    if t in _STATUS:
        return FocusIntent("status")
    m = _START.match(t)
    if not m:
        return None
    dur = m.group("dur")
    if not dur:
        return FocusIntent("start", None)  # the default length from settings
    minutes = parse_minutes(dur)
    return FocusIntent("start", minutes) if minutes else None


def _clock(dt: datetime) -> str:
    return dt.strftime("%I:%M %p").lstrip("0")


class Focus:
    def __init__(self, core: "Core") -> None:
        self.core = core
        self._timer: asyncio.Task | None = None

    def now(self) -> datetime:
        return self.core.daily.now()

    def until(self) -> datetime | None:
        raw = self.core.store.kv_get(KEY)
        if not raw:
            return None
        try:
            at = datetime.fromisoformat(raw)
        except ValueError:
            return None
        return at if at > self.now() else None

    def active(self) -> bool:
        return self.until() is not None

    def state(self) -> dict[str, Any]:
        at = self.until()
        return {"until": at.isoformat() if at else None, "minutes": self.core.store.kv_get("focus:minutes")}

    async def _broadcast(self) -> None:
        await self.core.hub.broadcast({"type": "focus", **self.state()})

    async def start(self, minutes: int | None = None) -> str:
        if minutes is None:
            minutes = int(self.core.settings.get()["behaviour"].get("focus_minutes", 45))
        minutes = max(MIN_MINUTES, min(MAX_MINUTES, minutes))
        at = self.now() + timedelta(minutes=minutes)
        self.core.store.kv_set(KEY, at.isoformat())
        self.core.store.kv_set("focus:minutes", minutes)
        self.core.store.log_task("focus", f"{minutes} min")
        self._arm(at)
        await self._broadcast()
        length = f"{minutes} minutes" if minutes % 60 else f"{minutes // 60} hour{'s' if minutes > 60 else ''}"
        return f"Focus on for {length}. Alerts are muted until {_clock(at)}."

    async def stop(self) -> str:
        at = self.until()
        self.core.store.kv_set(KEY, "")
        if self._timer:
            self._timer.cancel()
            self._timer = None
        await self._broadcast()
        if not at:
            return "Focus wasn't on."
        left = max(1, round((at - self.now()).total_seconds() / 60))
        return f"Focus off, {left} minute{'s' if left != 1 else ''} early. Alerts are back on."

    def status(self) -> str:
        at = self.until()
        if not at:
            return "Focus isn't on. Say \"focus for 45 minutes\" to start."
        left = max(1, round((at - self.now()).total_seconds() / 60))
        return f"{left} minute{'s' if left != 1 else ''} left. The storm clears at {_clock(at)}."

    def _arm(self, at: datetime) -> None:
        if self._timer:
            self._timer.cancel()
        self._timer = asyncio.get_running_loop().create_task(self._wait(at))

    async def _wait(self, at: datetime) -> None:
        await asyncio.sleep(max(0.0, (at - self.now()).total_seconds()))
        self._timer = None
        if self.core.store.kv_get(KEY) != at.isoformat():
            return  # stopped or restarted meanwhile
        self.core.store.kv_set(KEY, "")
        await self._broadcast()
        line = "Time's up. The storm has cleared."
        await self.core.hub.broadcast({"type": "toast", "message": "Focus done. Alerts are back on.", "level": "success"})
        if self.core.voice:
            self.core.voice.say_now(line)
        log.info("focus ended")

    def resume(self) -> None:
        """On start-up: pick a running focus timer back up."""
        at = self.until()
        if at:
            self._arm(at)
