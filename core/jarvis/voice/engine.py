"""The voice loop.

    double clap -> summon HUD + listen -> Whisper -> ask() -> (voice mode) speak
    sentence by sentence -> listen 8 s for a follow-up, no clap needed

Wake detection is paused while Jarvis listens or speaks, so it can't trigger
itself. In voice mode, talking over an answer (barge-in) stops the speech and
starts listening.

Threading: the mic callback runs on the audio thread and only does cheap work
(RMS, the clap detector, the recorder); everything else hops onto the asyncio
loop with call_soon_threadsafe.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

import numpy as np

from ..audio.clap import ClapConfig, ClapDetector, tune
from ..audio.listen import Mic, UtteranceRecorder, speech_threshold
from .stt import Transcriber
from .text import SentenceChunker
from .tts import Speaker

if TYPE_CHECKING:
    from ..server import Core

log = logging.getLogger(__name__)

WAKE_LISTEN_SECONDS = 6.0
CLAP_TEST_SECONDS = 5.0
BARGE_IN_SECONDS = 0.35
LEVEL_INTERVAL = 1 / 30


class VoiceEngine:
    def __init__(self, core: "Core", loop: asyncio.AbstractEventLoop):
        self.core = core
        self.loop = loop
        self.mode = "armed"  # armed | listening | speaking | testing | off (audio-thread visible)
        self._test_frames: list[np.ndarray] = []
        self.detector = ClapDetector(self._clap_config())
        self.stt = Transcriber(core.settings.get)
        self.speaker = Speaker(core.settings.get, loop, self._on_tts_level, self._on_drained)
        self.mic = Mic(
            self._on_frame, core.settings.get()["voice"].get("input_device"),
            on_switch=self._on_mic_switch, busy=lambda: self.speaker.busy,
        )
        self.mic_ok = False

        self._recorder: UtteranceRecorder | None = None
        self._listen_future: asyncio.Future | None = None
        self._loud_frames = 0
        self._last_level = 0.0
        self._listen_task: asyncio.Task | None = None

        # Which answer we're speaking, and whether it has finished streaming.
        self._speak_id: str | None = None
        self._chunker = SentenceChunker()
        self._answer_done = False
        self._followup_after = False

    # ---- lifecycle ---------------------------------------------------------
    def start(self) -> None:
        self.mic_ok = self.mic.start()
        # Load the speech model now, so the first wake doesn't wait for it.
        self.stt.preload()
        self.core.hub.listeners.append(self._on_core_event)

    def stop(self) -> None:
        self.mic.stop()
        self.speaker.stop()

    def _on_mic_switch(self, silent: str, now: str) -> None:  # mic switch thread
        # A new mic has a new noise floor: start the detector fresh.
        self.detector = ClapDetector(self._clap_config())
        msg = f"{now} hears you better than {silent}, so I'm listening on it."
        self.loop.call_soon_threadsafe(lambda: self.loop.create_task(
            self.core.hub.broadcast({"type": "toast", "message": msg, "level": "info"})))

    def _clap_config(self) -> ClapConfig:
        s = self.core.settings.get()
        return ClapConfig.from_settings(s.get("clap"), s["behaviour"].get("clap_sensitivity", 5))

    def reload_settings(self) -> None:
        self.detector.config = self._clap_config()

    @property
    def busy(self) -> bool:
        return self.mode in ("listening", "speaking") or self.speaker.busy

    # ---- audio thread ------------------------------------------------------
    def _on_frame(self, frame: np.ndarray, t: float) -> None:
        mode = self.mode
        if mode == "armed":
            if not self.core.settings.get()["behaviour"].get("clap_enabled", True):
                return
            for event in self.detector.feed(frame, t):
                if event == "clap":
                    log.info("clap at %.2fs (floor %.5f)", t, self.detector.floor)
                elif event == "wake":
                    self.loop.call_soon_threadsafe(self._on_wake)
                elif event == "cancel":
                    self.loop.call_soon_threadsafe(self._on_wake_cancel)
            return

        if mode == "testing":
            self._test_frames.append(frame)
            if len(self._test_frames) * 0.02 >= CLAP_TEST_SECONDS:
                frames, self._test_frames = self._test_frames, []
                self.mode = "armed"
                self.loop.call_soon_threadsafe(self._finish_clap_test, frames)
            return

        rms = float(np.sqrt(np.mean(frame * frame)))
        floor = self.detector.floor
        if mode == "listening" and self._recorder is not None:
            self._level(min(1.0, rms / (speech_threshold(floor) * 4)))
            status = self._recorder.feed(frame, rms, floor)
            if status in ("done", "timeout"):
                rec, self._recorder = self._recorder, None
                result = rec.audio() if status == "done" else None
                self.loop.call_soon_threadsafe(self._resolve_listen, result)
        elif mode == "speaking":
            barge = self.core.settings.get()["voice"].get("barge_in", True)
            self._loud_frames = self._loud_frames + 1 if rms > speech_threshold(floor) * 1.5 else 0
            if barge and self._loud_frames * 0.02 >= BARGE_IN_SECONDS:
                self._loud_frames = 0
                self.loop.call_soon_threadsafe(self._on_barge_in)

    def _level(self, value: float) -> None:
        now = time.monotonic()
        if now - self._last_level >= LEVEL_INTERVAL:
            self._last_level = now
            self.loop.call_soon_threadsafe(self._send_level, value)

    def _on_tts_level(self, value: float) -> None:  # player thread
        self._level(value)

    # ---- loop thread -------------------------------------------------------
    def _send_level(self, value: float) -> None:
        self.loop.create_task(self.core.hub.broadcast({"type": "level", "value": round(value, 3)}))

    async def _state(self, value: str) -> None:
        await self.core.hub.broadcast({"type": "state", "value": value})

    async def clap_test(self) -> None:
        """Settings > Test claps: listen 5 s for a double clap, tune to it."""
        toast = lambda m, lvl="info": self.core.hub.broadcast({"type": "toast", "message": m, "level": lvl})  # noqa: E731
        if not self.mic_ok:
            await toast("No microphone available", "error")
            return
        if self.mode != "armed":
            await toast("Busy right now. Try the clap test again in a moment.")
            return
        # A second of room first (the floor), then your claps.
        self._test_frames = []
        self.mode = "testing"
        await toast(f"Clap twice now ({self.mic.name})")

    def _finish_clap_test(self, frames: list[np.ndarray]) -> None:
        self.detector.reset()
        patch, msg = tune(frames, self._clap_config())
        log.info("clap test: %s %s", patch, msg)
        if patch:
            new = self.core.settings.update({"clap": patch, "behaviour": {"clap_sensitivity": 5}})
            self.reload_settings()
            self.loop.create_task(self.core.hub.broadcast({"type": "settings", "settings": new}))
        self.loop.create_task(self.core.hub.broadcast(
            {"type": "toast", "message": msg, "level": "info" if patch else "error"}))

    def _on_wake(self) -> None:
        log.info("double clap")
        self.core.store.log_task("wake", "double clap")
        self.loop.create_task(self.core.summon("clap"))
        self.listen(WAKE_LISTEN_SECONDS)

    def _on_wake_cancel(self) -> None:
        log.info("third clap: wake cancelled")
        if self.mode == "listening" and self._recorder is not None and not self._recorder.started:
            self._abort_listen()
            self.loop.create_task(self.core.hub.broadcast({"type": "dismiss"}))

    def _on_barge_in(self) -> None:
        if self.mode != "speaking":
            return
        log.info("barge-in")
        self.stop_speaking()
        self.listen(self.core.settings.get()["behaviour"].get("followup_seconds", 8))

    def listen(self, timeout: float, followup: bool = False) -> None:
        """Start capturing one utterance (cancels any capture in progress)."""
        if not self.mic_ok:
            self.loop.create_task(self.core.hub.broadcast(
                {"type": "toast", "message": "No microphone available", "level": "error"}))
            return
        if self._listen_task and not self._listen_task.done():
            self._abort_listen()
        self._listen_task = self.loop.create_task(self._listen(timeout, followup))

    def _abort_listen(self) -> None:
        self._recorder = None
        self._resolve_listen(None)

    def _resolve_listen(self, audio: np.ndarray | None) -> None:
        fut = self._listen_future
        if fut is not None and not fut.done():
            fut.set_result(audio)

    async def _listen(self, timeout: float, followup: bool) -> None:
        self.stt.preload()
        # A question asked out loud gets its answer out loud, in any mode.
        self.speaker.preload()
        self._listen_future = self.loop.create_future()
        self._recorder = UtteranceRecorder(timeout=timeout)
        self.mode = "listening"
        await self._state("listening")
        audio = await self._listen_future
        self._listen_future = None
        self.mode = "armed"
        self.detector.reset()
        if audio is None or audio.size == 0:
            await self._state("idle")
            return
        await self._state("thinking")
        try:
            text = await self.stt.transcribe(audio)
        except Exception as exc:
            log.exception("transcription failed")
            await self.core.hub.broadcast({"type": "toast", "message": f"Speech recognition failed: {exc}", "level": "error"})
            await self._state("idle")
            return
        if not text:
            await self._state("idle")
            if not followup:
                await self.core.hub.broadcast({"type": "toast", "message": "Didn't catch that", "level": "info"})
            return
        log.info("heard: %s", text)
        await self.core.start_ask(text, spoken=True)

    # ---- speaking ----------------------------------------------------------
    def _vocal(self) -> bool:
        return self.core.settings.get()["voice"].get("mode") == "vocal"

    async def _on_core_event(self, e: dict[str, Any]) -> None:
        kind = e.get("type")
        if kind == "ask":
            self.stop_speaking()
            if self._vocal() or e.get("spoken"):
                self._speak_id = e["id"]
                self._chunker = SentenceChunker()
                self._answer_done = False
                # Jarvis spoke first (morning brief): no follow-up listening after it.
                self._followup_after = e.get("origin") != "jarvis"
            else:
                self._speak_id = None
            return
        if e.get("id") != self._speak_id or self._speak_id is None:
            return
        if kind == "token":
            for sentence in self._chunker.feed(e["text"]):
                self._say(sentence)
        elif kind == "reset":
            self.speaker.stop()
            self._chunker = SentenceChunker()
        elif kind in ("done", "error"):
            if kind == "error":
                self._chunker = SentenceChunker()
                self._say("Sorry, I couldn't get an answer just now.")
            elif e.get("provider") == "cancelled":
                self._followup_after = False
                self.stop_speaking()
                return
            for sentence in self._chunker.flush():
                self._say(sentence)
            self._answer_done = True
            if not self.speaker.busy:
                self._on_drained()

    def _say(self, sentence: str) -> None:
        self.speaker.say(sentence)
        if self.mode != "speaking":
            self.mode = "speaking"  # pauses clap detection; enables barge-in
            self._loud_frames = 0
            self.loop.create_task(self._state("speaking"))

    def say_now(self, text: str) -> None:
        """Speak a one-off line (voice sample, morning brief) regardless of mode."""
        self.stop_speaking()
        self._speak_id = None
        self._answer_done = True
        self._followup_after = False
        chunker = SentenceChunker()
        for sentence in chunker.feed(text) + chunker.flush():
            self._say(sentence)

    def stop_speaking(self) -> None:
        self.speaker.stop()
        if self.mode == "speaking":
            self.mode = "armed"
            self.detector.reset()
            self.loop.create_task(self._state("idle"))

    def _on_drained(self) -> None:
        if self.speaker.busy or not self._answer_done or self.mode != "speaking":
            return
        self.mode = "armed"
        self.detector.reset()
        self._speak_id = None
        if self._followup_after and self._vocal():
            self.listen(self.core.settings.get()["behaviour"].get("followup_seconds", 8), followup=True)
        else:
            self.loop.create_task(self._state("idle"))
