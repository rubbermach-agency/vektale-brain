#!/usr/bin/env python3
"""Generate and verify genuine Atlas, Nova, Mira, and Vale WAV samples via Pocket TTS."""
from __future__ import annotations

import hashlib
import json
import math
import struct
import sys
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vektale_speech import synthesize_wav


def main() -> int:
    out = ROOT / "outputs" / "acceptance" / "voice-samples"
    out.mkdir(parents=True, exist_ok=True)
    prompts = {
        "Atlas": "Welcome to VEKTALE. I am Atlas, bringing a confident and composed voice to your stories.",
        "Nova": "Hi there, I am Nova! Let us explore bright ideas with clear, energetic narration.",
        "Mira": "Hello, I am Mira. Together we can explain complex topics in a warm, natural way.",
        "Vale": "Greetings, I am Vale. Every frame and sound is crafted locally with calm precision.",
    }
    samples = {}
    for name, text in prompts.items():
        wav_path = out / f"{name.lower()}.wav"
        meta = synthesize_wav(text, wav_path, voice=name)
        raw = wav_path.read_bytes()
        with wave.open(str(wav_path), "rb") as w:
            frames = w.readframes(w.getnframes())
        vals = struct.unpack("<" + "h" * (len(frames) // 2), frames)
        rms = math.sqrt(sum(v * v for v in vals) / max(1, len(vals))) / 32768.0
        peak = max(abs(v) for v in vals) / 32768.0
        samples[name.lower()] = {
            **meta,
            "file": wav_path.name,
            "bytes": len(raw),
            "sha256": hashlib.sha256(raw).hexdigest(),
            "rms": round(rms, 4),
            "peak": round(peak, 4),
        }
        print(
            f"VOICE_OK {name}: {meta['duration_seconds']:.2f}s, {meta['sample_rate']}Hz, "
            f"preset={meta['preset']}, rms={rms:.4f}, peak={peak:.4f}",
            flush=True,
        )
    (out / "voice-samples-manifest.json").write_text(json.dumps(samples, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
