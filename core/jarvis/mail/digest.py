"""Email digest: group unread mail into needs-reply / FYI / promotions, one line each.

Privacy: on Gemini's free tier Google may use prompts to improve its products,
so mail is never handed to the cloud brain by default. Grouping starts from
Gmail's own labels and simple rules (works with no model at all); when the
local Ollama model is running it rewrites the one-liners and fixes the groups.
Setting mail.summarizer = "gemini" opts in to Gemini for speed.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import openai

from ..brain.router import BASE_URLS, KEY_NAMES
from ..secrets import get_secret

log = logging.getLogger(__name__)

GROUP_TITLES = {"needs_reply": "Needs a reply", "fyi": "FYI", "promotions": "Promotions"}
_BOT = re.compile(r"(no-?reply|do-?not-?reply|notifications?|mailer|newsletter|updates?|alerts?|info|news|support)@", re.I)
_ASK = re.compile(
    r"\?|\b(can you|could you|would you|please|let me know|thoughts|confirm|rsvp|deadline|by (mon|tues|wednes|thurs|fri|satur|sun)day|asap|urgent|review|approve|sign)\b",
    re.I,
)


def classify(msg: dict[str, Any]) -> str:
    labels = set(msg.get("labels", []))
    if labels & {"CATEGORY_PROMOTIONS", "CATEGORY_SOCIAL"}:
        return "promotions"
    automated = bool(_BOT.search(msg.get("from_email", ""))) or msg.get("unsubscribe")
    if automated:
        return "promotions" if msg.get("unsubscribe") and "CATEGORY_UPDATES" not in labels else "fyi"
    if labels & {"CATEGORY_UPDATES", "CATEGORY_FORUMS"}:
        return "fyi"
    text = f"{msg.get('subject', '')} {msg.get('snippet', '')}"
    return "needs_reply" if _ASK.search(text) else "fyi"


def heuristic_line(msg: dict[str, Any]) -> str:
    subject = re.sub(r"^((re|fwd?|fw):\s*)+", "", msg.get("subject", ""), flags=re.I).strip() or "(no subject)"
    return f"{msg.get('from_name') or msg.get('from_email')}: {subject}"


def _ollama_up() -> bool:
    """Quick check: on Windows a refused localhost connection takes ~2 s to fail."""
    import socket

    try:
        with socket.create_connection(("127.0.0.1", 11434), timeout=0.3):
            return True
    except OSError:
        return False


def _client(settings: dict[str, Any]) -> tuple[Any, str] | None:
    mode = settings.get("mail", {}).get("summarizer", "local")
    brain = settings["brain"]
    if mode == "gemini":
        key = get_secret(KEY_NAMES["gemini"])
        if key:
            return openai.AsyncOpenAI(base_url=BASE_URLS["gemini"], api_key=key, max_retries=0,
                                      timeout=openai.Timeout(60.0, connect=3.0)), brain["gemini_model"]
    if not _ollama_up():
        return None
    return openai.AsyncOpenAI(base_url=BASE_URLS["ollama"], api_key="ollama", max_retries=0,
                              timeout=openai.Timeout(90.0, connect=2.0)), brain["ollama_model"]


async def refine(messages: list[dict[str, Any]], settings: dict[str, Any]) -> dict[int, tuple[str, str]] | None:
    """Ask the (local by default) model for groups and one-liners. None if unavailable."""
    if not messages:
        return {}
    picked = _client(settings)
    if picked is None:
        return None
    client, model = picked
    items = [{"i": i, "from": m["from_name"], "subject": m["subject"], "snippet": m["snippet"][:240]}
             for i, m in enumerate(messages)]
    prompt = (
        "Group these unread emails. For each, choose group needs_reply (a person expects an answer or action "
        "from me), fyi, or promotions (marketing, newsletters, social). Write one line under 90 characters: "
        "sender first name, then what they want or say. Reply with JSON only: "
        '{"items":[{"i":0,"group":"fyi","line":"..."}]}\n\n' + json.dumps(items, ensure_ascii=False)
    )
    try:
        r = await client.chat.completions.create(
            model=model, messages=[{"role": "user", "content": prompt}],
            response_format={"type": "json_object"}, temperature=0.2,
        )
        data = json.loads(r.choices[0].message.content or "{}")
    except Exception as exc:
        log.info("mail model unavailable (%s); using heuristics", type(exc).__name__)
        return None
    out = {}
    for it in data.get("items", []):
        try:
            i, group, line = int(it["i"]), str(it["group"]), str(it["line"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= i < len(messages) and group in GROUP_TITLES and line:
            out[i] = (group, line[:140])
    return out


async def build_digest(messages: list[dict[str, Any]], settings: dict[str, Any]) -> dict[str, Any]:
    refined = await refine(messages, settings) or {}
    groups: dict[str, list[dict[str, str]]] = {g: [] for g in GROUP_TITLES}
    for i, m in enumerate(messages):
        group, line = refined.get(i) or (classify(m), heuristic_line(m))
        groups[group].append({"line": line, "from": m["from_name"], "subject": m["subject"], "id": m["id"]})
    return {
        "total": len(messages),
        "groups": groups,
        "summarizer": ("model" if refined else "rules"),
        "hours": settings.get("mail", {}).get("hours", 24),
    }


def digest_text(d: dict[str, Any], vocal: bool) -> str:
    g = d["groups"]
    if d["total"] == 0:
        return f"No unread mail in the last {d['hours']} hours. Inbox zero, or near enough."
    counts = {k: len(v) for k, v in g.items()}
    if vocal:
        parts = [f"You have {d['total']} unread."]
        if counts["needs_reply"]:
            who = ", ".join(x["line"].split(":")[0] for x in g["needs_reply"][:3])
            parts.append(f"{counts['needs_reply']} need a reply, from {who}.")
        rest = [f"{counts['fyi']} FYI" if counts["fyi"] else "", f"{counts['promotions']} promotions" if counts["promotions"] else ""]
        rest = [r for r in rest if r]
        if rest:
            parts.append(" and ".join(rest) + ".")
        return " ".join(parts)
    lines = [f"**{d['total']} unread** in the last {d['hours']} h:"]
    for key, title in GROUP_TITLES.items():
        if g[key]:
            lines.append(f"\n**{title} ({len(g[key])})**")
            lines += [f"- {x['line']}" for x in g[key][:8]]
            if len(g[key]) > 8:
                lines.append(f"- …and {len(g[key]) - 8} more")
    return "\n".join(lines)


async def summarise_thread(meta: dict[str, Any], settings: dict[str, Any], vocal: bool) -> str:
    latest = (meta.get("thread") or [{}])[-1].get("text", "") or meta.get("snippet", "")
    conversation = "\n\n---\n\n".join(f"From {t['from']}:\n{t['text'][:1500]}" for t in meta.get("thread", [])[-4:])
    picked = _client(settings)
    if picked:
        client, model = picked
        length = "2-3 short spoken sentences, no markdown" if vocal else "3-5 sentences; end with what they need from me, if anything"
        try:
            r = await client.chat.completions.create(
                model=model, temperature=0.2,
                messages=[{"role": "user", "content": f"Summarise this email thread in {length}.\n\n{conversation}"}],
            )
            text = (r.choices[0].message.content or "").strip()
            if text:
                return text
        except Exception as exc:
            log.info("mail model unavailable (%s); showing the text", type(exc).__name__)
    clean = re.sub(r"\s+", " ", latest).strip()
    excerpt = clean[:300 if vocal else 700] + ("…" if len(clean) > (300 if vocal else 700) else "")
    note = "" if vocal else "\n\n_(Start Ollama for a proper summary; this is the start of the email.)_"
    return f"{meta['from_name']} wrote about “{meta['subject']}”: {excerpt}{note}"
