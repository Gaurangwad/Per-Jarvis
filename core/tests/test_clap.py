from __future__ import annotations

import numpy as np

from jarvis.audio.clap import FRAME, FRAME_SEC, SAMPLE_RATE, ClapConfig, ClapDetector

rng = np.random.default_rng(7)


def room(seconds: float, level: float = 0.002) -> np.ndarray:
    return (rng.standard_normal(int(seconds * SAMPLE_RATE)) * level).astype(np.float32)


def clap(level: float = 0.5) -> np.ndarray:
    """~60 ms broadband burst with a fast exponential decay, like a hand clap."""
    n = int(0.06 * SAMPLE_RATE)
    burst = rng.standard_normal(n) * level * np.exp(-np.arange(n) / (0.008 * SAMPLE_RATE))
    # High-pass a little (claps carry most energy above 2 kHz).
    burst = np.diff(burst, prepend=0)
    return burst.astype(np.float32)


def voice(seconds: float = 0.5, level: float = 0.3) -> np.ndarray:
    t = np.arange(int(seconds * SAMPLE_RATE)) / SAMPLE_RATE
    x = sum(np.sin(2 * np.pi * 140 * k * t) / k for k in range(1, 8))
    return (x * level / 2).astype(np.float32)


def at(base: np.ndarray, t: float, sound: np.ndarray) -> np.ndarray:
    out = base.copy()
    i = int(t * SAMPLE_RATE)
    out[i : i + len(sound)] += sound[: len(out) - i]
    return out


def run(signal: np.ndarray, det: ClapDetector | None = None) -> list[tuple[float, str]]:
    det = det or ClapDetector()
    events = []
    for k in range(len(signal) // FRAME):
        t = k * FRAME_SEC
        for e in det.feed(signal[k * FRAME : (k + 1) * FRAME], t):
            events.append((round(t, 2), e))
    return events


def names(events):
    return [e for _, e in events]


def test_double_clap_wakes_quickly():
    sig = at(at(room(3), 1.0, clap()), 1.4, clap())
    events = run(sig)
    assert names(events) == ["clap", "clap", "wake"]
    wake_t = events[-1][0]
    assert wake_t - 1.4 < 0.15  # leaves plenty of the 300 ms budget for the HUD


def test_single_clap_does_not_wake():
    assert "wake" not in names(run(at(room(3), 1.0, clap())))


def test_claps_too_far_apart_do_not_wake():
    assert "wake" not in names(run(at(at(room(4), 1.0, clap()), 2.2, clap())))


def test_third_clap_cancels():
    sig = at(at(at(room(3), 1.0, clap()), 1.35, clap()), 1.6, clap())
    n = names(run(sig))
    assert n.index("wake") < n.index("cancel")


def test_applause_wakes_at_most_once():
    sig = room(5)
    for i in range(10):  # ten claps, 300 ms apart
        sig = at(sig, 1.0 + i * 0.3, clap())
    n = names(run(sig))
    assert n.count("wake") == 1 and "cancel" in n


def test_double_clap_works_again_after_applause():
    sig = room(6)
    for i in range(5):
        sig = at(sig, 1.0 + i * 0.3, clap())
    sig = at(at(sig, 4.0, clap()), 4.4, clap())
    assert names(run(sig)).count("wake") == 2


def test_speech_never_counts_as_a_clap():
    sig = room(4)
    for t in (0.8, 1.5, 2.2, 2.9):
        sig = at(sig, t, voice(0.4))
    assert names(run(sig)) == []


def test_needs_warm_up_before_detecting():
    sig = at(at(room(1.5), 0.1, clap()), 0.4, clap())  # claps before 0.5 s of room noise
    assert "wake" not in names(run(sig))


def test_sensitivity_scales_ratio():
    assert ClapConfig.from_settings({"ratio": 8.0}, sensitivity=5).ratio == 8.0
    assert ClapConfig.from_settings({"ratio": 8.0}, sensitivity=10).ratio < 8.0
    assert ClapConfig.from_settings({"ratio": 8.0}, sensitivity=1).ratio > 8.0
