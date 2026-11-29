"""Opt-in on-demand humour assets, not a packaged copyrighted meme collection.

Search is lexical, not a claim of cultural authenticity or popularity. Original
reaction ideas work offline. Remote discovery delegates to the image SDK's free
allowlisted providers, and publication needs an explicit per-item rights review.
No provider ranking is described as current/trending without dated evidence.
Renderers must consume ReactionPlacement, draw procedural primitives, and retain
caption/attribution. This module does not claim to render a finished video.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import hashlib
import json
import math
from pathlib import Path
import re
import time
from typing import Protocol


def _words(text: str) -> set[str]:
    return set(re.findall(r"\w+", text.casefold()))


@dataclass(frozen=True)
class MemeAsset:
    id: str
    title: str
    meaning: str = ""
    emotion: str = ""
    culture: str = "international"
    aliases: tuple[str, ...] = ()
    contexts: tuple[str, ...] = ()
    kind: str = "procedural"
    path: str = ""
    sha256: str = ""
    source_url: str = ""
    license: str = ""
    attribution: str = ""
    provider: str = ""
    observed_at: str = ""
    # Populated only from actual provider metadata, never inferred from search.
    provider_asset: dict | None = None
    description: str = ""
    tags: tuple[str, ...] = ()
    license_url: str = ""


@dataclass(frozen=True)
class RightsVerification:
    asset_id: str
    source_url: str
    license: str
    reviewer: str
    evidence: str
    derivatives_allowed: bool
    commercial_allowed: bool

    def permits(self, asset: MemeAsset) -> bool:
        return (self.asset_id == asset.id and self.source_url == asset.source_url
                and self.license == asset.license and bool(self.reviewer.strip())
                and bool(self.evidence.strip()) and self.derivatives_allowed
                and self.commercial_allowed)


@dataclass(frozen=True)
class MemeResult:
    status: str
    asset: MemeAsset | None = None
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class ReactionPlacement:
    asset: MemeAsset
    start: float
    duration: float
    caption: str
    position: str = "lower-right"
    # Procedural consumers draw original geometry, not recognizable templates.
    primitives: tuple[dict, ...] = ()


class DiscoveryBackend(Protocol):
    def search(self, query: str) -> list[MemeAsset]: ...
    def download(self, asset: MemeAsset) -> Path: ...


class _ImageBackend:
    def __init__(self, root: Path, user_agent: str, provider: str):
        try:
            from vektale.image_retrieval import ImageRetriever
        except ImportError as exc:
            raise RuntimeError(
                "Connected meme image discovery is not included in the standalone Brain SDK; "
                "use the full Vektale source runtime with its image-retrieval module"
            ) from exc
        self.client = ImageRetriever(root, enabled=True, user_agent=user_agent, provider=provider)

    def search(self, query: str) -> list[MemeAsset]:
        from vektale.image_retrieval import VisualRequirement
        from datetime import datetime, timezone
        rows = self.client.search(VisualRequirement(query, allow_raster=True), require_title_match=False)
        observed = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return [MemeAsset(a.id, a.title, meaning=a.description, kind="remote", source_url=a.source_url,
                          license=a.license, attribution=a.attribution,
                          provider=a.provider, observed_at=observed, provider_asset=asdict(a),
                          description=a.description, tags=a.tags, license_url=a.license_url)
                for a in rows]

    def download(self, asset: MemeAsset) -> Path:
        from vektale.image_retrieval import ImageAsset
        # Compatibility bridge until the safe image downloader's public API lands.
        operation = getattr(self.client, "download", None) or self.client._download
        image = operation(ImageAsset(**(asset.provider_asset or {})))
        return self.client.root / image.path


_ORIGINALS = (
    MemeAsset("reaction:small-victory", "Small victory", "relief after a difficult task", "joy", "international", ("finally", "win", "celebrate"), ("payoff", "success")),
    MemeAsset("reaction:patient-pause", "Patient pause", "a thoughtful pause at an unexpected claim", "disbelief", "international", ("wait", "really", "confused"), ("reveal", "awkward", "surprise")),
    MemeAsset("reaction:na-wa", "Na wa reaction", "surprise at an unexpected situation", "surprise", "Nigerian", ("na wa", "wahala", "abeg", "nigeria", "african", "pidgin"), ("reveal", "setback", "everyday humour")),
    MemeAsset("reaction:shared-laugh", "Shared laugh", "friends enjoying a harmless joke", "amusement", "African international", ("banter", "friends", "laugh"), ("payoff", "community", "humour")),
)


class MemeSDK:
    """Separate bounded media cache. Disabled means no discovery or retrieval I/O
    over the network, even if a supplied backend would otherwise allow it.
    Pins are saved-project references, persisted before cleanup. If pins consume
    the budget, new media is refused rather than evicting saved-project assets.
    Use one SDK owner per cache directory (no cross-process writer guarantee).
    """
    def __init__(self, cache_dir: str | Path, *, enabled: bool = False,
                 offline: bool = False, max_bytes: int = 20_000_000,
                 max_items: int = 40, max_age_seconds: float = 30 * 86400,
                 backend: DiscoveryBackend | None = None, user_agent: str = "",
                 max_audio_cache_bytes: int = 64 * 1024 * 1024,
                 provider: str = "commons"):
        if (max_bytes < 1 or max_items < 1 or not math.isfinite(max_age_seconds) or max_age_seconds < 0
                or isinstance(max_audio_cache_bytes, bool) or not isinstance(max_audio_cache_bytes, int)
                or max_audio_cache_bytes < 1):
            raise ValueError("invalid cache limits")
        self.root = Path(cache_dir).resolve()
        if Path(cache_dir).is_symlink():
            raise ValueError("symlink cache directory")
        self.enabled, self.offline = enabled, offline
        self.max_bytes, self.max_items, self.max_age = max_bytes, max_items, max_age_seconds
        self.backend, self.user_agent, self.provider = backend, user_agent, provider
        self.max_audio_cache_bytes = max_audio_cache_bytes
        self.records: dict = {}
        index = self.root / "index.json"
        if index.exists():
            if index.is_symlink() or index.stat().st_size > 1_000_000:
                raise ValueError("unsafe meme index")
            self.records = json.loads(index.read_text("utf-8"))
            if not isinstance(self.records, dict):
                raise ValueError("invalid meme index")
        for key, row in self.records.items():
            if not isinstance(row, dict) or not isinstance(row.get("pins"), list) or not isinstance(row.get("accessed"), (int, float)):
                raise ValueError("invalid cache record")
            asset = MemeAsset(**row["asset"])
            if asset.id != key or asset.path != asset.sha256 + ".png":
                raise ValueError("invalid cache identity")
            self._path(asset.path)
        self.cleanup()

    def _backend(self) -> DiscoveryBackend:
        if not self.enabled or self.offline:
            raise ValueError("network disabled")
        if self.backend is None:
            self.backend = _ImageBackend(self.root / "incoming", self.user_agent, self.provider)
        return self.backend

    def search_audio(self, query: str, *, discover: bool = False):
        """Search Openverse audio metadata; network search is explicitly opt-in."""
        try:
            from vektale_audio.openverse import OpenverseAudio
        except ImportError as exc:
            raise RuntimeError("Audio discovery is not included in this standalone Brain SDK") from exc
        client = OpenverseAudio(self.root / "audio", connected_opt_in=self.enabled and discover,
                                offline=self.offline, user_agent=self.user_agent,
                                max_cache_bytes=self.max_audio_cache_bytes)
        return client.search(query)

    def retrieve_audio(self, candidate):
        """Retrieve only a selected candidate into the separately bounded cache."""
        try:
            from vektale_audio.openverse import OpenverseAudio
        except ImportError as exc:
            raise RuntimeError("Audio retrieval is not included in this standalone Brain SDK") from exc
        client = OpenverseAudio(self.root / "audio", connected_opt_in=self.enabled,
                                offline=self.offline, user_agent=self.user_agent,
                                max_cache_bytes=self.max_audio_cache_bytes)
        return client.download(candidate)

    @staticmethod
    def review_provider_asset(asset: MemeAsset) -> RightsVerification | None:
        """Machine-check item metadata against supported Wikimedia CC policies."""
        if asset.kind != "remote" or asset.provider not in {"commons", "openverse"}:
            return None
        metadata = asset.provider_asset or {}
        source = asset.source_url
        license_url = str(metadata.get("license_url") or asset.license_url)
        attribution = asset.attribution.strip()
        try:
            from urllib.parse import urlsplit
            source = asset.source_url
            media_url = str(metadata.get("download_url") or "")
            source_parts = urlsplit(source)
            media_parts = urlsplit(media_url)
            if (metadata.get("id") != asset.id or metadata.get("provider") != asset.provider
                    or metadata.get("source_url") != source or metadata.get("license") != asset.license
                    or metadata.get("attribution") != asset.attribution
                    or source_parts.scheme != "https" or source_parts.hostname != "commons.wikimedia.org"
                    or source_parts.username or source_parts.password or source_parts.port not in (None, 443)
                    or media_parts.scheme != "https" or media_parts.hostname != "upload.wikimedia.org"
                    or media_parts.username or media_parts.password or media_parts.port not in (None, 443)
                    or asset.id != hashlib.sha256(media_url.encode()).hexdigest()):
                return None
            lp = urlsplit(license_url)
            match = re.fullmatch(
                r"/(licenses/(by|by-sa)/(1\.0|2\.0|2\.5|3\.0|4\.0)|publicdomain/zero/1\.0)/?",
                lp.path,
            ) if lp.scheme == "https" and lp.hostname == "creativecommons.org" and not lp.query and not lp.fragment else None
            license_name = ""
            if match:
                license_name = "CC0-1.0" if "publicdomain" in lp.path else f"CC-{match[2].upper()}-{match[3]}"
            supported = {"CC0-1.0", "CC-BY-1.0", "CC-BY-2.0", "CC-BY-2.5", "CC-BY-3.0",
                         "CC-BY-4.0", "CC-BY-SA-1.0", "CC-BY-SA-2.0", "CC-BY-SA-2.5",
                         "CC-BY-SA-3.0", "CC-BY-SA-4.0"}
            if license_name != asset.license or license_name not in supported or not attribution:
                return None
        except (TypeError, ValueError):
            return None
        return RightsVerification(asset.id, source, asset.license,
                                  "VEKTALE provider-metadata policy check",
                                  "Allowlisted Wikimedia source page; supported CC license URL and attribution present; per-item metadata preserved",
                                  True, True)

    def _save(self):
        self.root.mkdir(parents=True, exist_ok=True)
        target = self.root / "index.json"
        temporary = self.root / "index.tmp"
        if target.is_symlink() or temporary.is_symlink():
            raise ValueError("unsafe cache index")
        temporary.write_text(json.dumps(self.records, ensure_ascii=True), "utf-8")
        temporary.replace(target)

    def _path(self, name: str) -> Path:
        if not re.fullmatch(r"[a-f0-9]{64}\.png", name):
            raise ValueError("invalid cache path")
        path = self.root / name
        if path.is_symlink():
            raise ValueError("unsafe cache path")
        return path

    def cleanup(self):
        now = time.time()
        changed = False
        for key, row in list(self.records.items()):
            if not row.get("pins") and now - row["accessed"] > self.max_age:
                self._remove(key)
                changed = True
        def size():
            return sum(self._path(r["asset"]["path"]).stat().st_size
                       for r in self.records.values() if self._path(r["asset"]["path"]).exists())
        while len(self.records) > self.max_items or size() > self.max_bytes:
            available = [k for k, r in self.records.items() if not r.get("pins")]
            if not available:
                break  # Existing pins survive subsequently lowered configuration.
            self._remove(min(available, key=lambda k: self.records[k]["accessed"]))
            changed = True
        # Sweep only this module's content-addressed files, never arbitrary user files.
        referenced = {r["asset"]["path"] for r in self.records.values()}
        if self.root.exists():
            for file in self.root.glob("*.png"):
                if re.fullmatch(r"[a-f0-9]{64}\.png", file.name) and file.name not in referenced and not file.is_symlink():
                    file.unlink()
        if changed:
            self._save()

    def _remove(self, key):
        row = self.records.pop(key)
        name = row["asset"]["path"]
        if not any(r["asset"]["path"] == name for r in self.records.values()):
            self._path(name).unlink(missing_ok=True)

    def _cached(self, key: str) -> MemeAsset | None:
        row = self.records.get(key)
        if not row:
            return None
        asset = MemeAsset(**row["asset"])
        path = self._path(asset.path)
        if not path.exists() or path.stat().st_size > self.max_bytes:
            return None
        if hashlib.sha256(path.read_bytes()).hexdigest() != asset.sha256:
            return None
        return asset

    def search(self, query: str, *, emotion: str = "", culture: str = "",
               context: str = "", discover: bool = False) -> list[MemeAsset]:
        if not query.strip() or len(query) > 200:
            raise ValueError("provide a short search query")
        self.cleanup()
        candidates = list(_ORIGINALS)
        cached_assets = [a for key in self.records if (a := self._cached(key))]
        candidates.extend(cached_assets)
        cached_ids = {a.id for a in cached_assets}
        wanted = _words(query)
        def score(a):
            return len(wanted & _words(" ".join((a.title, a.meaning, a.emotion, a.culture,
                                                  a.description, *a.tags, *a.aliases, *a.contexts))))
        results = [a for a in candidates if score(a) and
                   (not emotion or _words(emotion) <= _words(a.emotion)) and
                   (not culture or _words(culture) <= _words(a.culture + " " + " ".join(a.aliases))) and
                   (not context or _words(context) <= _words(" ".join(a.contexts)))]
        results.sort(key=lambda a: (-score(a), 0 if a.id in cached_ids else 1, a.id))
        if discover and self.enabled and not self.offline:
            results.extend(self._backend().search(query))
        return list({a.id: a for a in results}.values())

    @staticmethod
    def select(results: list[MemeAsset], asset_id: str) -> MemeAsset:
        for asset in results:
            if asset.id == asset_id:
                return asset
        raise ValueError("selection must reference a search result")

    def retrieve(self, asset: MemeAsset, *, rights: RightsVerification | None = None) -> MemeResult:
        if asset in _ORIGINALS:
            return MemeResult("procedural", asset)
        cached = self._cached(asset.id)
        if cached:
            self.records[asset.id]["accessed"] = time.time()
            self._save()
            return MemeResult("cached", cached)
        if asset.kind != "remote":
            return MemeResult("unavailable", warnings=("Missing local asset",))
        if not self.enabled or self.offline:
            return MemeResult("offline")
        if not rights or not rights.permits(asset) or not asset.license or not asset.source_url:
            return MemeResult("rights_required", warnings=("Provider claims do not establish reuse rights",))
        try:
            incoming = self._backend().download(asset)
            return self._store(asset, incoming, asdict(rights))
        except (OSError, ValueError, TypeError, ImportError) as exc:
            return MemeResult("unavailable", warnings=(type(exc).__name__,))
        finally:
            # The underlying downloader's staging cache must not bypass our budget.
            staging = self.root / "incoming"
            if staging.is_dir() and not staging.is_symlink():
                for item in staging.iterdir():
                    if item.is_file() and not item.is_symlink():
                        item.unlink(missing_ok=True)

    def add_user_asset(self, path: str | Path, *, title: str, rights_confirmed: bool,
                       meaning: str = "", emotion: str = "", culture: str = "",
                       aliases: tuple[str, ...] = (), contexts: tuple[str, ...] = ()) -> MemeResult:
        if not rights_confirmed:
            return MemeResult("rights_required")
        source = Path(path)
        asset = MemeAsset("user:" + hashlib.sha256(str(source.resolve()).encode()).hexdigest(),
                          title[:200], meaning, emotion, culture, aliases, contexts, kind="user",
                          attribution="User-supplied asset, rights asserted by user")
        return self._store(asset, source, {"user_asserted": True})

    def _store(self, asset: MemeAsset, source: Path, rights: dict) -> MemeResult:
        from PIL import Image
        import io
        if source.is_symlink() or source.stat().st_size > min(self.max_bytes, 5_000_000):
            return MemeResult("cache_full")
        with Image.open(source) as image:
            n_frames = getattr(image, "n_frames", 1)
            if image.format not in {"PNG", "JPEG", "GIF"} or image.width * image.height > 8_000_000 or n_frames > 48:
                return MemeResult("unsupported")
            output = io.BytesIO()
            image.seek(0)
            image.convert("RGBA").save(output, "PNG")
        data = output.getvalue()
        self.cleanup()
        pinned = [r for r in self.records.values() if r.get("pins") and r["asset"]["id"] != asset.id]
        if len(data) > self.max_bytes or len(pinned) >= self.max_items or sum(self._path(r["asset"]["path"]).stat().st_size for r in pinned) + len(data) > self.max_bytes:
            return MemeResult("cache_full")
        digest = hashlib.sha256(data).hexdigest()
        if asset.id in self.records and self.records[asset.id].get("pins"):
            existing = self._cached(asset.id)
            if existing and existing.sha256 != digest:
                return MemeResult("pinned_conflict", warnings=("Saved-project asset cannot be replaced",))
        local = replace(asset, path=digest + ".png", sha256=digest)
        self.root.mkdir(parents=True, exist_ok=True)
        self._path(local.path).write_bytes(data)
        previous = self.records.get(asset.id, {})
        self.records[asset.id] = {"asset": asdict(local), "accessed": time.time(), "pins": previous.get("pins", []), "rights": rights}
        self._save()
        self.cleanup()
        return MemeResult("stored", local) if self._cached(asset.id) else MemeResult("cache_full")

    def pin(self, asset_id: str, project_id: str):
        if not project_id.strip() or not self._cached(asset_id):
            raise ValueError("pin requires an existing verified cached asset and project id")
        row = self.records[asset_id]
        row["pins"] = sorted(set(row["pins"]) | {project_id})
        self._save()

    def unpin_project(self, project_id: str):
        for row in self.records.values():
            row["pins"] = [p for p in row["pins"] if p != project_id]
        self._save()
        self.cleanup()

    @staticmethod
    def caption(asset: MemeAsset, text: str = "", *, locale: str = "en") -> str:
        if text:
            return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", text).split())[:180]
        if locale == "en-NG" and asset.id == "reaction:na-wa":
            return "Na wa o!"
        return {"reaction:small-victory": "Finally!", "reaction:patient-pause": "Wait a moment...",
                "reaction:na-wa": "Well, that was unexpected!", "reaction:shared-laugh": "We all know that feeling."}.get(asset.id, "")

    def timeline(self, asset: MemeAsset, *, beat: float, video_duration: float,
                 duration: float = 1.6, caption: str = "", locale: str = "en",
                 position: str = "lower-right") -> ReactionPlacement:
        if not all(math.isfinite(v) for v in (beat, video_duration, duration)) or video_duration <= 0 or beat < 0 or beat >= video_duration or not 0.2 <= duration <= 5:
            raise ValueError("invalid reaction timing")
        if position not in {"lower-right", "lower-left", "center"}:
            raise ValueError("invalid placement")
        primitives = ()
        if asset in _ORIGINALS:
            primitives = ({"shape": "circle", "role": "face", "fill": "#FFD166"},
                          {"shape": "eyes", "emotion": asset.emotion},
                          {"shape": "mouth", "emotion": asset.emotion})
        elif not self._cached(asset.id):
            raise ValueError("retrieve asset before placing it")
        return ReactionPlacement(asset, beat, min(duration, video_duration - beat),
                                 self.caption(asset, caption, locale=locale), position, primitives)
