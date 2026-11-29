"""Small, dependency-free PCM WAV timeline mixer.

All times are seconds on one shared sample clock. Inputs must have matching
sample rate, channel count, and uncompressed PCM encoding. Mixing is chunked to
bound working memory; output is saturated to the selected PCM integer range.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import json
import struct
import wave
from pathlib import Path
from typing import Iterable, Sequence

MAX_TRACKS = 128
MAX_DURATION_SECONDS = 3600.0
MAX_CHUNK_FRAMES = 65536


@dataclass(frozen=True)
class AudioTrack:
    """A WAV clip placed on the timeline."""
    path: str | Path
    offset: float = 0.0
    gain: float = 1.0
    fade_in: float = 0.0
    fade_out: float = 0.0
    name: str = ""

    def __post_init__(self) -> None:
        for label, value in (("offset", self.offset), ("gain", self.gain),
                             ("fade_in", self.fade_in), ("fade_out", self.fade_out)):
            if not math.isfinite(value) or value < 0:
                raise ValueError(f"{label} must be finite and non-negative")


@dataclass(frozen=True)
class SoundEvent:
    """An explicitly timed sound event backed by a local WAV file."""
    time: float
    path: str | Path
    gain: float = 1.0
    name: str = ""

    def __post_init__(self) -> None:
        if not math.isfinite(self.time) or self.time < 0:
            raise ValueError("event time must be finite and non-negative")
        if not math.isfinite(self.gain) or self.gain < 0:
            raise ValueError("event gain must be finite and non-negative")

    def as_track(self) -> AudioTrack:
        return AudioTrack(self.path, self.time, self.gain, name=self.name)


def _limits(width: int) -> tuple[int, int]:
    if width == 1:
        return 0, 255
    bits = width * 8
    return -(1 << (bits - 1)), (1 << (bits - 1)) - 1


def _decode(data: bytes, width: int) -> list[int]:
    if width == 1:
        return [b - 128 for b in data]
    if width == 2:
        n = len(data) // 2
        return list(struct.unpack("<" + "h" * n, data))
    if width == 3:
        values = []
        for i in range(0, len(data), 3):
            x = data[i] | data[i + 1] << 8 | data[i + 2] << 16
            values.append(x - (1 << 24) if x & (1 << 23) else x)
        return values
    if width == 4:
        n = len(data) // 4
        return list(struct.unpack("<" + "i" * n, data))
    raise ValueError(f"unsupported PCM sample width: {width} bytes")


def _encode(values: Sequence[float], width: int) -> bytes:
    low, high = _limits(width)
    integers = [max(low, min(high, int(round(x)))) for x in values]
    if width == 1:
        return bytes(x + 128 for x in integers)
    if width == 2:
        return struct.pack("<" + "h" * len(integers), *integers)
    if width == 3:
        out = bytearray()
        for x in integers:
            x &= 0xFFFFFF
            out.extend((x & 255, (x >> 8) & 255, (x >> 16) & 255))
        return bytes(out)
    if width == 4:
        return struct.pack("<" + "i" * len(integers), *integers)
    raise ValueError(f"unsupported PCM sample width: {width} bytes")


def mix_wav(tracks: Iterable[AudioTrack], output: str | Path, *,
            sample_rate: int | None = None, channels: int | None = None,
            sample_width: int | None = None, duration: float | None = None,
            chunk_frames: int = 8192) -> dict[str, int | float]:
    """Mix tracks to PCM WAV. Returns measured output metadata.

    Track offsets and fades are rounded to the nearest sample. If duration is
    omitted, output ends at the latest clip end. Samples are summed in float
    precision and saturated, never wrapped, at the PCM limits.
    """
    items = list(tracks)
    if not items:
        raise ValueError("at least one track is required")
    if len(items) > MAX_TRACKS:
        raise ValueError(f"at most {MAX_TRACKS} tracks are supported")
    if chunk_frames <= 0 or chunk_frames > MAX_CHUNK_FRAMES:
        raise ValueError(f"chunk_frames must be between 1 and {MAX_CHUNK_FRAMES}")
    readers = []
    try:
        for track in items:
            reader = wave.open(str(track.path), "rb")
            if reader.getcomptype() != "NONE":
                reader.close()
                raise ValueError(f"{track.path}: only uncompressed PCM WAV is supported")
            readers.append(reader)
        base = readers[0]
        rate = base.getframerate() if sample_rate is None else sample_rate
        ch = base.getnchannels() if channels is None else channels
        width = base.getsampwidth() if sample_width is None else sample_width
        if rate <= 0 or ch <= 0 or width not in (1, 2, 3, 4):
            raise ValueError("invalid output WAV format")
        lengths = []
        offsets = []
        for track, reader in zip(items, readers):
            if reader.getframerate() != rate or reader.getsampwidth() != width:
                raise ValueError("all tracks must match output sample rate and sample width")
            if reader.getnchannels() not in (1, 2) or ch not in (1, 2):
                raise ValueError("only mono and stereo WAV tracks are supported")
            offsets.append(round(track.offset * rate))
            lengths.append(reader.getnframes())
        inferred = max((o + n for o, n in zip(offsets, lengths)), default=0)
        if duration is not None and (not math.isfinite(duration) or duration < 0 or duration > MAX_DURATION_SECONDS):
            raise ValueError(f"duration must be finite and between 0 and {MAX_DURATION_SECONDS} seconds")
        total_frames = round(duration * rate) if duration is not None else inferred
        if total_frames > MAX_DURATION_SECONDS * rate:
            raise ValueError(f"output duration exceeds {MAX_DURATION_SECONDS} seconds")
        out_path = Path(output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        low, high = _limits(width)
        clipped_sample_count = 0
        with wave.open(str(out_path), "wb") as writer:
            writer.setnchannels(ch)
            writer.setsampwidth(width)
            writer.setframerate(rate)
            for start in range(0, total_frames, chunk_frames):
                count = min(chunk_frames, total_frames - start)
                mixed = [0.0] * (count * ch)
                for track, reader, offset, length in zip(items, readers, offsets, lengths):
                    local = start - offset
                    if local >= length or local + count <= 0:
                        continue
                    first = max(0, local)
                    last = min(length, local + count)
                    reader.setpos(first)
                    raw = reader.readframes(last - first)
                    samples = _decode(raw, width)
                    dest_frame = offset + first - start
                    for frame in range(last - first):
                        position = first + frame
                        factor = track.gain
                        if track.fade_in:
                            factor *= min(1.0, position / max(1, round(track.fade_in * rate)))
                        if track.fade_out:
                            fade_start = length - round(track.fade_out * rate)
                            if position >= fade_start:
                                factor *= max(0.0, (length - 1 - position) / max(1, length - fade_start - 1))
                        src_channels = reader.getnchannels()
                        dst = (dest_frame + frame) * ch
                        src = frame * src_channels
                        if src_channels == ch:
                            for c in range(ch):
                                mixed[dst + c] += samples[src + c] * factor
                        elif src_channels == 1:
                            value = samples[src] * factor
                            mixed[dst] += value
                            mixed[dst + 1] += value
                        else:
                            mixed[dst] += ((samples[src] + samples[src + 1]) / 2) * factor
                clip_low, clip_high = (-128, 127) if width == 1 else _limits(width)
                clipped_sample_count += sum(1 for x in mixed if x < clip_low or x > clip_high)
                # 8-bit PCM is unsigned on disk, but decoded values are centered.
                if width == 1:
                    centered = [max(-128, min(127, int(round(x)))) + 128 for x in mixed]
                    writer.writeframesraw(bytes(centered))
                else:
                    writer.writeframesraw(_encode(mixed, width))
        return {"sample_rate": rate, "channels": ch, "sample_width": width,
                "frames": total_frames, "duration": total_frames / rate,
                "tracks": len(items), "clipped_sample_count": clipped_sample_count}
    finally:
        for reader in readers:
            reader.close()


def mix_events(events: Iterable[SoundEvent], output: str | Path, **kwargs):
    """Mix timed local-WAV sound events using the same timeline clock."""
    return mix_wav((event.as_track() for event in events), output, **kwargs)


def mix_manifest(manifest: str | Path | dict, output: str | Path, **kwargs):
    """Mix a JSON/object manifest: {"tracks": [{path, offset, gain, fade_in, fade_out, name}]}.

    Relative audio paths resolve from the manifest's directory. Only local WAV
    inputs are accepted; no network fetching or implicit asset lookup occurs.
    """
    if isinstance(manifest, dict):
        data, root = manifest, Path.cwd()
    else:
        manifest_path = Path(manifest)
        data, root = json.loads(manifest_path.read_text(encoding="utf-8")), manifest_path.parent
    rows = data.get("tracks")
    if not isinstance(rows, list) or not rows:
        raise ValueError("manifest must contain a non-empty tracks list")
    if len(rows) > MAX_TRACKS:
        raise ValueError(f"at most {MAX_TRACKS} tracks are supported")
    tracks = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("path"), str):
            raise ValueError("each manifest track must have a string path")
        path = Path(row["path"])
        if not path.is_absolute():
            path = root / path
        tracks.append(AudioTrack(path, row.get("offset", 0), row.get("gain", 1),
                                 row.get("fade_in", 0), row.get("fade_out", 0), row.get("name", "")))
    return mix_wav(tracks, output, duration=data.get("duration"), **kwargs)


from .production import MixOptions, render_scene_audio

__all__ = ["AudioTrack", "SoundEvent", "mix_wav", "mix_events", "mix_manifest", "MixOptions", "render_scene_audio"]
