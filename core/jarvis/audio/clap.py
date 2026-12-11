"""Double-clap wake detector. Signal processing only, no model.

1. 16 kHz mic, 20 ms frames; rolling noise floor = median frame RMS over 5 s.
2. Onset: a frame's RMS jumps above `ratio` x the floor, and decays below a
   quarter of its peak within ~150 ms (claps are short; speech and music aren't).
3. Clap check on the onset frame: most energy above 2 kHz and high spectral
   flatness (broadband).
4. Two claps 150-800 ms apart = "wake". A third onset within 400 ms of the
   second = "cancel" (applause, door slams). "wake" fires straight away so the
   HUD can open in under 300 ms; "cancel" withdraws it if a third clap follows.

`feed()` is pure: give it frames and timestamps, get events back. That keeps it
testable with synthetic audio and lets calibration reuse the same features.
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
    hf_min: float = 0.5  # share of energy above 2 kHz
    flatness_min: float = 0.15  # spectral flatness (0 = tonal, 1 = white noise)
    min_floor: float = 2e-4  # stop a silent room making every tap a "clap"
    decay_sec: float = 0.15
    gap_min: float = 0.15
    gap_max: float = 0.8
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
    clap_like: bool


@dataclass
class ClapDetector:
    config: ClapConfig = field(default_factory=ClapConfig)
    floor_window: int = 250  # 5 s of 20 ms frames

    def __post_init__(self) -> None:
        self._rms = deque(maxlen=self.floor_window)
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
            o.peak = max(o.peak, rms)
            if rms < o.peak * 0.25:  # decayed in time: a transient
                self._onset = None
                if o.clap_like:
                    events.append("clap")
                    events += self._on_clap(o.t)
            elif t - o.t > cfg.decay_sec:  # sustained sound: not a clap
                self._onset = None
        elif warm and rms > cfg.ratio * self.floor and t - self.last_onset_t >= cfg.gap_min * 0.5:
            _, hf, flat = frame_features(frame)
            self.last_onset_t = t
            self._onset = _Onset(t, rms, hf >= cfg.hf_min and flat >= cfg.flatness_min)
            # A third onset of any kind right after a wake cancels it.
            if self._woke_at is not None and t - self._woke_at <= cfg.cancel_window:
                self._woke_at = None
                self._claps.clear()
                self._quiet_until = t + cfg.gap_max
                events.append("cancel")

        if self._onset is None:
            self._rms.append(rms)  # transients stay out of the floor
        if self._woke_at is not None and t - self._woke_at > cfg.cancel_window:
            self._woke_at = None
        return events

    def _on_clap(self, t: float) -> list[str]:
        cfg = self.config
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
