#!/usr/bin/env python3
"""Transcribe WAV files with faster-whisper to verify intelligible speech (dev check)."""
import sys
import wave

import numpy as np
from faster_whisper import WhisperModel


def load(path: str) -> np.ndarray:
    with wave.open(path) as w:
        audio = np.frombuffer(w.readframes(w.getnframes()), np.int16).astype(np.float32) / 32768
        rate, channels = w.getframerate(), w.getnchannels()
    if channels > 1:
        audio = audio.reshape(-1, channels).mean(axis=1)
    return np.interp(np.arange(0, len(audio), rate / 16000), np.arange(len(audio)), audio).astype(np.float32)


model = WhisperModel("tiny.en", compute_type="int8")
for path in sys.argv[1:]:
    segments, _ = model.transcribe(load(path))
    print(f"{path} | {' '.join(s.text.strip() for s in segments)}", flush=True)
