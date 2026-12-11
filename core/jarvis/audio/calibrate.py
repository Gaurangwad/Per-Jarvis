"""One-time clap calibration: 30 s of room noise, then 5 double-claps.

    uv run python -m jarvis.audio.calibrate            # full run
    uv run python -m jarvis.audio.calibrate --noise 10 # shorter noise sample

Measures the room's noise floor and your claps' loudness, high-frequency share
and flatness, then writes thresholds to settings.json ("clap"). Stop the core
first (it holds the mic) or run this while it's off.
"""

from __future__ import annotations

import argparse
import sys

import numpy as np

from ..config import Settings
from .clap import FRAME, FRAME_SEC, SAMPLE_RATE, ClapConfig, ClapDetector, frame_features


def record(seconds: float, device=None) -> np.ndarray:
    import sounddevice as sd

    audio = sd.rec(int(seconds * SAMPLE_RATE), samplerate=SAMPLE_RATE, channels=1, dtype="float32", device=device)
    sd.wait()
    return audio[:, 0]


def frame_rms(audio: np.ndarray) -> np.ndarray:
    n = len(audio) // FRAME
    f = audio[: n * FRAME].reshape(n, FRAME).astype(np.float64)
    return np.sqrt((f * f).mean(axis=1))


def clap_frames(audio: np.ndarray, floor: float) -> list[np.ndarray]:
    """Peak frames of the two loudest separate transients in a take."""
    rms = frame_rms(audio)
    picks: list[int] = []
    for i in np.argsort(rms)[::-1]:
        if rms[i] < floor * 4:
            break
        if all(abs(i - j) > 0.12 / FRAME_SEC for j in picks):
            picks.append(int(i))
        if len(picks) == 2:
            break
    return [audio[i * FRAME : (i + 1) * FRAME] for i in sorted(picks)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--noise", type=float, default=30.0, help="seconds of room noise (default 30)")
    ap.add_argument("--takes", type=int, default=5)
    args = ap.parse_args()

    settings = Settings()
    device = settings.get()["voice"].get("input_device")

    input(f"Stay quiet for {args.noise:.0f} s so I can hear the room. Press Enter to start...")
    noise = record(args.noise, device)
    floor = max(float(np.median(frame_rms(noise))), ClapConfig.min_floor)
    print(f"  noise floor: {floor:.5f}")

    ratios, hfs, flats, takes = [], [], [], []
    for k in range(1, args.takes + 1):
        input(f"Take {k}/{args.takes}: press Enter, then double-clap within 3 s...")
        take = record(3.0, device)
        found = clap_frames(take, floor)
        if len(found) < 2:
            print("  didn't hear two claps; skipping this take")
            continue
        takes.append(take)
        for f in found:
            rms, hf, flat = frame_features(f)
            ratios.append(rms / floor)
            hfs.append(hf)
            flats.append(flat)
        print("  got it")

    if len(ratios) < 4:
        print("Not enough claps heard. Try again closer to the mic.")
        return 1

    cfg = ClapConfig(
        ratio=float(np.clip(min(ratios) * 0.5, 4.0, 20.0)),
        hf_min=float(np.clip(min(hfs) - 0.1, 0.3, 0.7)),
        flatness_min=float(np.clip(min(flats) * 0.7, 0.05, 0.3)),
    )
    # Check the new thresholds against what we just recorded.
    hits = 0
    for take in takes:
        det = ClapDetector(cfg)
        signal = np.concatenate([noise[: SAMPLE_RATE * 2], take])
        for i in range(len(signal) // FRAME):
            if "wake" in det.feed(signal[i * FRAME : (i + 1) * FRAME], i * FRAME_SEC):
                hits += 1
                break
    false_alarms = 0
    det = ClapDetector(cfg)
    for i in range(len(noise) // FRAME):
        false_alarms += det.feed(noise[i * FRAME : (i + 1) * FRAME], i * FRAME_SEC).count("wake")

    settings.update({"clap": {"ratio": round(cfg.ratio, 2), "hf_min": round(cfg.hf_min, 3),
                              "flatness_min": round(cfg.flatness_min, 3)}})
    print(f"\nSaved: ratio {cfg.ratio:.1f}x floor, hf >= {cfg.hf_min:.2f}, flatness >= {cfg.flatness_min:.2f}")
    print(f"Replay check: {hits}/{len(takes)} double-claps detected, {false_alarms} false wakes in room noise.")
    print("Fine-tune later with the clap sensitivity setting (1-10).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
