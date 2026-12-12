"""Live cricket for one team (India by default), from ESPN's public scoreboard.

The data is ESPN's own site JSON: free and keyless, but unofficial, so every
field is read defensively and a bad poll is simply skipped. Nothing about you
is sent: the requests are the same ones the ESPN scores page makes.

The rhythm:
- every 10 minutes, look at the cricket header for a match of the team
- a match today that hasn't started: check every 2 minutes
- live: read the match summary (scores, the batting card) every minute

From one poll to the next it notices:
- a wicket (either side)
- the star batter (Kohli by default) walking in, and reaching 50 or 100
- the result

The first look at a match only sets the baseline, so a restart mid-match never
replays old wickets. The HUD gets the score on every change ({"type": "cricket"})
and each moment as {"type": "cricket.event"}: the worm surfaces, and Jarvis says
it out loud unless focus mode is on (then the score just updates quietly).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

import httpx

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

HEADER_URL = "https://site.web.api.espn.com/apis/v2/scoreboard/header"
SUMMARY_URL = "https://site.web.api.espn.com/apis/site/v2/sports/cricket/{league}/summary"
IDLE_EVERY, PRE_EVERY, LIVE_EVERY = 600, 120, 60
HEADERS = {"User-Agent": "Mozilla/5.0 (Jarvis desktop)", "Accept": "application/json"}


# ---- reading ESPN's JSON ---------------------------------------------------------------
def find_match(header: dict[str, Any], team: str, now: datetime) -> dict[str, Any] | None:
    """The team's match worth watching: live first, then one starting within 12 hours,
    then one that finished in the last 12 hours."""
    best: tuple[int, dict[str, Any]] | None = None
    for sport in header.get("sports", []):
        for league in sport.get("leagues", []):
            for e in league.get("events", []):
                comps = e.get("competitors", [])
                if not any(c.get("displayName") == team and c.get("isNational", True) for c in comps):
                    continue
                state = e.get("status") or (e.get("fullStatus") or {}).get("type", {}).get("state")
                start = _when(e.get("date"))
                if state == "in":
                    rank = 0
                elif state == "pre" and start and start - now < timedelta(hours=12):
                    rank = 1
                elif state == "post" and start and now - start < timedelta(hours=36):
                    rank = 2  # a Test or a long ODI day: the start can be well over 12 h back
                else:
                    continue
                m = {
                    "id": str(e.get("id")),
                    "league": str(league.get("id") or ""),
                    "title": e.get("title") or e.get("shortName") or "",
                    "state": state,
                    "status": _status(e.get("fullStatus") or {}),
                    "start": e.get("date"),
                    "teams": [
                        {"name": c.get("displayName", ""), "abbr": c.get("abbreviation", ""), "score": c.get("score") or ""}
                        for c in comps
                    ],
                }
                if best is None or rank < best[0]:
                    best = (rank, m)
    return best[1] if best else None


def _when(raw: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return None


def _status(status: dict[str, Any]) -> str:
    kind = status.get("type") or {}
    return status.get("summary") or status.get("longSummary") or kind.get("detail") or kind.get("description") or ""


@dataclass
class Snapshot:
    id: str
    title: str
    state: str
    status: str
    teams: list[dict[str, Any]]
    batting: str | None = None  # team name now batting
    innings: int | None = None  # current innings number
    wickets: int = 0
    score: str = ""  # current innings, "187/3 (32.4 ov)"
    at_crease: list[dict[str, Any]] = field(default_factory=list)
    dismissed: dict[str, int] = field(default_factory=dict)  # name -> runs, this innings
    star: dict[str, Any] | None = None  # {"runs", "balls", "out": bool} in this innings

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "state": self.state,
            "status": self.status,
            "teams": self.teams,
            "batters": self.at_crease,
        }


def _int(v: Any) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def parse_summary(data: dict[str, Any], match: dict[str, Any], star: str) -> Snapshot:
    comp = (data.get("header", {}).get("competitions") or [{}])[0]
    status = comp.get("status") or {}
    snap = Snapshot(
        id=match["id"],
        title=match.get("title") or comp.get("description", ""),
        state=(status.get("type") or {}).get("state") or match.get("state", ""),
        status=_status(status) or match.get("status", ""),
        teams=[],
    )
    for c in comp.get("competitors", []):
        name = (c.get("team") or {}).get("displayName", "")
        current = next((l for l in c.get("linescores", []) if l.get("isCurrent")), None)
        batting = bool(current and current.get("isBatting"))
        snap.teams.append({
            "name": name,
            "abbr": (c.get("team") or {}).get("abbreviation", ""),
            "score": c.get("score") or "",
            "batting": batting,
        })
        if batting:
            snap.batting = name
            snap.innings = _int(current.get("period"))
            snap.wickets = _int(current.get("wickets"))
            snap.score = current.get("score") or ""
    for card in data.get("matchcards", []):
        if card.get("headline") != "Batting" or card.get("teamName") != snap.batting:
            continue
        for row in card.get("playerDetails", []):
            name = row.get("playerName", "")
            how = (row.get("dismissal") or "").strip().lower()
            runs, balls = _int(row.get("runs")), _int(row.get("ballsFaced"))
            if how == "not out":
                snap.at_crease.append({"name": name, "runs": runs, "balls": balls})
            elif how:
                snap.dismissed[name] = runs
            if star and star.lower() in name.lower() and how:
                snap.star = {"name": name, "runs": runs, "balls": balls, "out": how != "not out"}
    return snap


# ---- what changed --------------------------------------------------------------------
def _surname(name: str) -> str:
    return name.split()[-1] if name else name


def _abbr(snap: Snapshot, team: str | None) -> str:
    return next((t["abbr"] for t in snap.teams if t["name"] == team), team or "")


def events(prev: Snapshot | None, cur: Snapshot, team: str, star: str) -> list[dict[str, str]]:
    """The moments between two polls of the same match."""
    if prev is None or prev.id != cur.id:
        return []
    out: list[dict[str, str]] = []
    same_innings = prev.innings == cur.innings and prev.batting == cur.batting
    where = f"{_abbr(cur, cur.batting)} {cur.score}".strip()

    if same_innings and cur.wickets > prev.wickets:
        gone = [n for n in cur.dismissed if n not in prev.dismissed]
        who = ", ".join(f"{_surname(n)} for {cur.dismissed[n]}" for n in gone)
        if cur.batting == team:
            text = f"{team} lose {who or 'a wicket'}. {where}."
        else:
            text = f"Wicket! {who + ' gone' if who else 'Another one'}. {where}."
        out.append({"kind": "wicket", "text": text})

    if cur.batting == team and cur.star and not cur.star["out"]:
        before = prev.star if same_innings else None
        s = _surname(cur.star["name"]) or star
        if before is None:
            out.append({"kind": "star_in", "text": f"{s} walks in. {where}."})
        runs, was = cur.star["runs"], (before or {}).get("runs", 0)
        if runs >= 100 > was:
            out.append({"kind": "star_100", "text": f"A hundred for {s}! {runs} off {cur.star['balls']}. {where}."})
        elif runs >= 50 > was:
            out.append({"kind": "star_50", "text": f"Fifty for {s}. {runs} off {cur.star['balls']}. {where}."})

    if prev.state == "in" and cur.state == "post" and cur.status:
        out.append({"kind": "result", "text": f"{cur.status}."})
    return out


# ---- the watcher ---------------------------------------------------------------------
class CricketWatcher:
    def __init__(self, core: "Core", transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.core = core
        self.transport = transport
        self.latest: dict[str, Any] | None = None  # what the HUD shows
        self._snap: Snapshot | None = None
        self._task: asyncio.Task | None = None

    def _cfg(self) -> dict[str, Any]:
        return self.core.settings.get().get("cricket", {})

    async def _get(self, url: str, **params: Any) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=15, headers=HEADERS, transport=self.transport) as client:
            r = await client.get(url, params=params)
            r.raise_for_status()
            return r.json()

    async def poll(self, now: datetime | None = None) -> int:
        """One look. Returns the seconds to wait before the next."""
        cfg = self._cfg()
        if not cfg.get("enabled", True):
            await self._show(None)
            return IDLE_EVERY
        team, star = cfg.get("team", "India"), cfg.get("star", "Kohli")
        now = now or datetime.now(timezone.utc)
        header = await self._get(HEADER_URL, sport="cricket", lang="en", region="in")
        match = find_match(header, team, now)
        if not match:
            self._snap = None
            await self._show(None)
            return IDLE_EVERY
        if match["state"] == "pre":
            await self._show({k: match[k] for k in ("id", "title", "state", "status", "teams", "start")})
            return PRE_EVERY
        if match["state"] == "post" and not (self._snap and self._snap.id == match["id"] and self._snap.state == "in"):
            # Finished before we were watching: show the result, no moments.
            await self._show({k: match[k] for k in ("id", "title", "state", "status", "teams", "start")})
            return IDLE_EVERY
        data = await self._get(SUMMARY_URL.format(league=match["league"]), event=match["id"])
        snap = parse_summary(data, match, star)
        moments = events(self._snap, snap, team, star)
        self._snap = snap
        await self._show({**snap.public(), "start": match.get("start")})
        for m in moments:
            await self._moment(m, snap)
        return LIVE_EVERY if snap.state == "in" else IDLE_EVERY

    async def _show(self, match: dict[str, Any] | None) -> None:
        if match != self.latest:
            self.latest = match
            await self.core.hub.broadcast({"type": "cricket", "match": match})

    async def _moment(self, m: dict[str, str], snap: Snapshot) -> None:
        core = self.core
        core.store.log_task("cricket", m["text"])
        if core.focus.active():
            return  # the score updates; the moment waits for you in the scoreboard
        await core.hub.broadcast({"type": "cricket.event", "kind": m["kind"], "text": m["text"], "match": snap.id})
        if self._cfg().get("spoken", True) and core.may_speak("cricket") and not (core.voice and core.voice.busy):
            core.voice.say_now(m["text"])
        if m["kind"] != "wicket" or snap.batting != self._cfg().get("team", "India"):
            await core.notifier.push("cricket", m["text"])

    async def run_forever(self) -> None:
        while True:
            try:
                wait = await self.poll()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # offline, ESPN changed its JSON: try again later
                log.info("cricket poll skipped: %s", exc)
                wait = PRE_EVERY
            await asyncio.sleep(wait)

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self.run_forever())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
