"""Offline speech synthesis for VEKTALE (Kyutai Pocket TTS + Windows SAPI fallback).

Branded Rubbermach voices (Atlas, Nova, Mira, Vale) use Kyutai Pocket TTS
(CC-BY-4.0, ``kyutai/pocket-tts-without-voice-cloning``) from the local Hugging
Face cache. Windows System.Speech (SAPI) remains available for system voices
and fallback.
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import wave
from pathlib import Path

from .pocket_tts_engine import (
    PocketTTSError,
    branded_voices,
    is_branded_voice,
    load_voice_manifest,
    pocket_tts_ready,
    synthesize_pocket_wav,
)


class SpeechSynthesisError(RuntimeError):
    """Raised when offline speech synthesis cannot be completed."""


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def synthesize_wav(
    text: str,
    output_path: str | os.PathLike[str],
    *,
    voice: str | None = None,
    rate: int = 0,
    volume: int = 100,
) -> dict[str, int | float | str]:
    """Synthesize text to a PCM WAV using an installed Windows SAPI voice.

    Args:
        text: Text to speak. Must contain 1-10,000 non-whitespace characters.
        output_path: Destination WAV path.
        voice: Optional exact installed voice name, for example ``Microsoft Zira Desktop``.
        rate: SAPI speaking rate in [-10, 10].
        volume: SAPI volume in [0, 100].

    Returns metadata for the generated mono, 16-bit PCM WAV.
    """
    if not isinstance(text, str) or not text.strip() or len(text) > 10_000:
        raise ValueError("text must contain 1-10,000 non-whitespace characters")
    if is_branded_voice(voice):
        if not pocket_tts_ready():
            raise SpeechSynthesisError(
                f"Rubbermach voice {voice!r} requires pocket-tts and local weights "
                "(kyutai/pocket-tts-without-voice-cloning)."
            )
        try:
            return synthesize_pocket_wav(text, output_path, voice=str(voice))
        except PocketTTSError as exc:
            raise SpeechSynthesisError(str(exc)) from exc
    if os.name != "nt":
        raise SpeechSynthesisError("Windows SAPI synthesis is available only on Windows")
    if not -10 <= rate <= 10:
        raise ValueError("rate must be in [-10, 10]")
    if not 0 <= volume <= 100:
        raise ValueError("volume must be in [0, 100]")

    destination = Path(output_path).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Use a sibling temporary file so a failed SAPI call never leaves a partial
    # file masquerading as a completed utterance.
    temp_path: Path | None = None
    try:
        fd, temp_name = tempfile.mkstemp(prefix=".vektale-tts-", suffix=".wav", dir=destination.parent)
        os.close(fd)
        temp_path = Path(temp_name)
        script = (
            "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Speech; "
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            f"$s.Rate={rate}; $s.Volume={volume}; "
        )
        if voice is not None:
            if not voice.strip() or len(voice) > 256:
                raise ValueError("voice must contain 1-256 characters")
            script += f"$s.SelectVoice({_ps_quote(voice)}); "
        script += (
            f"$s.SetOutputToWaveFile({_ps_quote(str(temp_path))}); "
            f"$s.Speak({_ps_quote(text)}); $s.Dispose()"
        )
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        if result.returncode != 0:
            raise SpeechSynthesisError((result.stderr or result.stdout).strip() or "Windows SAPI failed")
        with wave.open(str(temp_path), "rb") as wav:
            if wav.getcomptype() != "NONE" or wav.getsampwidth() != 2 or wav.getnchannels() != 1:
                raise SpeechSynthesisError("SAPI returned an unexpected WAV format")
            metadata: dict[str, int | float | str] = {
                "sample_rate": wav.getframerate(),
                "channels": wav.getnchannels(),
                "sample_width": wav.getsampwidth(),
                "frames": wav.getnframes(),
                "duration_seconds": wav.getnframes() / wav.getframerate(),
                "format": "PCM WAV",
                "voice": voice or "system default",
            }
        if metadata["frames"] == 0:
            raise SpeechSynthesisError("SAPI produced an empty WAV")
        os.replace(temp_path, destination)
        temp_path = None
        return metadata
    except subprocess.TimeoutExpired as exc:
        raise SpeechSynthesisError("Windows SAPI synthesis timed out") from exc
    except FileNotFoundError as exc:
        raise SpeechSynthesisError("PowerShell or Windows SAPI is unavailable") from exc
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


CALIBRATION_TEXT = "Clear words carry useful facts at a steady, natural pace."


def measure_words_per_second(*, voice: str | None = None) -> dict[str, int | float | str]:
    """Measure the selected installed SAPI voice using a short local calibration phrase."""
    words = len(CALIBRATION_TEXT.split())
    with tempfile.TemporaryDirectory(prefix="vektale-voice-rate-") as directory:
        wav_path = Path(directory) / "calibration.wav"
        metadata = synthesize_wav(CALIBRATION_TEXT, wav_path, voice=voice)
    duration = float(metadata["duration_seconds"])
    if not duration > 0:
        raise SpeechSynthesisError("Voice calibration produced no measurable speech")
    return {
        "voice": str(metadata["voice"]),
        "calibration_words": words,
        "calibration_seconds": duration,
        "words_per_second": words / duration,
        "sample_text": CALIBRATION_TEXT,
    }


__all__ = [
    "SpeechSynthesisError",
    "PocketTTSError",
    "synthesize_wav",
    "synthesize_pocket_wav",
    "measure_words_per_second",
    "branded_voices",
    "is_branded_voice",
    "load_voice_manifest",
    "pocket_tts_ready",
    "CALIBRATION_TEXT",
]
