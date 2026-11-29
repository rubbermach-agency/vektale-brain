"""Deterministic original instrumental loops for offline VEKTALE production.

These are synthesized from elementary oscillators and envelopes, not recordings,
commercial compositions, or downloaded samples. They provide a useful sonic bed,
not a claim of orchestral/live-musician fidelity. Per-project code/asset licensing
still requires maintainer review before redistribution.
"""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
import struct
import tempfile
import wave

ROOT = Path(__file__).resolve().parent.parent / "outputs" / "audio-cache" / "music"
SAMPLE_RATE = 24000
DURATION = 8.0

# Name, mood tags, tempo, root, scale intervals, timbre preset.
_STYLES = [
    ("cinematic", ("cinematic", "inspirational", "mysterious"), 82, 48, (0, 3, 5, 7, 10), "pad"),
    ("educational", ("educational", "calm"), 104, 60, (0, 2, 4, 7, 9), "pluck"),
    ("ambient", ("ambient", "calm"), 70, 53, (0, 2, 5, 7, 9), "pad"),
    ("electronic", ("electronic", "energetic", "mysterious"), 118, 45, (0, 3, 5, 7, 10), "pulse"),
    ("orchestral", ("orchestral", "cinematic", "inspirational"), 92, 50, (0, 2, 5, 7, 9), "strings"),
    ("lofi", ("lo-fi", "calm", "somber"), 78, 57, (0, 3, 5, 7, 10), "warm"),
    ("african-inspired", ("african-inspired", "uplifting", "rhythmic"), 108, 55, (0, 2, 5, 7, 9), "marimba"),
    ("playful", ("playful", "happy", "uplifting"), 124, 64, (0, 2, 4, 7, 11), "pluck"),
    ("suspense", ("suspense", "mysterious"), 76, 46, (0, 1, 5, 6, 10), "pulse"),
    ("calm-acoustic", ("acoustic", "calm", "peaceful"), 88, 57, (0, 2, 4, 7, 9), "strings"),
    ("science", ("science", "educational", "mysterious"), 100, 52, (0, 2, 4, 7, 11), "pulse"),
    ("somber", ("somber", "reflective"), 72, 50, (0, 2, 3, 7, 8), "warm"),
]


def music_inventory():
    """Return 24 distinct recipe records. WAVs are generated on first selection."""
    rows = []
    for style, moods, tempo, root, scale, timbre in _STYLES:
        for variation in range(2):
            ident = f"original-{style}-{variation + 1}"
            rows.append({"id": ident, "title": f"Original {style.replace('-', ' ').title()} {variation + 1}",
                         "moods": list(moods), "intensity": min(1., .25 + (tempo - 60) / 100 + variation * .08),
                         "category": style, "tempo_bpm": tempo + variation * 5, "root_midi": root + variation * 2,
                         "scale": list(scale), "timbre": timbre, "source": "original deterministic procedural synthesis",
                         "license_status": "no third-party samples; project redistribution terms pending maintainer review",
                         "path": str(ROOT / f"{ident}.wav")})
    return rows


def _midi_hz(note: int) -> float:
    return 440.0 * (2.0 ** ((note - 69) / 12.0))


def _waveform(t: float, freq: float, timbre: str, gate: float) -> float:
    phase = (t * freq) % 1.0
    if timbre in ("pluck", "marimba"):
        base = math.sin(2 * math.pi * phase) + .28 * math.sin(4 * math.pi * phase) + .12 * math.sin(6 * math.pi * phase)
        envelope = math.exp(-gate * (5.0 if timbre == "pluck" else 8.0))
        if timbre == "marimba":
            envelope *= .75 + .25 * math.sin(2 * math.pi * t * 7)
        return base * envelope
    if timbre in ("pulse",):
        return .58 * math.sin(2 * math.pi * phase) + .13 * math.sin(2 * math.pi * phase * 2)
    if timbre in ("strings", "pad", "warm"):
        return (math.sin(2 * math.pi * phase) + .28 * math.sin(2 * math.pi * phase * 2)
                + .1 * math.sin(2 * math.pi * phase * 3)) * (.88 + .12 * math.sin(2 * math.pi * .4 * t))
    return math.sin(2 * math.pi * phase)


def _generate(row: dict) -> Path:
    ROOT.mkdir(parents=True, exist_ok=True)
    target = ROOT / (row["id"] + ".wav")
    if target.is_symlink():
        raise ValueError("music cache path must not be a symlink")
    expected_frames = round(SAMPLE_RATE * DURATION)
    if target.is_file():
        try:
            with wave.open(str(target), "rb") as reader:
                if (reader.getnchannels(), reader.getsampwidth(), reader.getframerate(), reader.getnframes()) == (1, 2, SAMPLE_RATE, expected_frames):
                    return target
        except (wave.Error, EOFError):
            pass
    bpm = row["tempo_bpm"]
    beat = 60.0 / bpm
    scale = row["scale"]
    root = row["root_midi"]
    variation = int(row["id"].rsplit("-", 1)[-1])
    timbre = row["timbre"]
    count = expected_frames
    pcm = bytearray(count * 2)
    for i in range(count):
        t = i / SAMPLE_RATE
        barbeat = t / beat
        step = int(barbeat * 2) % 8
        bar = int(barbeat // 8)
        # A deterministic, non-repeating four-bar motif, rooted in a pentatonic/modal scale.
        degree = (step + bar * (1 + variation)) % len(scale)
        octave = 12 if (step in (2, 6) and bar % 2 == 1) else 0
        note = root + scale[degree] + octave
        local = (barbeat * 2) % 1
        gate = local
        melody = _waveform(t, _midi_hz(note), timbre, gate)
        bass_note = root - 12 + scale[(bar + step // 4) % len(scale)]
        bass = .22 * math.sin(2 * math.pi * _midi_hz(bass_note) * t)
        # Soft original pulse, not a sampled drum sound.
        pulse_phase = barbeat % 1
        pulse = .09 * math.exp(-pulse_phase * 20) * math.sin(2 * math.pi * (70 + 25 * math.exp(-pulse_phase * 15)) * t)
        # Crossfade at loop edge and guard against DC/clipping.
        edge = min(1.0, t / .04, (DURATION - t) / .18)
        value = (melody * .20 + bass + pulse) * max(0.0, edge)
        sample = max(-.88, min(.88, value))
        struct.pack_into("<h", pcm, i * 2, round(sample * 32767))
    with tempfile.NamedTemporaryFile(dir=ROOT, suffix=".wav", delete=False) as handle:
        temporary = Path(handle.name)
    try:
        with wave.open(str(temporary), "wb") as writer:
            writer.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
            writer.writeframes(pcm)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)
    return target


def select_music(music_id=None, mood="calm", intensity=.4):
    intensity = float(intensity)
    if not math.isfinite(intensity) or not 0 <= intensity <= 1:
        raise ValueError("music intensity must be between 0 and 1")
    rows = music_inventory()
    if music_id:
        matches = [row for row in rows if music_id in (row["id"], row["title"])]
        if not matches:
            raise ValueError(f"unknown music selection: {music_id}")
        chosen = matches[0]
    else:
        aliases = {"happy": "uplifting", "sad": "somber", "science": "science", "action": "energetic", "peaceful": "calm"}
        requested = aliases.get(str(mood).lower(), str(mood).lower())
        chosen = min(rows, key=lambda row: (0 if requested in row["moods"] else 1,
                                             abs(row["intensity"] - intensity), row["id"]))
    path = _generate(chosen)
    return {**chosen, "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "duration_seconds": DURATION}
