"""The clock: runs the morning brief and the nightly summary once a day, and
meeting prep ten minutes before each meeting (ops/prep.py).

A plain asyncio loop instead of APScheduler: two daily jobs don't need a
library. It ticks every 30 s in the settings timezone and remembers each
job's last-run day in SQLite, so a restart never repeats a job.

If the laptop was asleep or off at the set time, a job still runs when the
core comes back within its grace window (brief: 4 hours; summary: until
midnight). On start-up, a missed summary for yesterday is written quietly
(file only, no push).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any
from zoneinfo import ZoneInfo

from ..config import data_dir

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

TICK_SECONDS = 30


@dataclass(frozen=True)
class Job:
    name: str  # brief | summary
    time_key: str
    enabled_key: str
    grace: timedelta | None  # None = until midnight


JOBS = (
    Job("brief", "morning_brief", "brief_enabled", timedelta(hours=4)),
    Job("summary", "nightly_summary", "summary_enabled", None),
)


def parse_hhmm(value: Any) -> time | None:
    try:
        h, m = str(value).strip().split(":")
        return time(int(h), int(m))
    except (ValueError, AttributeError):
        return None


class DailyRunner:
    def __init__(self, core: "Core") -> None:
        from .prep import MeetingPrep

        self.core = core
        self._task: asyncio.Task | None = None
        self.prep = MeetingPrep(core)

    def now(self) -> datetime:
        tz = self.core.settings.get()["location"].get("timezone", "Asia/Kolkata")
        return datetime.now(ZoneInfo(tz))

    def due(self, job: Job, now: datetime) -> bool:
        behaviour = self.core.settings.get()["behaviour"]
        if not behaviour.get(job.enabled_key, True):
            return False
        at = parse_hhmm(behaviour.get(job.time_key))
        if at is None:
            return False
        start = datetime.combine(now.date(), at, now.tzinfo)
        end = start + job.grace if job.grace else datetime.combine(now.date() + timedelta(days=1), time.min, now.tzinfo)
        end = min(end, datetime.combine(now.date() + timedelta(days=1), time.min, now.tzinfo))
        if not (start <= now < end):
            return False
        return self.core.store.kv_get(f"job:{job.name}") != now.date().isoformat()

    async def tick(self, now: datetime | None = None) -> list[str]:
        now = now or self.now()
        ran = []
        for job in JOBS:
            if self.due(job, now):
                # Mark first: a job that crashes must not retry every 30 s.
                self.core.store.kv_set(f"job:{job.name}", now.date().isoformat())
                ran.append(job.name)
                try:
                    await self.run_job(job.name, day=now.date())
                except Exception:
                    log.exception("daily job %s failed", job.name)
        try:
            ran += [f"prep:{t}" for t in await self.prep.tick(now)]
        except Exception:
            log.exception("meeting prep failed")
        return ran

    async def run_job(self, name: str, day: date | None = None, push: bool = True) -> None:
        """Scheduled run, or the HUD's 'Run now' button: show it, speak it, push it."""
        from .brief import run_brief
        from .summary import run_summary, summary_card

        core = self.core
        if name == "brief":
            brief = await run_brief(core, push=push)
            await core.announce("Morning brief", brief.spoken, brief.card)
            settings = core.settings.get()
            if (core.may_speak("brief") and settings["behaviour"].get("brief_spoken", True)
                    and settings["voice"].get("mode") != "vocal"):  # vocal mode already speaks it
                core.voice.say_now(brief.spoken)
        elif name == "summary":
            summary = await run_summary(core, day or self.now().date(), push=push)
            await core.announce("Day summary", summary.recap, summary_card(summary))
        else:
            raise ValueError(f"unknown job {name}")

    async def catch_up(self, now: datetime | None = None) -> bool:
        """Write yesterday's summary if the laptop was off at summary time."""
        from .summary import run_summary

        now = now or self.now()
        yesterday = now.date() - timedelta(days=1)
        if not self.core.settings.get()["behaviour"].get("summary_enabled", True):
            return False
        last = self.core.store.kv_get("job:summary")
        if last and last >= yesterday.isoformat():
            return False
        if (data_dir() / "daily" / f"{yesterday.isoformat()}.md").exists():
            return False
        if not self.core.store.tasks_for_day(yesterday.isoformat()):
            return False
        await run_summary(self.core, yesterday, push=False)
        return True

    async def run_forever(self) -> None:
        try:
            await self.catch_up()
        except Exception:
            log.exception("summary catch-up failed")
        while True:
            try:
                await self.tick()
            except Exception:
                log.exception("daily tick failed")
            await asyncio.sleep(TICK_SECONDS)

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self.run_forever())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
