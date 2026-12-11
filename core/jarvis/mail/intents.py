"""Requests handled on the laptop without the cloud brain: mail (privacy) and
booking replies (so only the user, never a model, can confirm a booking)."""

from __future__ import annotations

import re
from dataclasses import dataclass

_PREFIX = re.compile(r"^(hey\s+)?jarvis[,!.\s]*", re.I)
_DIGEST = re.compile(
    r"^(please\s+)?(summari[sz]e|summary of|check|go through|what'?s in|any new|read)\s+(me\s+)?(my\s+)?"
    r"(unread\s+|new\s+)?(e-?mails?|mail|inbox)(\s+from (the )?(last|past) (?P<n>\d+) ?(?P<u>hours?|h|days?|d))?"
    r"(\s+(today|please))?$",
    re.I,
)
_FROM = re.compile(r"^(read|summari[sz]e|open|show)( me)? (the |that )?(latest |last |new )?(one|email|e-mail|mail|message) from (?P<who>[\w .@'-]+)$", re.I)
_CONFIRM = re.compile(r"^(yes[, ]*)?(confirm|confirmed|book it|go ahead and book( it)?|yes,? book it)( it)?( please)?$", re.I)
_CANCEL = re.compile(r"^(cancel|never ?mind|don'?t book( it)?|scrap that)( it| that)?( please)?$", re.I)
_PICK = re.compile(r"^(the |option |number )?(?P<n>first|second|third|1st|2nd|3rd|one|two|three|[123])( one| option| slot)?( please)?$", re.I)
_ORD = {"first": 1, "1st": 1, "one": 1, "1": 1, "second": 2, "2nd": 2, "two": 2, "2": 2, "third": 3, "3rd": 3, "three": 3, "3": 3}


@dataclass
class Intent:
    kind: str  # digest | read_from | confirm | cancel | pick
    hours: int | None = None
    who: str | None = None
    option: int | None = None


def _norm(text: str) -> str:
    return _PREFIX.sub("", text.strip()).strip().rstrip("?.!").strip()


def match_mail(text: str) -> Intent | None:
    t = _norm(text)
    m = _DIGEST.match(t)
    if m:
        hours = None
        if m.group("n"):
            n = int(m.group("n"))
            hours = n * 24 if m.group("u").lower().startswith("d") else n
        return Intent("digest", hours=hours)
    m = _FROM.match(t)
    if m:
        return Intent("read_from", who=m.group("who").strip())
    return None


def match_booking(text: str) -> Intent | None:
    t = _norm(text)
    if _CONFIRM.match(t):
        return Intent("confirm")
    if _CANCEL.match(t):
        return Intent("cancel")
    m = _PICK.match(t)
    if m:
        return Intent("pick", option=_ORD[m.group("n").lower()])
    return None
