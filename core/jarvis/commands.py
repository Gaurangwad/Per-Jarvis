"""Local commands handled without a model call ("vocal", "text mode", accents...)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

ACCENTS = {
    "british": ("british", "bm_george"),
    "english": ("british", "bm_george"),
    "american": ("american", "am_michael"),
    "indian": ("indian", "en-IN-PrabhatNeural"),
    "india": ("indian", "en-IN-PrabhatNeural"),
    "chinese": ("chinese", "en-HK-SamNeural"),
    "hong kong": ("chinese", "en-HK-SamNeural"),
}


@dataclass
class CommandResult:
    reply: str
    patch: dict[str, Any] | None = None
    clear_history: bool = False


MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


def _norm(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"^(hey\s+)?jarvis[,!.\s]*", "", text)
    return re.sub(r"[^\w\s]", "", text).strip()


def match_command(text: str) -> CommandResult | None:
    t = _norm(text)
    if t in {"vocal", "voice on", "voice mode", "voice mode on"}:
        return CommandResult("Voice mode on. I'll speak my answers.", {"voice": {"mode": "vocal"}})
    if t in {"text mode", "voice off", "voice mode off", "silent", "quiet"}:
        return CommandResult("Text mode. I'll keep quiet.", {"voice": {"mode": "text"}})
    if t in {"wit on", "be witty"}:
        return CommandResult("Wit on. I'll keep it to the moments that can take it.", {"persona": {"wit": True}})
    if t in {"wit off", "be serious", "no jokes"}:
        return CommandResult("Understood. Plain and brief.", {"persona": {"wit": False}})
    if t in {"gen z mode", "genz mode", "be gen z", "be genz", "talk gen z", "talk genz", "gen z on", "genz on",
             "talk like gen z", "talk like a gen z", "gen z voice"}:
        return CommandResult("Bet. Gen Z mode on, no cap. Still giving you real answers though.",
                             {"persona": {"wit": True, "tone": "genz"}})
    if t in {"british mode", "be british", "talk normal", "talk normally", "gen z off", "genz off",
             "british wit", "back to british"}:
        return CommandResult("Very good. Back to the British register.", {"persona": {"wit": True, "tone": "british"}})
    if t in {"be sarcastic", "more sarcasm", "sarcasm on", "roast me"}:
        return CommandResult(
            "Very well. I'll be insufferable, but only about things that don't matter.",
            {"persona": {"wit": True, "sarcasm": "often"}},
        )
    if t in {"less sarcasm", "tone it down"}:
        return CommandResult("Noted. Sarcasm on special occasions only.", {"persona": {"sarcasm": "sometimes"}})
    if t in {"no sarcasm", "sarcasm off", "stop being sarcastic"}:
        return CommandResult("Sarcasm off. Wit stays, minus the edge.", {"persona": {"sarcasm": "off"}})
    m = re.match(r"my birthday is (?:on )?(?:the )?(\d{1,2})(?:st|nd|rd|th)? (?:of )?([a-z]+)$", t) or \
        re.match(r"my birthday is (?:on )?([a-z]+) (\d{1,2})(?:st|nd|rd|th)?$", t)
    if m:
        a, b = m.groups()
        day, month = (a, b) if a.isdigit() else (b, a)
        mm = MONTHS.get(month[:3])
        if mm and 1 <= int(day) <= 31:
            return CommandResult(
                f"Noted: {int(day)} {month.capitalize()}. Expect the dunes to dress up.",
                {"persona": {"birthday": f"{mm:02d}-{int(day):02d}"}},
            )
    if t in {"clear history", "new chat", "forget this conversation", "start over"}:
        return CommandResult("Fresh start. Conversation cleared.", clear_history=True)
    m = re.match(r"(?:switch|change) (?:to )?(?:an? )?([a-z ]+?) accent$", t)
    if m:
        key = m.group(1).strip()
        if key in ACCENTS:
            accent, voice = ACCENTS[key]
            return CommandResult(
                f"Switched to the {accent} accent.", {"voice": {"accent": accent, "voice": voice}}
            )
        return CommandResult("I can do British, American, Indian or Chinese-accented English.")
    return None
