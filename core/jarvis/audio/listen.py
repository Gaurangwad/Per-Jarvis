"""Mic stream and utterance capture.

The mic is always open at 16 kHz in 20 ms frames (cheap: one RMS per frame
while idle). Capturing a question uses a light energy endpointer rather than a
VAD model: speech starts after 60 ms above threshold, ends after 700 ms of
quiet, with 300 ms of pre-roll so the first syllable isn't clipped. Whisper's
own VAD filter trims whatever slips through.
"""

from __future__ import annotations

import logging
import threading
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


# A mic that peaks under this for a probe is suspect: unplugged, muted, or a
# headset jack with no mic on it (those still hiss faintly, up to ~0.0007).
# A suspect mic is compared with the others and the one that hears most wins.
QUIET_PEAK = 2e-3
PROBE_FRAMES = 150  # 3 s
RECHECK_FRAMES = 3000  # every minute, look again if the mic has stayed near-silent
RECHECK_PEAK = 1e-3
HEARD_PEAK = 0.02  # a voice or a clap: this mic is live, never re-check it away
_SKIP = ("sound mapper", "stereo mix", "primary sound capture", "what u hear", "loopback", "wave out")


def input_candidates(sd) -> list[int]:
    """The default input first, then the other real mics on the same host API
    (built-in arrays before anything else)."""
    devices = sd.query_devices()
    default = sd.default.device[0]
    if default is None or default < 0:
        default = next((i for i, d in enumerate(devices) if d["max_input_channels"] > 0), -1)
    if default < 0:
        return []
    api = devices[default]["hostapi"]
    others = [
        i for i, d in enumerate(devices)
        if i != default and d["max_input_channels"] > 0 and d["hostapi"] == api
        and not any(k in d["name"].lower() for k in _SKIP)
    ]
    rank = lambda i: (0 if "array" in devices[i]["name"].lower() else 1 if "microphone" in devices[i]["name"].lower() else 2)  # noqa: E731
    return [default] + sorted(others, key=rank)


