from __future__ import annotations

import numpy as np

from jarvis.audio.clap import FRAME
from jarvis.audio.listen import UtteranceRecorder
from jarvis.voice.text import SentenceChunker, clean_for_speech
from jarvis.voice.tts import resolve_voice


def stream(chunker: SentenceChunker, text: str, step: int = 3) -> list[str]:
    out = []
    for i in range(0, len(text), step):
        out += chunker.feed(text[i : i + step])
    return out + chunker.flush()


def test_sentences_come_out_as_soon_as_they_end():
    c = SentenceChunker()
    assert c.feed("It is nineteen degrees in Bengaluru. ") == ["It is nineteen degrees in Bengaluru."]
    assert c.feed("No rain") == []
    assert c.flush() == ["No rain"]


def test_short_sentences_merge_and_markdown_is_stripped():
    out = stream(SentenceChunker(), "Sure. Here's the **plan**:\n- Book the [room](https://x.y)\n- Send `notes`")
    assert out[0].startswith("Sure. Here's the plan")
    assert "https" not in " ".join(out) and "**" not in " ".join(out) and "`" not in " ".join(out)
    assert out[-1] == "Send notes"


def test_code_blocks_are_not_read_aloud():
    assert clean_for_speech("Run this:\n```\npip install x\n```\nDone.") == "Run this:\n \nDone."


def test_resolve_voice_picks_engine():
    assert resolve_voice({"voice": "bm_george"}) == ("kokoro", "bm_george")
    assert resolve_voice({"voice": "en-IN-NeerjaNeural"}) == ("edge", "en-IN-NeerjaNeural")
    assert resolve_voice({"voice": "", "accent": "chinese"}) == ("edge", "en-HK-SamNeural")


def frames(level: float, seconds: float):
    rng = np.random.default_rng(1)
    for _ in range(int(seconds / 0.02)):
        yield (rng.standard_normal(FRAME) * level).astype(np.float32)


def feed_all(rec: UtteranceRecorder, chunks) -> str:
    status = "waiting"
    for f in chunks:
        status = rec.feed(f, float(np.sqrt(np.mean(f * f))), floor=0.001)
        if status in ("done", "timeout"):
            break
    return status


def test_recorder_times_out_on_silence():
    assert feed_all(UtteranceRecorder(timeout=1.0), frames(0.001, 2)) == "timeout"


def test_recorder_captures_speech_with_preroll_and_ends_on_quiet():
    rec = UtteranceRecorder(timeout=3.0)
    chunks = [*frames(0.001, 0.5), *frames(0.05, 1.0), *frames(0.001, 1.5)]
    assert feed_all(rec, chunks) == "done"
    seconds = rec.audio().size / 16000
    assert 1.5 < seconds < 2.2  # preroll + 1 s speech + ~0.7 s tail
    assert rec.speech_seconds >= 0.9
