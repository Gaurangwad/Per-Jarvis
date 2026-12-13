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


# ---- Real-world cases (laptop mic arrays, people talking) -------------------------

from jarvis.audio.clap import tune  # noqa: E402


def gated(seconds: float) -> np.ndarray:
    """Windows voice processing on a mic array: silence comes through as exact zeros."""
    return np.zeros(int(seconds * SAMPLE_RATE), dtype=np.float32)


def soft_clap(level: float = 0.2) -> np.ndarray:
    """A clap after noise suppression: quieter and duller, but still a sharp, broadband burst."""
    x = clap(level).astype(np.float64)
    y = np.zeros_like(x)
    for i in range(1, len(x)):  # gentle one-pole low-pass
        y[i] = 0.55 * y[i - 1] + 0.45 * x[i]
    return (y + 0.3 * x).astype(np.float32)


def test_speech_right_after_a_double_clap_still_wakes():
    # "clap clap, Jarvis..." : talking straight away must not cancel the summons.
    sig = at(at(at(room(4), 1.0, clap()), 1.35, clap()), 1.55, voice(1.0))
    n = names(run(sig))
    assert "wake" in n and "cancel" not in n


def test_double_clap_on_a_gated_mic_array():
    sig = at(at(gated(3), 1.0, soft_clap()), 1.4, soft_clap())
    assert "wake" in names(run(sig))


def test_slow_double_clap_still_counts():
    assert "wake" in names(run(at(at(room(4), 1.0, clap()), 1.9, clap())))


def test_onset_frame_half_silent_still_counts():
    # The burst starts at the very end of a frame: judged on its loudest frame.
    sig = at(at(gated(3), 1.0 + 0.019, soft_clap()), 1.4 + 0.019, soft_clap())
    assert "wake" in names(run(sig))


def test_consonants_inside_speech_never_wake():
    # Sharp "t"/"k" bursts between vowels: no relative quiet before them.
    sig = room(5)
    t = 0.8
    for _ in range(6):
        sig = at(sig, t, voice(0.25))
        sig = at(sig, t + 0.25, clap(0.25))  # a burst the instant the vowel ends
        t += 0.45
    assert "wake" not in names(run(sig))


def test_quiet_claps_need_tuning_then_always_wake():
    quiet = lambda: soft_clap(0.01)  # noqa: E731  far from the mic, behind noise suppression
    take = at(at(room(4, 0.0006), 1.0, quiet()), 1.45, quiet())
    assert "wake" not in names(run(take))  # too quiet for the defaults...
    frames = [take[i * FRAME : (i + 1) * FRAME] for i in range(len(take) // FRAME)]
    patch, msg = tune(frames)
    assert patch is not None and "double clap" in msg
    cfg = ClapConfig.from_settings(patch)
    for k in range(5):  # fresh claps at the same level, different timing
        sig = at(at(room(4, 0.0006), 1.0, quiet()), 1.3 + 0.1 * k, quiet())
        assert "wake" in names(run(sig, ClapDetector(cfg))), k
    # ...and the tuned detector still ignores talking.
    talk = room(4, 0.0006)
    for t in (0.8, 1.5, 2.2, 2.9):
        talk = at(talk, t, voice(0.4, 0.01))
    assert "wake" not in names(run(talk, ClapDetector(cfg)))


def test_tune_reports_missing_claps():
    take = room(4)
    frames = [take[i * FRAME : (i + 1) * FRAME] for i in range(len(take) // FRAME)]
    patch, msg = tune(frames)
    assert patch is None and "didn't hear" in msg
