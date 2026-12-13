"""Speech-to-text: faster-whisper on the CPU (int8), Groq's free Whisper as the fallback.

The model loads on first use (after a wake), not at startup, and then stays
loaded. `small.en` is the default: noticeably more accurate than `base.en` on
this i5 for a second or so more. Each take is levelled first (built-in laptop
mics record quietly), decoded with a 5-wide beam, and primed with the words
Jarvis expects to hear so names like "Jarvis" and "wormsign" come out right.
"""

from __future__ import annotations

import asyncio
import io
import os
import logging
import threading
import wave
from typing import Any, Callable

import numpy as np

from ..audio.clap import SAMPLE_RATE
from ..config import data_dir
from ..secrets import get_secret

log = logging.getLogger(__name__)


# What you're likely to say: steers Whisper toward these spellings.
VOCAB = (
    "Jarvis, brief me, calendar, meeting, inbox, email, summarise, schedule, focus, "
    "cricket, India, weather, wormsign, close please, Gen Z mode, British mode, "
    "what's eating my laptop, close it, leave it, confirm."
)
HOTWORDS = "Jarvis wormsign summarise"


def level(audio: np.ndarray) -> np.ndarray:
    """Remove DC and bring the take up to a steady peak (gain capped, so a
    near-silent take isn't blown up into hiss)."""
    x = audio.astype(np.float32) - float(np.mean(audio))
    peak = float(np.percentile(np.abs(x), 99.9)) if x.size else 0.0
    if peak <= 1e-6:
        return x
    gain = min(0.6 / peak, 40.0)
    return np.clip(x * gain, -1.0, 1.0).astype(np.float32)


def to_wav(audio: np.ndarray, rate: int = SAMPLE_RATE) -> bytes:
    pcm = (np.clip(audio, -1, 1) * 32767).astype("<i2").tobytes()
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return buf.getvalue()


class Transcriber:
    def __init__(self, settings_getter: Callable[[], dict[str, Any]]):
        self.settings_getter = settings_getter
        self._model = None
        self._model_name: str | None = None
        self._lock = threading.Lock()

    def _load(self, name: str):
        with self._lock:
            if self._model is None or self._model_name != name:
                from faster_whisper import WhisperModel

                log.info("loading whisper %s (int8, CPU)...", name)
                self._model = WhisperModel(
                    name, device="cpu", compute_type="int8",
                    cpu_threads=max(2, min(8, (os.cpu_count() or 4) - 2)),
                    download_root=str(data_dir() / "models" / "whisper"),
                )
                self._model_name = name
                log.info("whisper %s ready", name)
            return self._model

    def preload(self) -> None:
        """Start loading the local model in the background (called on wake)."""
        voice = self.settings_getter()["voice"]
        if voice.get("stt", "local") == "local":
            threading.Thread(target=self._safe_load, args=(voice.get("stt_model", "small.en"),), daemon=True).start()

    def _safe_load(self, name: str) -> None:
        try:
            self._load(name)
        except Exception as exc:
            log.warning("whisper preload failed: %s", exc)

    def _local(self, audio: np.ndarray, name: str) -> str:
        model = self._load(name)
        segments, _ = model.transcribe(
            level(audio), language="en", beam_size=5, vad_filter=True,
            # No temperature fallback and a short cap: a command is a line, and
            # re-decoding noisy audio is what made a 6 s clip take 30 s.
            temperature=0.0, max_new_tokens=96,
            vad_parameters={"min_silence_duration_ms": 500, "speech_pad_ms": 300},
            condition_on_previous_text=False, without_timestamps=True,
            initial_prompt=VOCAB, hotwords=HOTWORDS,
        )
        return " ".join(s.text.strip() for s in segments).strip()

    async def _groq(self, audio: np.ndarray) -> str:
        import openai

        key = get_secret("GROQ_API_KEY")
        if not key:
            raise RuntimeError("no GROQ_API_KEY for cloud speech recognition")
        client = openai.AsyncOpenAI(base_url="https://api.groq.com/openai/v1", api_key=key, max_retries=0)
        result = await client.audio.transcriptions.create(
            model="whisper-large-v3-turbo", file=("speech.wav", to_wav(level(audio))), language="en", prompt=VOCAB,
        )
        return result.text.strip()

    async def transcribe(self, audio: np.ndarray) -> str:
        if audio.size < SAMPLE_RATE * 0.2:
            return ""
        voice = self.settings_getter()["voice"]
        mode = voice.get("stt", "local")
        if mode == "groq":
            try:
                return await self._groq(audio)
            except Exception as exc:
                log.warning("groq whisper failed (%s); using local", exc)
        try:
            text = await asyncio.to_thread(self._local, audio, voice.get("stt_model", "small.en"))
        except Exception as exc:
            log.warning("local whisper failed (%s); trying groq", exc)
            text = await self._groq(audio)
        return _clean(text)


# Whisper hallucinates these on near-silence.
_JUNK = {"", "you", "thank you", "thanks for watching", "bye", ".", "thank you."}


def _clean(text: str) -> str:
    t = text.strip()
    low = t.lower().strip(" .!")
    if low in _JUNK:
        return ""
    # On near-silence Whisper can read its own vocabulary prompt back.
    if len(low) > 20 and low.rstrip(",") in VOCAB.lower():
        return ""
    return t
