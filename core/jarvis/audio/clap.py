"""Double-clap wake detector. Signal processing only, no model.

1. 16 kHz mic, 20 ms frames; rolling noise floor = median frame RMS over 5 s.
   (Laptop mic arrays with Windows voice processing gate silence to exact
   zero, so the floor has a minimum.)
2. Onset: a frame's RMS jumps above `ratio` x the floor, out of relative quiet
   (the 100 ms before it is well below the new peak: a clap starts from
   silence, a consonant sits between loud vowels), and decays below a quarter
   of its peak within ~180 ms (claps are short; speech and music aren't).
3. Clap check on the onset frame or the loudest frame of the burst (the onset
   frame is often half silence): most energy above 2 kHz, broadband.
4. Two claps 150 ms-1 s apart = "wake". A third *clap* within 400 ms of the
   second = "cancel" (applause, door slams). Speech right after a double clap
   ("clap clap, Jarvis...") never cancels. "wake" fires straight away so the
   HUD can open in under 300 ms; "cancel" withdraws it if a third clap follows.

`feed()` is pure: give it frames and timestamps, get events back. That keeps it
testable with synthetic audio and lets calibration reuse the same features.
`tune()` turns a short take of your own claps into thresholds for your mic.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

import numpy as np

SAMPLE_RATE = 16_000
FRAME = 320  # 20 ms
FRAME_SEC = FRAME / SAMPLE_RATE


@dataclass
class ClapConfig:
    ratio: float = 8.0  # onset: frame RMS > ratio x noise floor
    hf_min: float = 0.35  # share of energy above 2 kHz (voiced speech stays under ~0.25)
    flatness_min: float = 0.1  # spectral flatness (0 = tonal, 1 = white noise; vowels ~0.01)
    min_floor: float = 2e-4  # stop a silent room making every tap a "clap"
    decay_sec: float = 0.18
    pre_max: float = 0.35  # the 100 ms before an onset must stay under this share of its peak
    gap_min: float = 0.15
    gap_max: float = 1.0
    cancel_window: float = 0.4

    @classmethod
    def from_settings(cls, clap: dict | None, sensitivity: int = 5) -> "ClapConfig":
        cfg = cls(**{k: v for k, v in (clap or {}).items() if k in cls.__dataclass_fields__})
        # Sensitivity 1..10 scales the onset ratio around the calibrated value (5 = as calibrated).
        cfg.ratio *= 1.25 ** (5 - max(1, min(10, sensitivity)))
        return cfg


def frame_features(frame: np.ndarray) -> tuple[float, float, float]:
    """(rms, share of energy above 2 kHz, spectral flatness) for one frame."""
    x = frame.astype(np.float64)
    rms = float(np.sqrt(np.mean(x * x)))
    spec = np.abs(np.fft.rfft(x * np.hanning(len(x)))) ** 2 + 1e-12
    freqs = np.fft.rfftfreq(len(x), 1 / SAMPLE_RATE)
    total = spec[1:].sum()
    hf = float(spec[freqs >= 2000].sum() / total)
    s = spec[1:]
    flatness = float(np.exp(np.mean(np.log(s))) / np.mean(s))
    return rms, hf, flatness


@dataclass
class _Onset:
    t: float
    peak: float
    first: np.ndarray  # the onset frame
    loudest: np.ndarray  # the loudest frame so far


def clap_like(frame: np.ndarray, cfg: ClapConfig) -> bool:
    _, hf, flat = frame_features(frame)
    return hf >= cfg.hf_min and flat >= cfg.flatness_min


@dataclass
class ClapDetector:
    config: ClapConfig = field(default_factory=ClapConfig)
    floor_window: int = 250  # 5 s of 20 ms frames

    def __post_init__(self) -> None:
        self._rms = deque(maxlen=self.floor_window)
        self._recent = deque(maxlen=5)  # the last 100 ms, for the "out of quiet" check
        self._onset: _Onset | None = None
        self._claps: list[float] = []  # confirmed clap times
        self._woke_at: float | None = None  # time of the clap that fired "wake"
        self.last_onset_t = -1.0
        self._quiet_until = -1.0  # after a cancel, ignore claps until things settle

    @property
    def floor(self) -> float:
        if not self._rms:
            return self.config.min_floor
        return max(float(np.median(self._rms)), self.config.min_floor)

    def reset(self) -> None:
        self._onset = None
        self._claps.clear()
        self._woke_at = None
        self._quiet_until = -1.0

    def feed(self, frame: np.ndarray, t: float) -> list[str]:
        cfg = self.config
        events: list[str] = []
        rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)))
        warm = len(self._rms) >= 25  # need ~0.5 s of room noise first

        if self._onset is not None:
            o = self._onset
            if rms > o.peak:
                o.peak, o.loudest = rms, frame
            if rms < o.peak * 0.25:  # decayed in time: a transient
                self._onset = None
                if clap_like(o.first, cfg) or (o.loudest is not o.first and clap_like(o.loudest, cfg)):
                    events.append("clap")
                    events += self._on_clap(o.t)
            elif t - o.t > cfg.decay_sec:  # sustained sound: not a clap
                self._onset = None
        elif warm and rms > cfg.ratio * self.floor and t - self.last_onset_t >= cfg.gap_min * 0.5:
            self.last_onset_t = t
            before = max(self._recent, default=0.0)
            if before < rms * cfg.pre_max:
                self._onset = _Onset(t, rms, frame, frame)

        if self._onset is None:
            self._rms.append(rms)  # transients stay out of the floor
        self._recent.append(rms)
        if self._woke_at is not None and t - self._woke_at > cfg.cancel_window + cfg.decay_sec:
            self._woke_at = None
        return events

    def _on_clap(self, t: float) -> list[str]:
        cfg = self.config
        # A third clap right after a wake: applause or a door, not a summons.
        if self._woke_at is not None and t - self._woke_at <= cfg.cancel_window:
            self._woke_at = None
            self._claps.clear()
            self._quiet_until = t + cfg.gap_max
            return ["cancel"]
        if t < self._quiet_until:  # still applause: push the quiet window out
            self._quiet_until = t + cfg.gap_max
            return []
        self._claps = [c for c in self._claps if t - c <= cfg.gap_max]
        if self._claps and t - self._claps[-1] < cfg.gap_min:
            return []  # echo / double-hit of the same clap
        self._claps.append(t)
        if len(self._claps) >= 2 and self._woke_at is None:
            gap = self._claps[-1] - self._claps[-2]
            if cfg.gap_min <= gap <= cfg.gap_max:
                self._woke_at = t
                self._claps.clear()
                return ["wake"]
        return []


def tune(frames: list[np.ndarray], current: ClapConfig | None = None) -> tuple[dict | None, str]:
    """A clap test: a few seconds of audio in which you clapped twice.

    Finds the short bursts in it (permissively), takes the two strongest as your
    claps, and sets the thresholds a safe margin below them. Returns the
    settings patch (None if it didn't hear two claps) and a line to show you.
    """
    base = current or ClapConfig()
    loose = ClapConfig(ratio=3.0, hf_min=0.0, flatness_min=0.0, pre_max=0.5, decay_sec=0.25,
                       gap_min=base.gap_min, gap_max=base.gap_max, min_floor=base.min_floor)
    det = ClapDetector(loose)
    found: list[tuple[float, float, float, float]] = []  # (t, ratio, hf, flatness)
    for i, f in enumerate(frames):
        floor = det.floor
        before = det._onset
        det.feed(f, i * FRAME_SEC)
        o = det._onset
        if o is not None and before is None:
            found.append((o.t, o.peak / floor, 0.0, 0.0))
        if before is not None and det._onset is None and found and found[-1][0] == before.t:
            # Burst over: keep the better of its first and loudest frames.
            feats = [frame_features(before.first), frame_features(before.loudest)]
            _, hf, flat = max(feats, key=lambda x: x[1] * x[2])
            short = (i * FRAME_SEC - before.t) <= loose.decay_sec
            found[-1] = (before.t, before.peak / floor, hf, flat) if short else (before.t, 0.0, 0.0, 0.0)
    claps = sorted((c for c in found if c[1] > 0 and c[2] > 0), key=lambda c: c[1], reverse=True)[:2]
    if len(claps) < 2:
        heard = len(claps)
        return None, (
            "I didn't hear any claps. Is the right microphone on?" if heard == 0
            else "I only heard one clap. Clap twice, a bit louder, and try again."
        )
    claps.sort()
    gap = claps[1][0] - claps[0][0]
    patch = {
        "ratio": round(float(np.clip(min(c[1] for c in claps) * 0.4, 3.0, 12.0)), 2),
        "hf_min": round(float(np.clip(min(c[2] for c in claps) * 0.7, 0.15, 0.5)), 3),
        "flatness_min": round(float(np.clip(min(c[3] for c in claps) * 0.6, 0.03, 0.2)), 3),
        "gap_max": round(float(max(base.gap_max, min(1.4, gap * 1.6))), 2),
    }
    return patch, f"Heard your double clap ({gap:.2f} s apart). Tuned to your claps."
