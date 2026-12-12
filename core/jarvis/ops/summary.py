"""The nightly summary: the day's task log -> Documents\\Jarvis\\daily\\YYYY-MM-DD.md.

The recap paragraph is written by the brain (Gemini -> Groq -> Ollama) from
sanitised lines only: counts and your own meetings, never email senders,
subjects or text. If no model answers, a plain rule-based recap is used.
The full log table stays in the local file.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from ..brain.router import FALLBACK_ERRORS, build_providers
from ..config import data_dir

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

SKIP = {"nightly summary"}
RECAP_PROMPT = (
    "You write a short end-of-day recap for the user of a personal desktop assistant called Jarvis. "
    "Use only the facts listed. One to three plain sentences (one is enough for a quiet day), "
    "second person, no lists, no greeting, no invented details, no advice, and never repeat a fact."
)


@dataclass
class Summary:
    day: str
    recap: str
    markdown: str
    path: Path
    counts: dict[str, int]
    source: str  # provider name or "rules"


def _load(result: str) -> Any:
    try:
        return json.loads(result)
    except (TypeError, ValueError):
        return result


def _hhmm(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso).strftime("%I:%M %p").lstrip("0").lower()
    except ValueError:
        return iso


def detail(task: str, result: str) -> str:
    """Human detail for the local log table (stays on the laptop)."""
    r = _load(result)
    if task == "meeting booked" and isinstance(r, dict):
        start = r.get("start", "")
        when = datetime.fromisoformat(start).strftime("%a %d %b, ") + _hhmm(start) if start else ""
        return f"{r.get('minutes', '?')} min with {r.get('with', '?')}, {when}".rstrip(", ")
    if task == "email digest" and isinstance(r, dict):
        extra = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in r.items() if k != "unread" and v)
        return f"{r.get('unread', 0)} unread" + (f" ({extra})" if extra else "")
    if task == "email summarised" and isinstance(r, dict):
        return f"from {r.get('from', '?')}"
    return r if isinstance(r, str) else json.dumps(r)


def safe_facts(rows: list[dict[str, str]], usage: dict[str, int]) -> list[str]:
    """Lines that may leave the laptop: counts and your own bookings, no email details."""
    facts: list[str] = []
    counts = Counter(r["task"] for r in rows if r["task"] not in SKIP)
    for r in rows:
        if r["task"] == "meeting booked":
            d = _load(r["result"])
            if isinstance(d, dict):
                start = d.get("start", "")
                facts.append(f"Booked a {d.get('minutes', 30)}-minute meeting with {d.get('with', 'someone')}"
                             + (f" for {datetime.fromisoformat(start).strftime('%A')} at {_hhmm(start)}" if start else ""))
    if counts["email digest"]:
        unread = [(_load(r["result"]) or {}).get("unread", 0) for r in rows if r["task"] == "email digest"]
        facts.append(f"Made {counts['email digest']} email digest(s); the latest covered {unread[-1]} unread")
    if counts["email summarised"]:
        facts.append(f"Summarised {counts['email summarised']} email thread(s)")
    if counts["morning brief"]:
        n = counts["morning brief"]
        facts.append("Gave the morning brief" + (f" ({n} times)" if n > 1 else ""))
    if counts["wake"]:
        facts.append(f"Was woken by double clap {counts['wake']} time(s)")
    answered = sum(usage.values())
    if answered:
        facts.append(f"Answered {answered} question(s)")
    known = {"meeting booked", "email digest", "email summarised", "morning brief", "wake"}
    for task, n in counts.items():
        if task not in known:
            facts.append(f"{task} ×{n}")
    return facts


def rules_recap(facts: list[str]) -> str:
    if not facts:
        return "A quiet day: nothing was logged."
    body = "; ".join(f[0].lower() + f[1:] for f in facts)
    return f"Today Jarvis {body}."


async def model_recap(settings: dict[str, Any], facts: list[str], store: Any,
                      providers_factory: Callable[[dict[str, Any]], list[Any]] = build_providers) -> tuple[str, str] | None:
    if not facts:
        return None
    messages = [
        {"role": "system", "content": RECAP_PROMPT},
        {"role": "user", "content": "Facts from today:\n- " + "\n- ".join(facts)},
    ]
    for provider in providers_factory(settings):
        try:
            resp = await provider.client.chat.completions.create(
                model=provider.model, messages=messages, max_tokens=220, temperature=0.4, stream=False)
            text = (resp.choices[0].message.content or "").strip()
            store.count_request(provider.name)
            if text:
                return text, provider.name
        except FALLBACK_ERRORS as exc:
            log.info("recap via %s failed: %s", provider.name, type(exc).__name__)
        except Exception:
            log.exception("recap via %s failed", provider.name)
    return None


def render(day: date, recap: str, rows: list[dict[str, str]], usage: dict[str, int]) -> str:
    out = [f"# Jarvis daily summary · {day.strftime('%A %d %B %Y')}", "", "## Recap", "", recap, "", "## Log", ""]
    shown = [r for r in rows if r["task"] not in SKIP]
    if shown:
        out += ["| Time | Task | Detail |", "| --- | --- | --- |"]
        for r in shown:
            d = detail(r["task"], r["result"]).replace("|", "/").replace("\n", " ")
            out.append(f"| {_hhmm(r['ts'])} | {r['task']} | {d} |")
    else:
        out.append("Nothing logged today.")
    if usage:
        parts = ", ".join(f"{k} {v}" for k, v in sorted(usage.items()))
        out += ["", f"_Questions answered: {sum(usage.values())} ({parts})_"]
    return "\n".join(out) + "\n"


async def build_summary(core: "Core", day: date, providers_factory=None) -> Summary:
    rows = core.store.tasks_for_day(day.isoformat())
    usage = core.store.usage_for_day(day.isoformat())
    facts = safe_facts(rows, usage)
    got = await model_recap(core.settings.get(), facts, core.store,
                            providers_factory or core.brain.providers_factory)
    recap, source = got if got else (rules_recap(facts), "rules")
    md = render(day, recap, rows, usage)
    path = data_dir() / "daily" / f"{day.isoformat()}.md"
    path.write_text(md, encoding="utf-8")
    counts = dict(Counter(r["task"] for r in rows if r["task"] not in SKIP))
    counts["questions"] = sum(usage.values())
    return Summary(day.isoformat(), recap, md, path, counts, source)


async def run_summary(core: "Core", day: date, *, push: bool) -> Summary:
    summary = await build_summary(core, day)
    note = "not pushed"
    if push:
        result = await core.notifier.push("summary", f"Day summary · {day.strftime('%a %d %b')}\n{summary.recap}")
        note = "pushed via " + ", ".join(result.sent) if result.ok else (result.skipped or "push failed")
    core.store.log_task("nightly summary", f"{summary.path.name}, {note}")
    return summary


def summary_card(summary: Summary) -> dict[str, Any]:
    label = date.fromisoformat(summary.day).strftime("%a %d %b")
    return {"kind": "summary", "data": {"day": summary.day, "label": label, "recap": summary.recap, "counts": summary.counts,
                                         "file": str(summary.path), "source": summary.source}}
