"""Find shared free slots inside working hours. Pure functions, easy to test."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any, Iterable

Interval = tuple[datetime, datetime]


def _hm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def search_window(when: str, now: datetime) -> Interval:
    """'today' | 'tomorrow' | 'this_week' | 'next_week' | 'YYYY-MM-DD' -> [start, end) in now's timezone."""
    tz = now.tzinfo
    day0 = datetime.combine(now.date(), time.min, tz)
    w = (when or "this_week").strip().lower().replace(" ", "_")
    if w == "today":
        return now, day0 + timedelta(days=1)
    if w == "tomorrow":
        return day0 + timedelta(days=1), day0 + timedelta(days=2)
    if w == "next_week":
        monday = day0 + timedelta(days=7 - now.weekday())
        return monday, monday + timedelta(days=7)
    if w in ("this_week", "week"):
        end = day0 + timedelta(days=7 - now.weekday())  # through Sunday
        if (end - now) < timedelta(days=1):  # it's late Sunday: look at next week instead
            end += timedelta(days=7)
        return now, end
    try:
        d = date.fromisoformat(w)
    except ValueError:
        return now, day0 + timedelta(days=7)
    start = datetime.combine(d, time.min, tz)
    return max(start, now), start + timedelta(days=1)


def merge(busy: Iterable[Interval]) -> list[Interval]:
    out: list[Interval] = []
    for s, e in sorted(busy):
        if out and s <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return out


def free_slots(
    busy: Iterable[Interval],
    window: Interval,
    minutes: int,
    cal: dict[str, Any],
    limit: int = 3,
    step_minutes: int = 30,
) -> list[Interval]:
    """First `limit` slots of `minutes` that avoid all busy blocks, within working hours.

    Starts are aligned to `step_minutes` and spread out: at most one slot per
    half-day, so three options aren't 10:00, 10:30 and 11:00 on the same morning.
    """
    start, end = window
    tz = start.tzinfo
    work_start, work_end = _hm(cal.get("work_start", "09:30")), _hm(cal.get("work_end", "18:30"))
    workdays = set(cal.get("workdays", [0, 1, 2, 3, 4]))
    blocks = merge(busy)
    length = timedelta(minutes=minutes)
    step = timedelta(minutes=step_minutes)
    out: list[Interval] = []
    used_halves: set[tuple[date, bool]] = set()

    day = start.date()
    while day < end.date() + timedelta(days=1) and len(out) < limit:
        if day.weekday() in workdays:
            ws = datetime.combine(day, work_start, tz)
            we = datetime.combine(day, work_end, tz)
            t = max(ws, start)
            # align to the step grid
            offset = (t - ws) % step
            if offset:
                t += step - offset
            while t + length <= min(we, end) and len(out) < limit:
                slot = (t, t + length)
                half = (day, t.hour >= 13)
                if half not in used_halves and not any(s < slot[1] and slot[0] < e for s, e in blocks):
                    out.append(slot)
                    used_halves.add(half)
                    t = datetime.combine(day, time(13, 0), tz) if t.hour < 13 else we
                    continue
                t += step
        day += timedelta(days=1)
    return out


def parse_busy(items: list[dict[str, str]]) -> list[Interval]:
    return [(datetime.fromisoformat(b["start"].replace("Z", "+00:00")),
             datetime.fromisoformat(b["end"].replace("Z", "+00:00"))) for b in items]
