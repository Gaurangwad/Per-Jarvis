"""Mic stream and utterance capture.

The mic is always open at 16 kHz in 20 ms frames (cheap: one RMS per frame
while idle). Capturing a question uses a light energy endpointer rather than a
VAD model: speech starts after 60 ms above threshold, ends after 700 ms of
quiet, with 300 ms of pre-roll so the first syllable isn't clipped. Whisper's
own VAD filter trims whatever slips through.
"""

from __future__ import annotations

import logging
from collections import deque
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from .clap import FRAME, FRAME_SEC, SAMPLE_RATE

log = logging.getLogger(__name__)


def speech_threshold(floor: float) -> float:
    return max(floor * 3.5, 0.006)


@dataclass
class UtteranceRecorder:
    """Feed frames; it reports 'waiting', 'speaking', 'done' or 'timeout'."""

    timeout: float  # seconds to wait for speech to start
    max_len: float = 15.0
    end_silence: float = 0.7
    start_frames: int = 3
    preroll: deque = field(default_factory=lambda: deque(maxlen=15))

    def __post_init__(self) -> None:
        self.frames: list[np.ndarray] = []
        self.started = False
        self._elapsed = 0.0
        self._loud = 0
        self._quiet = 0.0
        self._speech = 0.0

    def feed(self, frame: np.ndarray, rms: float, floor: float) -> str:
        self._elapsed += FRAME_SEC
        thr = speech_threshold(floor)
        if not self.started:
            self.preroll.append(frame)
            self._loud = self._loud + 1 if rms > thr else 0
            if self._loud >= self.start_frames:
                self.started = True
                self.frames = list(self.preroll)
                return "speaking"
            return "timeout" if self._elapsed >= self.timeout else "waiting"

        self.frames.append(frame)
        if rms > thr * 0.7:
            self._quiet = 0.0
            self._speech += FRAME_SEC
        else:
            self._quiet += FRAME_SEC
        if self._quiet >= self.end_silence or len(self.frames) * FRAME_SEC >= self.max_len:
            return "done"
        return "speaking"

    def audio(self) -> np.ndarray:
        if not self.frames:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(self.frames).astype(np.float32)

    @property
    def speech_seconds(self) -> float:
        return self._speech


class Mic:
    """Always-on input stream. `on_frame(frame, t)` runs on the audio thread: keep it cheap."""

    def __init__(self, on_frame: Callable[[np.ndarray, float], None], device: int | str | None = None):
        self.on_frame = on_frame
        self.device = device
        self._stream = None
        self._n = 0

    def start(self) -> bool:
        import sounddevice as sd

        def callback(indata, frames, time_info, status):  # noqa: ARG001
            frame = indata[:, 0].copy()
            t = self._n * FRAME_SEC
            self._n += 1
            try:
                self.on_frame(frame, t)
            except Exception:
                log.exception("mic frame handler failed")

        try:
            self._stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                blocksize=FRAME, device=self.device, callback=callback,
            )
            self._stream.start()
        except Exception as exc:
            log.warning("microphone unavailable: %s", exc)
            self._stream = None
            return False
        name = sd.query_devices(self._stream.device)["name"]
        log.info("microphone open: %s", name)
        return True

    def stop(self) -> None:
        if self._stream is not None:
            self._stream.stop()
            self._stream.close()
            self._stream = None