class Mic:
    """Always-on input stream. `on_frame(frame, t)` runs on the audio thread: keep it cheap.

    With no device set, it opens Windows' default input, checks it really hears
    something, and if it's silent (a USB-C headphone dongle with no mic, say)
    moves on to the next real mic. `on_switch(silent_name, new_name)` reports it.
    """

    def __init__(
        self,
        on_frame: Callable[[np.ndarray, float], None],
        device: int | str | None = None,
        on_switch: Callable[[str, str], None] | None = None,
        busy: Callable[[], bool] | None = None,
    ):
        self.on_frame = on_frame
        self.device = device
        self.on_switch = on_switch
        # Reopening re-initialises the audio library, which would cut off
        # speech mid-sentence: wait while `busy()` (the speaker is playing).
        self.busy = busy or (lambda: False)
        self.name = ""
        self._stream = None
        self._n = 0
        self._sd = None
        self._candidates: list[int] = []
        self._current: int | None = None
        self._peaks: dict[int, float] = {}
        self._probe = 0  # frames left to judge the current device (0 = settled)
        self._peak = 0.0
        self._lock = threading.Lock()
        self._watch: threading.Thread | None = None
        self._running = False
        self._first_name = ""  # the mic we opened first, to tell you if we moved off it
        self._minute = 0
        self._minute_peak = 0.0
        self._heard = False

    def start(self) -> bool:
        import sounddevice as sd

        self._sd = sd
        ok = self._start()
        self._running = True
        if self._watch is None:
            self._watch = threading.Thread(target=self._watchdog, daemon=True)
            self._watch.start()
        return ok

    def _watchdog(self) -> None:
        """A mic pulled out (or a dongle plugged in) stops the frames: reopen,
        re-reading the device list so Windows' current mics are seen."""
        import time

        last = self._n
        wait = 3.0
        while self._running:
            time.sleep(wait)
            if not self._running:
                return
            if self._n == last and not self.busy():
                log.warning("microphone stopped sending audio; reopening")
                try:
                    ok = self.restart()
                except Exception as exc:
                    log.warning("microphone reopen failed: %s", exc)
                    ok = False
                wait = 3.0 if ok else min(wait * 2, 30.0)  # no mic at all: back off
            last = self._n

    def restart(self) -> bool:
        with self._lock:
            self._close()
            try:
                self._sd._terminate()
                self._sd._initialize()
            except Exception as exc:
                log.warning("audio re-init failed: %s", exc)
            self._peaks.clear()
            self._first_name = ""
            return self._start()

    def _start(self) -> bool:
        sd = self._sd
        if self.device is not None:
            return self._open(self.device, probe=False)
        try:
            self._candidates = input_candidates(sd)
        except Exception as exc:
            log.warning("couldn't list microphones: %s", exc)
            self._candidates = []
        for dev in self._candidates:
            if self._open(dev, probe=len(self._candidates) > 1):
                return True
        return self._open(None, probe=False)

    def _callback(self, indata, frames, time_info, status):  # noqa: ARG002
        frame = indata[:, 0].copy()
        t = self._n * FRAME_SEC
        self._n += 1
        peak = float(np.abs(frame).max())
        if self._probe:
            self._peak = max(self._peak, peak)
            self._probe -= 1
            if self._probe == 0:
                self._judge()
        elif self._candidates and self.device is None and not self._heard:
            self._heard = peak >= HEARD_PEAK
            self._minute_peak = max(self._minute_peak, peak)
            self._minute += 1
            if self._minute >= RECHECK_FRAMES:
                if self._minute_peak < RECHECK_PEAK and len(self._candidates) > 1:
                    log.warning("microphone %s near-silent for a minute; checking the others", self.name)
                    self._peaks.clear()
                    self._peaks[self._current] = self._minute_peak
                    threading.Thread(target=self._next, daemon=True).start()
                self._minute, self._minute_peak = 0, 0.0
        try:
            self.on_frame(frame, t)
        except Exception:
            log.exception("mic frame handler failed")

    def _judge(self) -> None:
        """End of a probe (audio thread): keep a mic that hears the room, compare a quiet one."""
        dev = self._current
        if dev is None:
            return
        self._peaks[dev] = self._peak
        log.info("microphone %s: peak %.5f over %d s", self.name, self._peak, PROBE_FRAMES // 50)
        if self._peak >= QUIET_PEAK:
            self._settled()
            return
        threading.Thread(target=self._next, daemon=True).start()  # can't close a stream from its own callback

    def _settled(self) -> None:
        if self._first_name and self.name != self._first_name and self.on_switch:
            self.on_switch(self._first_name, self.name)
        self._first_name = self.name

    def _next(self) -> None:
        with self._lock:
            for dev in self._candidates:
                if dev in self._peaks:
                    continue
                if self._open(dev, probe=True):
                    return  # judged when its probe ends
            # Every mic has been heard: keep the one that hears the most.
            best = max(self._peaks, key=self._peaks.get, default=None)
            if best is not None and best != self._current:
                self._open(best, probe=False)
            if best is not None and self._peaks[best] < QUIET_PEAK:
                log.warning("every microphone is quiet; using the loudest, %s", self.name)
            self._settled()

    def _close(self) -> None:
        old, self._stream = self._stream, None
        if old is not None:
            try:
                old.stop()
                old.close()
            except Exception:
                pass

    def _open(self, device: int | str | None, probe: bool) -> bool:
        sd = self._sd
        self._close()
        try:
            stream = sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32",
                blocksize=FRAME, device=device, callback=self._callback,
            )
            self._peak = 0.0
            self._probe = PROBE_FRAMES if probe else 0
            self._current = device if isinstance(device, int) else stream.device
            # Named before it starts: its first frames may be judged straight away.
            self.name = sd.query_devices(stream.device)["name"]
            self._first_name = self._first_name or self.name
            self._minute, self._minute_peak = 0, 0.0
            self._heard = False
            self._stream = stream
            log.info("microphone open: %s", self.name)
            stream.start()
        except Exception as exc:
            log.warning("microphone %s unavailable: %s", device, exc)
            self._stream = None
            if isinstance(device, int):
                self._peaks[device] = 0.0
            return False
        return True

    def stop(self) -> None:
        self._running = False
        with self._lock:
            self._probe = 0
            self._close()
