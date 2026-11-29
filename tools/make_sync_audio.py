"""Generate original, synchronized per-stage audio cues for the technology demo."""
import math
import struct
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_RATE = 24000
DURATION = 15.0
EVENTS = ((3.0, 523.25), (6.0, 659.25), (9.0, 783.99), (12.0, 1046.5))


def synthesize(output: Path) -> None:
    total = round(SAMPLE_RATE * DURATION)
    samples = [0.0] * total
    for start, frequency in EVENTS:
        length = round(SAMPLE_RATE * 0.24)
        offset = round(SAMPLE_RATE * start)
        for i in range(length):
            t = i / SAMPLE_RATE
            envelope = min(1.0, i / (SAMPLE_RATE * 0.008)) * max(0.0, 1.0 - i / length) ** 2
            value = (math.sin(2 * math.pi * frequency * t) + 0.22 * math.sin(2 * math.pi * frequency * 2.01 * t)) * envelope * 0.36
            if offset + i < total:
                samples[offset + i] += value
    pcm = b"".join(struct.pack("<h", max(-32768, min(32767, round(x * 32767)))) for x in samples)
    output.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)


if __name__ == "__main__":
    target = ROOT / "assets" / "pipeline-sync.wav"
    synthesize(target)
    print(target)
