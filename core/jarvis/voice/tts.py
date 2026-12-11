"""Text-to-speech: Kokoro-82M (local ONNX) for British/American voices, edge-tts
for the Indian and Hong Kong English accents, falling back to Kokoro when
edge-tts fails or the laptop is offline.

The Speaker takes sentences as they stream in, synthesises the next one while
the current one plays, reports output level for the orb, and stops instantly
for barge-in.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import threading
from pathlib import Path
from typing import Any, Callable

import httpx
import numpy as np

from ..config import data_dir

log = logging.getLogger(__name__)

OUT_RATE = 24_000
KOKORO_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = {"int8": "kokoro-v1.0.int8.onnx", "fp32": "kokoro-v1.0.onnx"}
VOICES_FILE = "voices-v1.0.bin"

ACCENT_DEFAULTS = {
    "british": "bm_george",
    "american": "am_michael",
    "indian": "en-IN-PrabhatNeural",
    "chinese": "en-HK-SamNeural",
}
FALLBACK_KOKORO = "bm_george"


def resolve_voice(voice_settings: dict[str, Any]) -> tuple[str, str]:
    """-> (engine, voice id). edge-tts voices look like 'en-IN-...Neural'."""
    voice = voice_settings.get("voice") or ACCENT_DEFAULTS.get(voice_settings.get("accent", "british"), FALLBACK_KOKORO)
    return ("edge" if voice.startswith("en-") else "kokoro"), voice


def _kokoro_lang(voice: str) -> str:
    return "en-gb" if voice[:1] == "b" else "en-us"


class KokoroEngine:
    def __init__(self) -> None:
        self._model = None
        self._quality = None
        self._lock = threading.Lock()

    @staticmethod
    def _ensure(name: str) -> Path:
        folder = data_dir() / "models" / "kokoro"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        if path.exists() and path.stat().st_size > 1_000_000:
            return path
        log.info("downloading %s (first use only)...", name)
        tmp = path.with_suffix(".part")
        with httpx.stream("GET", KOKORO_BASE + name, follow_redirects=True, timeout=60) as r:
            r.raise_for_status()
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes(1 << 20):
                    f.write(chunk)
        tmp.replace(path)
        return path

    def _load(self, quality: str):
        with self._lock:
            if self._model is None or self._quality != quality:
                from kokoro_onnx import Kokoro

                model = self._ensure(KOKORO_FILES.get(quality, KOKORO_FILES["int8"]))
                voices = self._ensure(VOICES_FILE)
                self._model = Kokoro(str(model), str(voices))
                self._quality = quality
                log.info("kokoro (%s) ready", quality)
            return self._model

    def synth(self, text: str, voice: str, speed: float, quality: str) -> np.ndarray:
        samples, rate = self._load(quality).create(text, voice=voice, speed=speed, lang=_kokoro_lang(voice))
        samples = np.asarray(samples, dtype=np.float32)
        return samples if rate == OUT_RATE else _resample(samples, rate, OUT_RATE)


async def edge_synth(text: str, voice: str, speed: float) -> np.ndarray:
    import edge_tts

    rate = f"{round((speed - 1) * 100):+d}%"
    mp3 = bytearray()
    async for chunk in edge_tts.Communicate(text, voice, rate=rate).stream():
        if chunk["type"] == "audio":
            mp3 += chunk["data"]
    if not mp3:
        raise RuntimeError("edge-tts returned no audio")
    return await asyncio.to_thread(_decode_mp3, bytes(mp3))


def _decode_mp3(data: bytes) -> np.ndarray:
    import io

    import av

    out = []
    with av.open(io.BytesIO(data)) as container:
        resampler = av.AudioResampler(format="flt", layout="mono", rate=OUT_RATE)
        for frame in container.decode(audio=0):
            for f in resampler.resample(frame):
                out.append(f.to_ndarray().reshape(-1))
        for f in resampler.resample(None):
            out.append(f.to_ndarray().reshape(-1))
    return np.concatenate(out).astype(np.float32) if out else np.zeros(0, np.float32)


def _resample(x: np.ndarray, src: int, dst: int) -> np.ndarray:
    n = int(len(x) * dst / src)
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


class Player:
    """Plays queued clips on its own thread; `on_level(0..1)` fires every ~20 ms."""

    BLOCK = 480  # 20 ms at 24 kHz

    def __init__(self, on_level: Callable[[float], None], on_drained: Callable[[], None]):
        self.on_level = on_level
        self.on_drained = on_drained
        self._q: queue.Queue[np.ndarray | None] = queue.Queue()
        self._stop = threading.Event()
        self.playing = False
        threading.Thread(target=self._run, name="tts-player", daemon=True).start()

    @property
    def busy(self) -> bool:
        return self.playing or not self._q.empty()

    def enqueue(self, clip: np.ndarray) -> None:
        self._q.put(clip)

    def stop(self) -> None:
        self._stop.set()
        while not self._q.empty():
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def _run(self) -> None:
        import sounddevice as sd

        while True:
            clip = self._q.get()
            if clip is None:
                return
            self._stop.clear()
            self.playing = True
            try:
                with sd.OutputStream(samplerate=OUT_RATE, channels=1, dtype="float32", blocksize=self.BLOCK) as out:
                    while True:
                        for i in range(0, len(clip), self.BLOCK):
                            if self._stop.is_set():
                                break
                            block = clip[i : i + self.BLOCK]
                            out.write(block.reshape(-1, 1))
                            self.on_level(min(1.0, float(np.sqrt(np.mean(block**2))) * 5))
                        if self._stop.is_set():
                            break
                        try:  # keep the device open across back-to-back sentences
                            clip = self._q.get(timeout=0.05)
                        except queue.Empty:
                            break
                        if clip is None:
                            return
            except Exception:
                log.exception("audio output failed")
            self.playing = False
            self.on_level(0.0)
            if self._q.empty():
                self.on_drained()


class Speaker:
    """Sentence queue -> synthesis -> Player. All public methods run on the asyncio loop."""

    def __init__(self, settings_getter: Callable[[], dict[str, Any]], loop: asyncio.AbstractEventLoop,
                 on_level: Callable[[float], None], on_drained: Callable[[], None]):
        self.settings_getter = settings_getter
        self.loop = loop
        self.kokoro = KokoroEngine()
        self.player = Player(on_level, lambda: loop.call_soon_threadsafe(self._drained))
        self._on_drained = on_drained
        self._sentences: asyncio.Queue[str] = asyncio.Queue()
        self._generation = 0
        self._pending = 0  # sentences queued or being synthesised
        self._worker = loop.create_task(self._work())

    @property
    def busy(self) -> bool:
        return self._pending > 0 or self.player.busy

    def say(self, sentence: str) -> None:
        if sentence.strip():
            self._pending += 1
            self._sentences.put_nowait(sentence)

    def stop(self) -> None:
        self._generation += 1
        while not self._sentences.empty():
            self._sentences.get_nowait()
        self._pending = 0
        self.player.stop()

    def preload(self) -> None:
        engine, _ = resolve_voice(self.settings_getter()["voice"])
        quality = self.settings_getter()["voice"].get("kokoro_quality", "int8")
        threading.Thread(target=self._safe_preload, args=(quality,), daemon=True).start()

    def _safe_preload(self, quality: str) -> None:
        try:
            self.kokoro._load(quality)
        except Exception as exc:
            log.warning("kokoro preload failed: %s", exc)

    def _drained(self) -> None:
        if self._pending == 0:
            self._on_drained()

    async def _synth(self, text: str) -> np.ndarray:
        voice_settings = self.settings_getter()["voice"]
        engine, voice = resolve_voice(voice_settings)
        speed = float(voice_settings.get("speed", 1.0))
        quality = voice_settings.get("kokoro_quality", "int8")
        if engine == "edge":
            try:
                return await edge_synth(text, voice, speed)
            except Exception as exc:
                log.warning("edge-tts failed (%s); falling back to Kokoro", exc)
                voice = FALLBACK_KOKORO
        return await asyncio.to_thread(self.kokoro.synth, text, voice, speed, quality)

    async def _work(self) -> None:
        while True:
            text = await self._sentences.get()
            gen = self._generation
            try:
                clip = await self._synth(text)
            except Exception:
                log.exception("speech synthesis failed")
                clip = None
            if gen != self._generation:
                continue  # stopped while synthesising
            if clip is not None and clip.size:
                self.player.enqueue(clip)  # enqueue before decrementing so `busy` never blips false
            self._pending = max(0, self._pending - 1)
            if (clip is None or not clip.size) and self._pending == 0 and not self.player.playing:
                self._drained()
