"""'Brief me' and 'summarise my day', matched on the laptop before the brain."""

from __future__ import annotations

import re

_LEAD = r"^\s*(?:(?:hey\s+)?jarvis[,\s]+)?(?:please\s+)?"
BRIEF = re.compile(
    _LEAD + r"(?:brief me|(?:give me |read me |run |do |what'?s )?(?:my |the |today'?s )?(?:morning |daily )?brief(?:ing)?)"
    r"(?:\s+(?:now|please|for today))?\s*[.!?]*\s*$",
    re.I,
)
SUMMARY = re.compile(
    _LEAD + r"(?:(?:summari[sz]e|recap|wrap up)\s+(?:my |the |to)?\s*day|(?:write |give me |show )?(?:my |the |today'?s )?(?:daily|day|nightly) summary)"
    r"(?:\s+(?:now|please|so far))?\s*[.!?]*\s*$",
    re.I,
)


def match_ops(text: str) -> str | None:
    if BRIEF.match(text):
        return "brief"
    if SUMMARY.match(text):
        return "summary"
    return None
