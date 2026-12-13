"""Jarvis's own short lines (the ones it says without the model), in your tone.

Tones: "british" (dry wit, the default), "genz", or "plain" when wit is off.
Each kind has a few variants so the same alert doesn't read the same way
twice in a row. Placeholders are filled from keyword arguments.
"""

from __future__ import annotations

import random
from typing import Any

LINES: dict[str, dict[str, list[str]]] = {
    # ---- heat and hog watch ----
    "hog_cpu": {
        "british": [
            "Your laptop is running hot. {app} is eating {cpu}% of the processor and {mem}{across}.",
            "The fans have opinions. {app} is using {cpu}% of the processor and {mem}{across}.",
        ],
        "genz": [
            "Laptop's lowkey cooking rn. {app} is eating {cpu}% CPU and {mem}{across}.",
            "Fans are going feral. {app} is at {cpu}% CPU and {mem}{across}, not the vibe.",
        ],
        "plain": ["Your laptop is running hot. {app} is using {cpu}% of the processor and {mem}{across}."],
    },
    "hog_mem": {
        "british": [
            "Memory is nearly full ({pct}%). {app} is eating {mem}{across}.",
            "We're at {pct}% memory. {app} has helped itself to {mem}{across}.",
        ],
        "genz": [
            "RAM is at {pct}%, we're cooked. {app} is eating {mem}{across}.",
            "{pct}% memory, it's giving swap file. {app} is hogging {mem}{across}.",
        ],
        "plain": ["Memory is nearly full ({pct}%). {app} is using {mem}{across}."],
    },
    "top_mem": {
        "british": ["{app} is the heaviest, at {mem}{across}."],
        "genz": ["{app} is the main character rn: {mem}{across}."],
        "plain": ["{app} is using the most memory: {mem}{across}."],
    },
    "top_cpu": {
        "british": ["{app} is the busiest, at {cpu}% of the processor and {mem}{across}."],
        "genz": ["{app} is doing the most rn: {cpu}% CPU and {mem}{across}."],
        "plain": ["{app} is the busiest: {cpu}% of the processor and {mem}{across}."],
    },
    "hog_ask": {
        "british": ["Shall I close it?", "Close it? Say the word."],
        "genz": ["Want me to close it? Say the word.", "Should I yeet it? Say close it."],
        "plain": ["Close it?"],
    },
    "hog_system": {
        "british": ["{note}. It settles down on its own; nothing to close."],
        "genz": ["{note}. It'll chill on its own, nothing to close."],
        "plain": ["{note}. It settles down on its own."],
    },
    "hog_nowindow": {
        "british": ["It runs in the background with no window, so I'll leave closing it to you."],
        "genz": ["It's a background thing with no window, so that one's on you."],
        "plain": ["It has no window to close, so I'll leave it to you."],
    },
    "hog_closed": {
        "british": ["Closed {app}. Memory is at {pct}% now.", "{app} is closed. Memory's down to {pct}%."],
        "genz": ["{app} has left the chat. RAM's at {pct}% now.", "Done, {app} is gone. RAM's at {pct}%, we're so back."],
        "plain": ["Closed {app}. Memory is at {pct}% now."],
    },
    "hog_stuck": {
        "british": ["{app} didn't close. It may be asking you something, like saving your work."],
        "genz": ["{app} is refusing to leave. Probably wants you to save something first."],
        "plain": ["{app} didn't close. It may be waiting for you to save something."],
    },
    "hog_left": {
        "british": ["Leaving it be."],
        "genz": ["Bet, leaving it."],
        "plain": ["Okay, leaving it."],
    },
    "hog_nothing": {
        "british": ["Nothing to close right now."],
        "genz": ["Nothing to close rn."],
        "plain": ["Nothing to close right now."],
    },
    # ---- wormsign: doomscrolling in work hours ----
    "doom_rumble": {
        "british": ["Wormsign. {m} min of {what}. Touch sand?", "Wormsign. {m} minutes of {what} in work hours. Touch sand?"],
        "genz": ["Wormsign. {m} min of {what}, bestie. Touch sand?", "Wormsign. {m} min of {what}. This is your sign to touch sand."],
        "plain": ["{m} minutes of {what} in work hours."],
    },
    "doom_surface": {
        "british": [
            "The worm has surfaced. {m} min of {what}. Type “close please” and it goes back under.",
            "{m} minutes of {what}. The worm is up and it is judging. Type “close please”.",
        ],
        "genz": [
            "Worm's up. {m} min of {what}, this is lowkey a crash-out. Type “close please”.",
            "{m} min of {what}. The worm is fully mogging you rn. Type “close please”.",
        ],
        "plain": ["{m} minutes of {what}. Type “close please” to dismiss this."],
    },
    "doom_closed": {
        "british": ["Fine. The worm goes back under. It's still watching, though.", "Very well. Back under it goes."],
        "genz": ["Okay okay, worm's going back under. Lock in, bestie.", "Worm said bet. Back under. Now lock in."],
        "plain": ["Okay, dismissed for now."],
    },
    "doom_nothing": {
        "british": ["Nothing to close. The worm is asleep."],
        "genz": ["Nothing's up rn. Worm's asleep."],
        "plain": ["Nothing to close."],
    },
}


def tone_of(settings: dict[str, Any]) -> str:
    persona = settings.get("persona", {})
    if not persona.get("wit", True):
        return "plain"
    return "genz" if persona.get("tone") == "genz" else "british"


def line(kind: str, settings: dict[str, Any], rng: random.Random | None = None, **kw: Any) -> str:
    variants = LINES[kind].get(tone_of(settings)) or LINES[kind]["british"]
    return (rng or random).choice(variants).format(**kw)
