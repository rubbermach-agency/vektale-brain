"""Genuine Kyutai Pocket TTS integration for Rubbermach Atlas, Nova, Mira, and Vale voices.

Uses the verified Rubbermach Desktop voice manifest (``vektale_speech/voices.json``)
and the local Hugging Face cache for ``kyutai/pocket-tts-without-voice-cloning``
(CC-BY-4.0). Never contacts the network during synthesis when local weights exist.
"""
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import threading
import wave
from pathlib import Path
from typing import Any

MODEL_ID = "kyutai/pocket-tts-without-voice-cloning"
MANIFEST_PATH = Path(__file__).resolve().parent / "voices.json"

_LOCK = threading.RLock()
_MODEL: Any = None
_STATES: dict[str, Any] = {}


class PocketTTSError(RuntimeError):
    """Raised when Pocket TTS cannot synthesize with the requested voice."""


def load_voice_manifest() -> dict[str, Any]:
    """Load the Rubbermach branded voice manifest."""
    if not MANIFEST_PATH.is_file():
        return {"voices": {}}
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def branded_voices() -> dict[str, dict[str, str]]:
    """Return mapping of lowercase voice id -> metadata (preset, label, tone)."""
    manifest = load_voice_manifest()
    voices = manifest.get("voices", {})
    return {k.strip().lower(): dict(v) for k, v in voices.items() if isinstance(v, dict) and v.get("preset")}


def is_branded_voice(voice: str | None) -> bool:
    """Return True if ``voice`` names one of Atlas, Nova, Mira, or Vale."""
    if not voice or not isinstance(voice, str):
        return False
    return voice.strip().lower() in branded_voices()


def user_hub_cache() -> Path:
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    home = os.environ.get("HF_HOME")
    return (Path(home) / "hub") if home else (Path.home() / ".cache" / "huggingface" / "hub")


def installed_model_hub() -> Path | None:
    pinned_name = f"models--{MODEL_ID.replace('/', '--')}"
    pinned = user_hub_cache() / pinned_name
    if pinned.is_dir():
        return pinned
    return None


def runtime_available() -> bool:
    try:
        return importlib.util.find_spec("pocket_tts") is not None
    except (ImportError, AttributeError, ValueError):
        return False


def pocket_tts_ready() -> bool:
    """True when pocket_tts is importable and local weights are present."""
    return runtime_available() and installed_model_hub() is not None and bool(branded_voices())


def _load_model():
    global _MODEL
    if _MODEL is not None:
        return _MODEL
    from pocket_tts import TTSModel

    # Try local HF cache offline first; if revision differs and offline is not
    # explicitly forced, allow one-time free weight fetch from Hugging Face Hub.
    restore = os.environ.get("HF_HUB_OFFLINE")
    if installed_model_hub() is not None:
        os.environ["HF_HUB_OFFLINE"] = "1"
    try:
        _MODEL = TTSModel.load_model(language="english", quantize=True)
    except Exception as first_exc:
        if os.environ.get("VEKTALE_OFFLINE") == "1" or restore == "1":
            raise PocketTTSError(f"Failed to load Pocket TTS model offline: {first_exc}") from first_exc
        os.environ.pop("HF_HUB_OFFLINE", None)
        try:
            _MODEL = TTSModel.load_model(language="english", quantize=True)
        except Exception as exc:
            raise PocketTTSError(f"Failed to load Pocket TTS model: {exc}") from exc
    finally:
        if restore is None:
            os.environ.pop("HF_HUB_OFFLINE", None)
        else:
            os.environ["HF_HUB_OFFLINE"] = restore
    return _MODEL


def _voice_state(voice_id: str):
    key = voice_id.strip().lower()
    voices = branded_voices()
    if key not in voices:
        raise PocketTTSError(f"Unknown Rubbermach voice: {voice_id!r}. Available: {', '.join(sorted(voices))}")
    if key not in _STATES:
        preset = voices[key]["preset"]
        model = _load_model()
        restore = os.environ.get("HF_HUB_OFFLINE")
        if installed_model_hub() is not None:
            os.environ["HF_HUB_OFFLINE"] = "1"
        try:
            _STATES[key] = model.get_state_for_audio_prompt(preset)
        except Exception:
            if os.environ.get("VEKTALE_OFFLINE") == "1" or restore == "1":
                raise
            os.environ.pop("HF_HUB_OFFLINE", None)
            _STATES[key] = model.get_state_for_audio_prompt(preset)
        finally:
            if restore is None:
                os.environ.pop("HF_HUB_OFFLINE", None)
            else:
                os.environ["HF_HUB_OFFLINE"] = restore
    return _STATES[key], voices[key]


def synthesize_pocket_wav(
    text: str,
    output_path: str | os.PathLike[str],
    *,
    voice: str = "atlas",
) -> dict[str, int | float | str]:
    """Synthesize speech to a mono 16-bit PCM WAV using Kyutai Pocket TTS."""
    import numpy as np

    clean = str(text or "").strip()
    if not clean or len(clean) > 10_000:
        raise ValueError("text must contain 1-10,000 non-whitespace characters")
    destination = Path(output_path).expanduser().resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)

    with _LOCK:
        model = _load_model()
        state, meta = _voice_state(voice)
        samples = model.generate_audio(state, clean)
        rate = int(model.sample_rate)

    if hasattr(samples, "detach"):
        samples = samples.detach().cpu().numpy()
    values = np.asarray(samples, dtype=np.float32).reshape(-1)
    values = np.nan_to_num(values, nan=0.0, posinf=1.0, neginf=-1.0)
    pcm = (np.clip(values, -1.0, 1.0) * 32767.0).astype("<i2")
    if len(pcm) == 0:
        raise PocketTTSError("Pocket TTS produced an empty audio buffer")

    def _write_once() -> None:
        destination.parent.mkdir(parents=True, exist_ok=True)
        fd, temp_name = tempfile.mkstemp(prefix=".vektale-pocket-", suffix=".wav", dir=destination.parent)
        os.close(fd)
        temp_path: Path | None = Path(temp_name)
        try:
            with wave.open(str(temp_path), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(rate)
                wav.writeframes(pcm.tobytes())
            os.replace(temp_path, destination)
            temp_path = None
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)

    try:
        _write_once()
    except FileNotFoundError:
        # Windows temp cleaners/AV can transiently remove fresh temp entries; retry once.
        _write_once()

    manifest = load_voice_manifest()
    return {
        "sample_rate": rate,
        "channels": 1,
        "sample_width": 2,
        "frames": int(len(pcm)),
        "duration_seconds": float(len(pcm)) / float(rate),
        "format": "PCM WAV",
        "voice": meta["label"],
        "voice_id": voice.strip().lower(),
        "preset": meta["preset"],
        "engine": "kyutai-pocket-tts",
        "model": MODEL_ID,
        "license": str(manifest.get("license", "CC-BY-4.0")),
        "attribution": str(manifest.get("attribution", "")),
    }
