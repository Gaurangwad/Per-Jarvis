"""Turn a streaming markdown answer into speakable sentences."""

from __future__ import annotations

import re

_SENTENCE_END = re.compile(r"(?<=[.!?])[\"')\]]*\s+|\n{1,}")
_MD = [
    (re.compile(r"```.*?```", re.S), " "),  # code blocks aren't read out
    (re.compile(r"`([^`]*)`"), r"\1"),
    (re.compile(r"!\[[^\]]*\]\([^)]*\)"), ""),
    (re.compile(r"\[([^\]]+)\]\([^)]*\)"), r"\1"),
    (re.compile(r"https?://\S+"), ""),
    (re.compile(r"^\s{0,3}#{1,6}\s*", re.M), ""),
    (re.compile(r"^\s*[-*+]\s+", re.M), ""),
    (re.compile(r"^\s*\d+[.)]\s+", re.M), ""),
    (re.compile(r"(\*\*|__|\*|_|~~)"), ""),
    (re.compile(r"[ \t]+"), " "),
]


def clean_for_speech(text: str) -> str:
    for pattern, repl in _MD:
        text = pattern.sub(repl, text)
    return text.strip()


class SentenceChunker:
    """feed() streamed tokens, get back complete sentences as soon as they exist."""

    def __init__(self, min_chars: int = 12) -> None:
        self.buf = ""
        self.min_chars = min_chars

    def feed(self, token: str) -> list[str]:
        self.buf += token
        out: list[str] = []
        pos = 0
        while self.buf.count("```") % 2 == 0:  # never split inside an open code block
            m = _SENTENCE_END.search(self.buf, pos)
            if not m:
                break
            head = self.buf[: m.end()]
            spoken = clean_for_speech(head)
            if len(spoken) < self.min_chars:
                pos = m.end()  # too short ("Sure."): wait and merge with the next sentence
                continue
            out.append(spoken)
            self.buf, pos = self.buf[m.end():], 0
        return out

    def flush(self) -> list[str]:
        rest, self.buf = self.buf, ""
        spoken = clean_for_speech(rest)
        return [spoken] if spoken else []
