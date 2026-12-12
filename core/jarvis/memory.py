"""Things you ask Jarvis to remember, kept in the local SQLite file (Documents\\Jarvis).

Nothing is synced anywhere. When you ask a question, only the notes that share
words with it are put in front of the cloud model (see `relevant`), so a
question about the weather doesn't carry your passport date along with it.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any

from .tools import Tool, ToolResult

if TYPE_CHECKING:
    from .server import Core

STOP = set(
    "a an and are as at be but by can did do does for from had has have how i i'm in is it its "
    "me my of on or our so that the their them then there this to was we were what when where "
    "which who why will with you your about remember recall note please jarvis tell know"
    .split()
)


def _words(text: str) -> set[str]:
    out = set()
    for w in re.findall(r"[a-z0-9']+", text.lower()):
        w = w.strip("'")
        if len(w) < 3 or w in STOP:
            continue
        out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)  # passports -> passport
    return out


def relevant(memories: list[dict[str, Any]], question: str, limit: int = 6) -> list[str]:
    """Notes that share at least one meaningful word with the question, best first."""
    q = _words(question)
    if not q:
        return []
    scored = [(len(q & _words(m["text"])), m) for m in memories]
    scored = [(s, m) for s, m in scored if s > 0]
    scored.sort(key=lambda sm: (-sm[0], -sm[1]["id"]))
    return [f"{m['text']} (noted {m['ts'][:10]})" for _, m in scored[:limit]]


def memory_tools(core: "Core") -> list[Tool]:
    async def changed() -> None:
        await core.hub.broadcast({"type": "memories", "items": core.store.memories()})

    async def remember(text: str) -> ToolResult:
        text = (text or "").strip()
        if not text:
            return ToolResult({"error": "Nothing to remember."})
        mid = core.store.add_memory(text)
        await changed()
        return ToolResult({"saved": text, "id": mid, "where": "this laptop only"})

    async def recall(query: str = "") -> ToolResult:
        items = core.store.memories()
        hits = relevant(items, query, limit=20) if query.strip() else [
            f"{m['text']} (noted {m['ts'][:10]})" for m in items[:40]
        ]
        return ToolResult({"memories": hits} if hits else {"memories": [], "note": "Nothing saved about that."})

    async def forget(query: str) -> ToolResult:
        items = core.store.memories()
        q = _words(query)
        best = max(items, key=lambda m: len(q & _words(m["text"])), default=None)
        if not best or not q & _words(best["text"]):
            return ToolResult({"error": "No saved note matches that."})
        core.store.delete_memory(best["id"])
        await changed()
        return ToolResult({"forgotten": best["text"]})

    return [
        Tool(
            "remember",
            "Save a fact the user asks you to remember (dates, preferences, where things are). "
            "Store it as one short, self-contained sentence in the third person about the user, "
            "e.g. 'Passport expires in May 2027.' Only when the user asks you to remember something.",
            {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]},
            remember,
        ),
        Tool(
            "recall",
            "Look up facts the user asked you to remember. Use when they ask about something they "
            "may have told you before. Empty query lists everything.",
            {"type": "object", "properties": {"query": {"type": "string"}}},
            recall,
        ),
        Tool(
            "forget",
            "Delete one saved fact when the user asks you to forget it.",
            {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]},
            forget,
        ),
    ]
