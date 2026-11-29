"""Dependency-free public SDK. Runtime imports happen only on generation."""
from __future__ import annotations

from dataclasses import dataclass
import importlib.util
import math
from pathlib import Path
import re
from typing import Any

from .identity import identity_metadata

__version__ = "1.0.0"


@dataclass(frozen=True)
class GenerationRequest:
    prompt: str
    model: str = "feather-0.5b"
    duration: float = 15.0
    render: bool = False
    synthesize_narration: bool = False
    memes: bool = False
    connected: bool = False
    voice: str | None = None

    def __post_init__(self):
        if not isinstance(self.prompt, str) or not self.prompt.strip() or len(self.prompt) > 16000:
            raise ValueError("prompt must contain 1..16000 characters")
        if not isinstance(self.model, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}", self.model):
            raise ValueError("invalid local model identifier")
        if isinstance(self.duration, bool) or not isinstance(self.duration, (float, int)) or not math.isfinite(self.duration) or not 2 <= self.duration <= 15:
            raise ValueError("duration must be finite and between 2 and 15 seconds")
        if type(self.render) is not bool or type(self.synthesize_narration) is not bool or type(self.memes) is not bool or type(self.connected) is not bool:
            raise ValueError("render, synthesize_narration, memes, and connected must be booleans")
        if self.voice is not None and (not isinstance(self.voice, str) or not self.voice.strip() or len(self.voice) > 128):
            raise ValueError("voice must be None or a non-empty string")

    @classmethod
    def from_dict(cls, value: Any):
        if not isinstance(value, dict) or set(value) - set(cls.__dataclass_fields__):
            raise ValueError("expected request object with supported fields only")
        try:
            return cls(**value)
        except TypeError as exc:
            raise ValueError("prompt is required") from exc


def capabilities() -> dict:
    try:
        available = importlib.util.find_spec("tools.vektale_generate") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        available = False
    try:
        research_ok = importlib.util.find_spec("vektale.research") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        research_ok = False
    try:
        images_ok = importlib.util.find_spec("vektale.image_retrieval") is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        images_ok = False
    try:
        from vektale_speech import pocket_tts_ready
        pocket_ok = bool(pocket_tts_ready())
    except Exception:
        pocket_ok = False
    return {
        "identity": identity_metadata(),
        "sdk_version": __version__,
        "generation_adapter": "standalone packaged runtime" if available else "runtime unavailable",
        "runtime_discoverable": available,
        "runtime_dependencies_verified": available,
        "distribution_scope": "VEKTALE Brain 1.0 standalone CLI, Python SDK, loopback API, compiler, renderer, audio, and meme engine",
        "inference": "local Ollama or optional loopback llama-server Feather GGUF + Android llama.cpp JNI",
        "remote_inference": False,
        "model_weights_bundled": False,
        "model_manifest": "Feather local model; upstream model identity and license are documented in the official model card and technical documentation",
        "research": {"sdk_enabled": research_ok, "status": "integrated (opt-in connected Wikipedia/Wikidata)" if research_ok else "unavailable"},
        "images": {"sdk_enabled": images_ok, "status": "integrated (opt-in Wikimedia Commons/Openverse CC0/CC-BY/CC-BY-SA)" if images_ok else "unavailable"},
        "memes": {"sdk_enabled": True, "status": "on-demand contextual discovery, rights-gated retrieval, audio sync, and offline procedural/cache fallback"},
        "voices": {"pocket_tts_ready": pocket_ok, "branded_voices": ["Atlas", "Nova", "Mira", "Vale"], "fallback": "Windows SAPI / Android offline TTS"},
        "publication_ready": False,
        "publication_status": "owner license approval and final transitive artifact review required",
    }


