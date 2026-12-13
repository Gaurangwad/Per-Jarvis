"""What's viral right now, so the jokes don't sound like 2019.

A starter list of brainrot and weird-internet references ships with Jarvis.
Once a week Jarvis runs two plain web searches ("viral brainrot memes this
week" and the like: nothing about you goes in them), hands the snippets to the
brain, and keeps up to a dozen current references with a one-line meaning
each. The persona prompt may then use one, only when it actually lands.

Crude, sexual and hateful memes are dropped, here and in the prompt.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

REFRESH_EVERY = timedelta(days=7)
RETRY_AFTER = timedelta(days=1)
MAX_MEMES = 12

SEED: list[dict[str, str]] = [
    {"term": "Tung Tung Tung Sahur", "meaning": "Italian-brainrot log creature with a bat; turns up uninvited to wake people"},
    {"term": "Tralalero Tralala", "meaning": "the three-legged shark in Nikes; peak Italian brainrot"},
    {"term": "Ballerina Cappuccina", "meaning": "the ballerina with a cappuccino for a head; caffeine as a personality"},
    {"term": "Bombardiro Crocodilo", "meaning": "a crocodile that is also a bomber plane; chaos arriving from above"},
    {"term": "6 7", "meaning": "\"six seven\" with the hand wobble; a meaningless chant for anything involving 6 or 7"},
    {"term": "aura farming", "meaning": "doing something effortlessly cool on purpose to rack up aura"},
    {"term": "-1000 aura", "meaning": "the reputation hit for doing something cringe"},
    {"term": "just a chill guy", "meaning": "the unbothered dog in a sweater; radically not stressed"},
    {"term": "we're so back / it's so over", "meaning": "the only two moods, swinging hourly"},
    {"term": "crash out", "meaning": "lose it dramatically over something small"},
    {"term": "lock in", "meaning": "go into full focus mode"},
    {"term": "cooked", "meaning": "done for, beyond saving"},
    {"term": "delulu", "meaning": "cheerfully delusional optimism"},
    {"term": "NPC", "meaning": "running on autopilot, saying the default lines"},
    {"term": "touch grass", "meaning": "go outside, log off (Jarvis says touch sand)"},
    {"term": "unc", "meaning": "someone acting old; unc status"},
    {"term": "chopped", "meaning": "looks rough, badly put together"},
    {"term": "yapping", "meaning": "talking a lot about very little"},
]

BLOCK = re.compile(
    r"gyat|huzz|goon|hawk ?tuah|rizzler.*mom|sex|porn|nsfw|nude|slur|nazi|retard|cum\b|thirst trap", re.I
)

PROMPT = """From these search snippets, list the memes, slang and brainrot references that are viral right now (this month), the kind a Gen Z person into weird and brainrot memes would quote.

Rules:
- Up to 12 items. Only things the snippets show are current; skip anything older than a few months unless the snippets say it is having a moment again.
- Skip anything sexual, crude, hateful, about real tragedies, or a slur. Skip brand ads.
- Each: the term as people write it, and a one-line meaning that says how it's used.
- Reply with a JSON array only: [{"term": "...", "meaning": "..."}]

Snippets:
"""


def clean(items: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    if not isinstance(items, list):
        return out
    for it in items:
        if not isinstance(it, dict):
            continue
        term = str(it.get("term", "")).strip()[:60]
        meaning = str(it.get("meaning", "")).strip()[:160]
        if not term or not meaning or BLOCK.search(term + " " + meaning) or term.lower() in seen:
            continue
        seen.add(term.lower())
        out.append({"term": term, "meaning": meaning})
    return out[:MAX_MEMES]


def parse(text: str) -> list[dict[str, str]]:
    m = re.search(r"\[.*\]", text or "", re.S)
    if not m:
        return []
    try:
        return clean(json.loads(m.group(0)))
    except json.JSONDecodeError:
        return []


class Memes:
    def __init__(self, core: "Core") -> None:
        self.core = core
        self._task: asyncio.Task | None = None

    def current(self) -> list[dict[str, str]]:
        fresh = self.core.store.kv_get("memes:list")
        fresh = clean(fresh) if fresh else []
        # Fresh ones first; the starter list fills in.
        terms = {m["term"].lower() for m in fresh}
        return (fresh + [m for m in SEED if m["term"].lower() not in terms])[:20]

    def _due(self) -> float:
        at = self.core.store.kv_get("memes:next")
        if not at:
            return 0
        try:
            return max(0.0, (datetime.fromisoformat(at) - datetime.now(timezone.utc)).total_seconds())
        except ValueError:
            return 0

    async def refresh(self) -> bool:
        from ..tools.web import web_search

        month = datetime.now().strftime("%B %Y")
        snippets: list[str] = []
        for q in ("viral brainrot memes this week", f"trending memes gen z slang {month}"):
            result = await web_search(q, 6)
            for r in result.content.get("results", []):
                snippets.append(f"- {r.get('title', '')}: {r.get('snippet', '')}")
        ok = False
        if snippets:
            text = await self.core.brain.complete(PROMPT + "\n".join(snippets)[:6000])
            items = parse(text or "")
            if len(items) >= 3:
                self.core.store.kv_set("memes:list", items)
                self.core.store.kv_set("memes:at", datetime.now(timezone.utc).isoformat())
                log.info("memes refreshed: %s", ", ".join(m["term"] for m in items))
                ok = True
        nxt = datetime.now(timezone.utc) + (REFRESH_EVERY if ok else RETRY_AFTER)
        self.core.store.kv_set("memes:next", nxt.isoformat())
        return ok

    async def run_forever(self) -> None:
        await asyncio.sleep(90)  # let the morning settle first
        while True:
            wait = self._due()
            if wait:
                await asyncio.sleep(min(wait, 6 * 3600))
                continue
            try:
                await self.refresh()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.info("meme refresh skipped: %s", exc)
                self.core.store.kv_set("memes:next", (datetime.now(timezone.utc) + RETRY_AFTER).isoformat())

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self.run_forever())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()