class Brain:
    """Local generation adapter. Output and memory are confined to an owned root.

    Root is a trusted operator option, never accepted through the HTTP API.
    Existing generator creates each new artifact directory itself.
    """
    def __init__(self, root: str | Path = "brain-output"):
        self.root = Path(root).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def identity(self) -> dict[str, str]:
        """Return deterministic first-party identity metadata, independent of network/model state."""
        return identity_metadata()

    def generate(self, request: GenerationRequest, *, job_id: str | None = None) -> Path:
        from uuid import uuid4
        if not isinstance(request, GenerationRequest):
            raise TypeError("request must be GenerationRequest")
        job_id = job_id or uuid4().hex
        if not re.fullmatch(r"[a-f0-9]{32}", job_id):
            raise ValueError("invalid job identifier")
        target = self.root / job_id
        if target.exists() or target.is_symlink():
            raise ValueError("job output already exists")
        try:
            from tools.vektale_generate import generate
        except ImportError as exc:
            raise RuntimeError("Generation runtime unavailable. Run with the reviewed Vektale source checkout and its runtime dependencies installed.") from exc
        return generate(request.prompt, output_dir=target, model=request.model,
                        duration=request.duration, db_path=self.root / "experience.sqlite3",
                        render=request.render, synthesize_narration=request.synthesize_narration,
                        voice=request.voice, connected=request.connected,
                        memes=request.memes)


class MemeSDK:
    """Lazy facade for opt-in meme discovery, retrieval, captions and timeline."""
    def __init__(self, cache_dir: str | Path, **options):
        from ._meme_runtime import MemeSDK as _MemeSDK
        self._sdk = _MemeSDK(cache_dir, **options)

    def search(self, query: str, *, emotion: str = "", culture: str = "",
               context: str = "", discover: bool = False):
        """Search original reactions and cached assets, optionally discovering remotely.

        Remote discovery is explicit, remains disabled unless the SDK was
        constructed with ``enabled=True`` and ``offline=False``, and requires
        the separate image-retrieval runtime omitted from this distribution.
        """
        return self._sdk.search(query, emotion=emotion, culture=culture,
                                context=context, discover=discover)

    def select(self, results, asset_id: str):
        """Select an asset only from the supplied search results."""
        from ._meme_runtime import MemeSDK as _MemeSDK
        return _MemeSDK.select(results, asset_id)

    def retrieve(self, asset, *, rights=None):
        """Retrieve an asset subject to the underlying bounded cache and rights gate."""
        return self._sdk.retrieve(asset, rights=rights)

    @staticmethod
    def review_provider_asset(asset):
        """Check a discovered image's source/license/attribution metadata policy."""
        from ._meme_runtime import MemeSDK as _MemeSDK
        return _MemeSDK.review_provider_asset(asset)

    def search_audio(self, query: str, *, discover: bool = False):
        """Search local audio metadata or explicitly opt in to Openverse discovery."""
        return self._sdk.search_audio(query, discover=discover)

    def retrieve_audio(self, candidate):
        """Retrieve only a caller-selected audio candidate to the bounded cache."""
        return self._sdk.retrieve_audio(candidate)

    def add_user_asset(self, *args, **kwargs):
        return self._sdk.add_user_asset(*args, **kwargs)

    def pin(self, *args, **kwargs):
        return self._sdk.pin(*args, **kwargs)

    def unpin_project(self, *args, **kwargs):
        return self._sdk.unpin_project(*args, **kwargs)

    def caption(self, asset, text: str = "", *, locale: str = "en"):
        """Generate a bounded caption from supplied text or an original template."""
        return self._sdk.caption(asset, text, locale=locale)

    def timeline(self, asset, *, beat: float, video_duration: float,
                 duration: float = 1.6, caption: str = "", locale: str = "en",
                 position: str = "lower-right"):
        """Place a retrieved/procedural reaction within the video time bounds."""
        return self._sdk.timeline(asset, beat=beat, video_duration=video_duration,
                                  duration=duration, caption=caption,
                                  locale=locale, position=position)


def __getattr__(name: str):
    if name in {"MemeAsset", "MemeResult", "RightsVerification", "ReactionPlacement"}:
        from . import _meme_runtime as memes
        return getattr(memes, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["Brain", "GenerationRequest", "MemeSDK", "MemeAsset", "MemeResult",
           "RightsVerification", "ReactionPlacement", "capabilities"]
