#!/usr/bin/env python3
"""Generate an editable local INK/Scene IR project from a prompt via Ollama."""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.validate_scene import validate_scene
from tools.vektale_export import export_scene
from vektale.experience import ExperienceMemory
from vektale.prompt_pipeline import (MAX_SPEECH_SPEEDUP, MODEL, NarrationRepairError, _validate_alignment,
                                     compile_scene, plan_prompt, repair_narration, validate_plan)

MAX_DURATION_REPAIRS = 2
MAX_SPEECH_ACCEPT = 1.35
from vektale.process_monitor import ProcessTreeSampler
from vektale.ollama_local import DEFAULT_URL
from vektale.sleep_scheduler import generation_stages, inspect_host, resource_profile


def _prepare_audio_events(scene: dict, plan: dict, prompt: str, *, no_sfx: bool, no_ambience: bool) -> list:
    """Attach deterministic scene-grounded audio cues; no narration keyword guessing."""
    metadata = scene.setdefault("metadata", {})
    world = metadata.setdefault("world", {})
    env = plan.get("environment", "")
    prompt_l = prompt.lower()
    ambient = ("seaside" if any(term in prompt_l for term in ("coast", "ocean", "sea", "shore")) else
               "city" if env == "urban" else "room" if env == "interior" else "forest" if env == "nature" else "machine")
    if not no_ambience:
        ambience_effects = [f"ambience.{ambient}"]
        if env == "nature":
            ambience_effects.append("ambience.wind")
        world["ambience"] = []
        for effect in ambience_effects:
            first_duration = min(12.0, float(scene.get("canvas", {}).get("duration", 15.0)))
            world["ambience"].append({"time": 0.0, "kind": "ambience", "effect": effect,
                                       "duration": first_duration, "gain": .14 if effect != "ambience.wind" else .07})
            remaining = float(scene.get("canvas", {}).get("duration", 15.0)) - first_duration
            if remaining > .02:
                world["ambience"].append({"time": first_duration, "kind": "ambience", "effect": effect,
                                           "duration": remaining, "gain": .14 if effect != "ambience.wind" else .07})
    if no_sfx:
        return []
    from vektale_audio.sound_library import SoundLibrary
    duration = float(scene.get("canvas", {}).get("duration", 15.0))
    span = duration / max(1, len(plan["beats"]))
    events = scene.setdefault("audio_events", [])
    # Explicitly selected scene events derived from semantic actions/objects.
    for index, beat in enumerate(plan["beats"]):
        label = beat.get("label", "").casefold()
        visual = beat.get("visual")
        at = min(duration - .02, max(0.0, .35 + index * span))
        if visual in {"drop", "wave"} or any(word in label for word in ("rain", "runoff", "water", "wave")):
            effect = "water.wave" if any(word in prompt_l for word in ("ocean", "coast", "sea", "river")) else "water.splash"
            events.append({"time": at, "kind": "water", "effect": effect, "gain": .24})
        if "precipitation" in label or "rain" in label:
            events.append({"time": at, "kind": "weather", "effect": "weather.rain", "duration": min(2.0, span), "gain": .18})
        if "door" in label or visual == "door":
            events.append({"time": at, "kind": "door", "action": "open", "gain": .32})
        if visual in {"nodes", "gear", "box"} and any(term in prompt_l for term in ("technology", "computer", "network", "router")):
            events.append({"time": at, "kind": "tech", "action": "beep", "gain": .16})
    return []


def _attach_retrieved_images(scene: dict, plan: dict, prompt: str, target: Path, *, connected: bool) -> list[dict]:
    """Retrieve only a specifically useful historical/reference image, then embed it safely.

    Renderer inputs are sanitized embedded PNGs, never filesystem paths or URLs. A
    miss is recorded rather than silently substituting an unrelated asset.
    """
    request = any(term in prompt.casefold() for term in
                  ("historical image", "historical photo", "archival image", "archival photo", "historical map", "map image"))
    if not request:
        return []
    from vektale.image_retrieval import ImageRetriever, VisualRequirement

    topic = str(plan.get("topic") or plan.get("title") or "").strip()[:100]
    if not topic:
        return []
    cache = ROOT / "outputs" / "image-cache"
    retriever = ImageRetriever(cache, enabled=connected, offline=not connected,
        provider="openverse", user_agent="VEKTALE/1.0 (https://github.com/1jehuang/jcode)")
    requirement = VisualRequirement(subject=topic, allow_raster=True, min_width=256, min_height=160)
    selection = retriever.resolve(requirement)
    report = {"subject": topic, "status": selection.status,
              "warnings": list(selection.warnings), "connected": connected}
    asset = selection.asset
    if asset is None or asset.kind != "raster":
        _write_json(target / "image-retrieval.json", report)
        return []
    path = (cache / asset.path).resolve()
    if path.parent != cache.resolve() or path.is_symlink():
        report["status"] = "rejected_unsafe_cache_path"
        _write_json(target / "image-retrieval.json", report)
        return []
    data = path.read_bytes()
    if len(data) > 2 * 1024 * 1024 or hashlib.sha256(data).hexdigest() != asset.sha256:
        report["status"] = "rejected_renderer_limit_or_checksum"
        _write_json(target / "image-retrieval.json", report)
        return []
    encoded = base64.b64encode(data).decode("ascii")
    scene.setdefault("layers", []).append({
        "id": "retrieved-reference-images", "name": "Licensed reference imagery",
        "visible": True, "locked": False, "depth": 20, "parallax": 1,
        "objects": [{"id": "retrieved-" + asset.sha256[:16], "type": "image",
                     "data": "data:image/png;base64," + encoded,
                     "width": 390, "height": 245,
                     "preserveAspectRatio": "xMidYMid meet",
                     "transform": {"x": 850, "y": 480}}]})
    provenance = {"title": asset.title, "provider": asset.provider,
                  "source_url": asset.source_url, "license": asset.license,
                  "license_url": asset.license_url, "attribution": asset.attribution,
                  "cache_file": asset.path, "sha256": asset.sha256,
                  "original_sha256": asset.original_sha256,
                  "width": asset.width, "height": asset.height}
    report["asset"] = provenance
    _write_json(target / "image-retrieval.json", report)
    _write_json(target / "assets-attribution.json", {"assets": [provenance], "project_license_resolved": False})
    (target / "credits.txt").write_text(
        f"Image: {asset.title}\n{asset.attribution}\nSource: {asset.source_url}\n"
        f"License: {asset.license} ({asset.license_url})\nFile SHA-256: {asset.sha256}\n",
        encoding="utf-8")
    scene["layers"][-1]["objects"].append({
        "id": "retrieved-image-credit", "type": "text",
        "text": (asset.title + " · " + asset.license)[:90],
        "fontSize": 14, "fill": "#FFFFFF", "transform": {"x": 850, "y": 610}})
    scene.setdefault("metadata", {})["retrieved_assets"] = [provenance]
    return [provenance]


def _attach_memes(scene: dict, plan: dict, prompt: str, target: Path, *, enabled: bool,
                  connected: bool, duration: float, include_audio: bool = False) -> list[dict]:
    """Opt-in contextual meme discovery and composition.

    Connected mode ranks actual provider results for the story's strongest
    comedic beat and retrieves only one eligible asset. Offline mode searches the
    bounded local index and may use original procedural reactions. Provider
    metadata is checked against a narrow CC reuse policy, but remains a claim,
    not a legal warranty. Disabled mode performs no meme cache or network I/O.
    """
    if not enabled:
        return []
    from dataclasses import asdict
    from vektale.memes import MemeSDK
    sdk = MemeSDK(ROOT / "outputs" / "meme-cache", enabled=connected, offline=not connected,
                  user_agent="VEKTALE/1.0 (https://github.com/1jehuang/jcode)")
    moment = _choose_comedic_moment(plan, prompt, duration)
    query = moment["query"]
    results = sdk.search(query, discover=connected)
    if connected and not any(item.kind == "remote" and "chemical" not in str(item.title).casefold() for item in results):
        # Topic-specific reaction media is rare; widen to generic licensed reaction imagery.
        for fallback in moment.get("fallback_queries", []):
            more = sdk.search(fallback, discover=True)
            if any(item.kind == "remote" for item in more):
                query, results = fallback, more + [r for r in results if r.kind != "remote"]
                break
    if not results:
        _write_json(target / "meme-retrieval.json", {"query": query, "status": "no_match", "connected": connected,
                    "selected_beat": moment["beat_index"], "discovery_performed": bool(connected)})
        return []
    remote_candidates = [item for item in results if item.kind == "remote"]
    # Reject off-topic provider hits (e.g. "chemical reaction" diagrams for a reaction query).
    reaction_words = {"surprised", "surprise", "shocked", "funny", "laughing", "laugh", "face", "meme", "reaction"}
    query_nouns = {w for w in re.findall(r"[a-z]+", query.casefold()) if w not in reaction_words and len(w) > 2}
    def on_topic(item) -> bool:
        title = str(getattr(item, "title", "")).casefold()
        if any(bad in title for bad in ("chemical", "diagram", "molecule", "map", "chart", "logo")):
            return False
        title_words = {w.rstrip("s") for w in re.findall(r"[a-z]+", title)}
        nouns = {w.rstrip("s") for w in query_nouns}
        return not nouns or bool(nouns & title_words)
    all_remote = [item for item in results if item.kind == "remote"]
    remote_candidates = [item for item in all_remote if on_topic(item)]
    chosen = None
    rights = None
    retrieved = None
    # Dynamic provider material takes precedence. The policy check validates the
    # item-specific source/license/attribution metadata before downloading it.
    for candidate in remote_candidates:
        candidate_rights = sdk.review_provider_asset(candidate)
        if candidate_rights is None:
            continue
        candidate_result = sdk.retrieve(candidate, rights=candidate_rights)
        if candidate_result.status in {"stored", "cached"} and candidate_result.asset:
            chosen, rights, retrieved = candidate, candidate_rights, candidate_result
            break
    if chosen is None:
        # User-imported files are already rights-asserted and stored locally.
        chosen = next((item for item in results if item.kind == "user"), None)
        if chosen is not None:
            retrieved = sdk.retrieve(chosen)
    if chosen is None:
        # Original procedural artwork is a transparent fallback, never described
        # as a remotely discovered meme.
        chosen = next((item for item in results if item.id.startswith("reaction:") and item.kind == "procedural"), None)
        if chosen is not None:
            retrieved = sdk.retrieve(chosen)
    if chosen is None or retrieved is None or retrieved.status not in {"procedural", "stored", "cached"} or not retrieved.asset:
        _write_json(target / "meme-retrieval.json", {"query": query, "status": "no_eligible_asset",
                    "connected": connected, "selected_beat": moment["beat_index"],
                    "discovery_performed": bool(connected), "candidate_count": len(results),
                    "warnings": list(retrieved.warnings) if retrieved else []})
        return []
    asset = retrieved.asset
    caption = sdk.caption(asset, moment["caption"])
    placement = sdk.timeline(asset, beat=moment["time"], video_duration=duration, caption=caption)
    start = placement.start
    end = start + placement.duration
    visible = [{"id": "reaction-caption", "type": "text", "text": placement.caption,
                "fontSize": 22, "fill": "#FFFFFF", "transform": {"x": 920, "y": 640},
                "keyframes": _reaction_fades(start, end)}]
    asset_file = ""
    if asset.kind in {"remote", "user"}:
        raw_source_file = sdk.root / asset.path
        if raw_source_file.is_symlink():
            _write_json(target / "meme-retrieval.json", {"query": query, "status": "unsafe_cached_asset",
                        "connected": connected, "asset_id": asset.id})
            return []
        source_file = raw_source_file.resolve()
        if source_file.parent != sdk.root.resolve() or not source_file.is_file():
            _write_json(target / "meme-retrieval.json", {"query": query, "status": "unsafe_cached_asset",
                        "connected": connected, "asset_id": asset.id})
            return []
        payload = source_file.read_bytes()
        if asset.sha256 and hashlib.sha256(payload).hexdigest() != asset.sha256:
            _write_json(target / "meme-retrieval.json", {"query": query, "status": "invalid_cached_asset",
                        "connected": connected, "asset_id": asset.id})
            return []
        if len(payload) > 2_000_000 or not payload.startswith(b"\x89PNG"):
            # Large provider photos (e.g. multi-megapixel Commons JPEGs) are downscaled
            # to a bounded PNG for the renderer; the verified original stays in the cache.
            import io
            from PIL import Image
            with Image.open(io.BytesIO(payload)) as img:
                frames = getattr(img, "n_frames", 1)
                img.seek(0)
                still = img.convert("RGBA")
                still.thumbnail((640, 640))
                out = io.BytesIO()
                still.save(out, "PNG", optimize=True)
            if frames == 1 or len(payload) > 2_000_000:
                payload = out.getvalue()
        # Keep editable projects independent of expiring shared cache entries.
        project_assets = target / "assets"
        project_assets.mkdir(parents=True, exist_ok=True)
        asset_file = "assets/meme-" + hashlib.sha256(payload).hexdigest()[:16] + ".png"
        project_copy = target / asset_file
        if project_copy.is_symlink():
            raise ValueError("unsafe project meme asset path")
        project_copy.write_bytes(payload)
        encoded = base64.b64encode(payload).decode("ascii")
        visible.insert(0, {"id": "reaction-media", "type": "image", "data": "data:image/png;base64," + encoded,
                           "width": 360, "height": 240, "preserveAspectRatio": "xMidYMid meet",
                           "transform": {"x": 900, "y": 380}, "keyframes": _reaction_fades(start, end)})
    else:
        visible.insert(0, {"id": "reaction-face", "type": "ellipse", "width": 84, "height": 84,
                           "fill": "#FFD166", "transform": {"x": 1068, "y": 503},
                           "keyframes": _reaction_fades(start, end)})
    scene.setdefault("layers", []).append({"id": "opt-in-reaction", "name": "Opt-in contextual meme reaction",
        "visible": True, "locked": False, "depth": 40, "parallax": 1, "objects": visible})
    provenance = {"id": asset.id, "title": asset.title, "kind": asset.kind,
                  "provider": asset.provider, "source_url": asset.source_url,
                  "license": asset.license, "license_url": asset.license_url,
                  "attribution": asset.attribution or "Original Vektale procedural artwork",
                  "sha256": asset.sha256, "project_asset": asset_file,
                  "start": start, "duration": placement.duration, "caption": placement.caption,
                  "selected_beat": moment["beat_index"], "rights_check": asdict(rights) if rights else "original_or_user_asserted"}
    audio_provenance = _attach_meme_audio(sdk, moment, target, start, duration, enabled=include_audio,
                                          connected=connected)
    if audio_provenance:
        scene.setdefault("metadata", {})["meme_audio"] = [audio_provenance]
    report = {"query": query, "status": "composed", "connected": connected,
              "discovery_performed": bool(connected), "asset": provenance,
              "audio": audio_provenance or None,
              "remote_candidates_not_used": [a.id for a in all_remote if a.id != asset.id],
              "rights_note": "Provider license metadata is machine-checked but is not an independent legal guarantee."}
    _write_json(target / "meme-retrieval.json", report)
    _write_json(target / "meme-attribution.json", {"assets": [provenance],
                "audio": [audio_provenance] if audio_provenance else [], "project_license_resolved": False})
    if asset.kind == "remote":
        credit = f"{asset.title}\n{asset.attribution}\nSource: {asset.source_url}\nLicense: {asset.license} ({asset.license_url})\n"
    elif asset.kind == "user":
        credit = f"{asset.title}\n{asset.attribution}\n"
    else:
        credit = "Original Vektale procedural reaction artwork: " + asset.title + "\n"
    (target / "meme-credits.txt").write_text(credit, encoding="utf-8")
    scene.setdefault("metadata", {})["meme_reactions"] = [provenance]
    return [provenance]


def _attach_meme_audio(sdk, moment: dict, target: Path, start: float, video_duration: float,
                       *, enabled: bool, connected: bool) -> dict | None:
    """Discover one licensed short sound and cache a project-local PCM WAV copy."""
    if not enabled:
        return None
    query = moment.get("audio_query") or ("comedic reaction sound effect " + moment["query"])[:160]
    try:
        candidates = []
        for attempt in [query, "laugh", "giggle", "applause"]:
            candidates = sdk.search_audio(attempt, discover=connected)
            if candidates:
                query = attempt
                break
        candidates = sorted(candidates, key=lambda c: abs(float(getattr(c, "duration", 0) or 99) - 1.5))
    except (OSError, ValueError, ImportError, TypeError) as exc:
        return {"status": "discovery_unavailable", "query": query, "warning": type(exc).__name__}
    if not candidates:
        return {"status": "no_match", "query": query}
    candidate = candidates[0]
    try:
        retrieved = sdk.retrieve_audio(candidate)
    except (OSError, ValueError, ImportError, TypeError) as exc:
        return {"status": "not_retrieved", "query": query, "warning": type(exc).__name__}
    cache_path = sdk.root / "audio" / retrieved.path
    if cache_path.is_symlink():
        return {"status": "unsafe_cached_audio", "query": query, "id": candidate.id}
    source = cache_path.resolve()
    cache = (sdk.root / "audio").resolve()
    if source.parent != cache or not source.is_file() or source.stat().st_size > 12 * 1024 * 1024:
        return {"status": "unsafe_cached_audio", "query": query, "id": candidate.id}
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        return {"status": "decoder_unavailable", "query": query, "id": candidate.id}
    remaining = max(.02, video_duration - start)
    clip_duration = min(float(candidate.duration), remaining)
    project_assets = target / "assets"
    project_assets.mkdir(parents=True, exist_ok=True)
    digest = retrieved.sha256[:16]
    asset_rel = "assets/meme-sound-" + digest + ".wav"
    output = target / asset_rel
    if output.is_symlink():
        raise ValueError("unsafe project meme audio path")
    try:
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                        "-protocol_whitelist", "file,pipe", "-i", str(source), "-vn", "-t",
                        f"{clip_duration:.6f}", "-ar", "24000", "-ac", "1", "-c:a", "pcm_s16le",
                        "-f", "wav", str(output)], check=True, timeout=25,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        import wave
        with wave.open(str(output), "rb") as reader:
            if reader.getcomptype() != "NONE" or reader.getframerate() != 24000 or reader.getnchannels() != 1:
                raise ValueError("unexpected normalized meme audio format")
            actual_duration = reader.getnframes() / reader.getframerate()
            if not 0 < actual_duration <= clip_duration + .05:
                raise ValueError("normalized audio duration rejected")
    except (OSError, subprocess.SubprocessError, ValueError) as exc:
        output.unlink(missing_ok=True)
        return {"status": "decode_failed", "query": query, "id": candidate.id, "warning": type(exc).__name__}
    return {"status": "retrieved", "id": candidate.id, "title": candidate.title,
            "creator": candidate.creator, "provider": candidate.provider,
            "source_url": candidate.source_url, "license": candidate.license,
            "license_url": candidate.license_url,
            "attribution": f"{candidate.title} by {candidate.creator} ({candidate.license}). {candidate.source_url}",
            "sha256": retrieved.sha256, "validation": retrieved.validation,
            "project_asset": asset_rel, "start": start, "duration": actual_duration,
            "gain": .18, "query": query}


def _reaction_fades(start: float, end: float) -> list[dict]:
    fade = min(.12, max(.01, (end - start) / 4))
    return [{"time": start, "property": "opacity", "value": 0},
            {"time": start + fade, "property": "opacity", "value": 1},
            {"time": max(start + fade, end - fade), "property": "opacity", "value": 1},
            {"time": end, "property": "opacity", "value": 0}]


def _choose_comedic_moment(plan: dict, prompt: str, duration: float) -> dict:
    """Choose a local story beat by reversal/reveal markers, then place in its span."""
    beats = plan.get("beats") or []
    if not beats:
        beats = [{"label": "payoff", "narration": str(plan.get("title") or prompt)}]
    markers = {"but", "however", "instead", "unexpected", "surprise", "surprisingly", "oops",
               "until", "fails", "failure", "twist", "realizes", "reveals", "mistake", "wrong",
               "silly", "funny", "joke", "ironic", "awkward", "whoops"}
    ranked = []
    for index, beat in enumerate(beats):
        text = " ".join(str(beat.get(key, "")) for key in ("label", "narration", "visual", "action")).casefold()
        tokens = set(re.findall(r"[a-z0-9]+", text))
        score = len(tokens & markers) * 3 + (1 if index == len(beats) - 1 else 0)
        ranked.append((score, index, beat, text))
    _, index, beat, text = max(ranked, key=lambda row: (row[0], row[1]))
    topic = str(plan.get("topic") or plan.get("title") or prompt).strip()
    label = str(beat.get("label") or "story payoff").strip()
    narration = str(beat.get("narration") or label).strip()
    # Provider search engines match short keyword queries, not whole sentences: use the
    # topic's key noun plus a reaction term so Commons/Openverse can return real meme media.
    stop = {"a", "an", "the", "funny", "short", "explainer", "about", "how", "why", "what",
            "video", "explain", "story", "create", "make", "of", "and", "to", "in", "is"}
    keys = [w for w in re.findall(r"[a-z]+", topic.casefold()) if w not in stop and len(w) > 2][:2]
    reaction = "surprised"
    query = " ".join([*keys, reaction]) if keys else "surprised face"
    audio_query = "laugh"
    caption = " ".join(narration.split())[:150]
    span = duration / max(1, len(beats))
    at = min(max(0.0, duration - .05), span * (index + .62))
    return {"beat_index": index, "beat": beat, "query": query, "audio_query": audio_query,
            "fallback_queries": ["surprised cat", "surprised face", "funny face", "laughing"],
            "caption": caption, "time": at, "text": text}


def _safe_slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:48]
    return slug or "vektale-generation"


def _capability_manifest() -> dict:
    from vektale import illustration, world
    from vektale.action_planning import introspect
    from vektale.character import __dict__ as character_api
    from vektale.styles import PROFILES
    return {
        "local_inference": {"adapter": "Ollama loopback JSON-schema", "default_model": MODEL,
                             "remote_fallback": False, "original_feather_weights": False,
                             "threads": 2, "context_tokens": 2048, "max_output_tokens": 512},
        "environments": sorted(world.FAMILIES),
        "procedural_illustrations": list(illustration.names()),
        "visual_styles": sorted(PROFILES),
        "character_primitives": [name for name in ("CharacterRig", "CharacterDesign", "character_geometry",
                                                     "sample_animation_cycle", "solve_two_bone_ik") if name in character_api],
        "camera": ["pan tracks", "zoom tracks", "rotation tracks", "layer parallax"],
        "rendered_transitions": ["fade overlay"],
        "animation_plan_scheduler": introspect(),
        "audio": {"wav_timeline_mixing": True, "offline_tts": "Windows SAPI optional",
                  "audio_driven_lip_sync": False},
        "memes": {"opt_in": True, "default_enabled": False, "remote_candidates_require_rights_review": True},
        "mobile": {"android_scene_ir_v2_parity": False, "on_device_inference": False,
                   "physical_device_generation_verified": False},
    }


def generate(prompt: str, *, output_dir: Path | None = None, model: str = MODEL,
             duration: float = 15.0, db_path: Path | None = None,
             render: bool = True, sample_process_tree: bool = False,
             synthesize_narration: bool = False, voice: str | None = None,
             resume_plan: Path | None = None, connected: bool = False,
             no_music: bool = False, no_sfx: bool = False, no_ambience: bool = False,
             music_volume: float = 0.22, sfx_volume: float = 0.70, memes: bool = False) -> Path:
    """Run local inference, compile, validate and optionally render an MP4."""
    sampler = ProcessTreeSampler(ollama_url=DEFAULT_URL) if sample_process_tree else None
    if sampler:
        sampler.start()
    host_resources = resource_profile(inspect_host(ROOT))
    inference_threads = int(host_resources["worker_budget"])
    profile: dict = {
        "stages": {},
        "sleep_scheduler": {
            "mode": "resource-aware sequential stages",
            "resource_observations": host_resources,
            "stage_schedule": generation_stages(synthesize_narration=synthesize_narration, render=render),
            "inference_threads": inference_threads,
            "limits": "Stages run sequentially. The generation model is explicitly unloaded before rasterization; platform speech-engine residency is not controlled.",
        },
    }
    target_holder: dict[str, Path] = {}
    started = time.perf_counter()
    try:
        target = _generate(prompt, output_dir=output_dir, model=model, duration=duration, db_path=db_path,
                           render=render, sample_process_tree=False, synthesize_narration=synthesize_narration,
                           voice=voice, profile=profile, started=started,
                           inference_threads=inference_threads, resume_plan=resume_plan,
                           connected=connected, no_music=no_music, no_sfx=no_sfx, no_ambience=no_ambience,
                           music_volume=music_volume, sfx_volume=sfx_volume, memes=memes,
                           target_callback=lambda path: target_holder.__setitem__("path", path))
        return target
    except BaseException as exc:
        profile["failure"] = {"type": type(exc).__name__}
        raise
    finally:
        target = target_holder.get("path")
        if sampler:
            profile["process_tree_sampling"] = sampler.stop()
            profile["process_tree_sampling_scope"] = "full local generation: inference, planning, speech, compilation, validation, export, and artifact writes"
            profile["sampled_process_sum_peak_rss_bytes"] = profile["process_tree_sampling"].get("tree_peak_rss_bytes_sampled")
            profile["sampled_process_sum_peak_rss_note"] = "Best-effort sampled RSS sum, not a synchronized peak; shared pages may be double-counted and short-lived or inaccessible processes may be missed."
        if target is not None:
            profile["total_seconds"] = time.perf_counter() - started
            _write_json(target / "profile.json", profile)


def _generate(prompt: str, *, output_dir: Path | None, model: str, duration: float, db_path: Path | None,
              render: bool, sample_process_tree: bool, synthesize_narration: bool, voice: str | None,
              profile: dict[str, Any], started: float, inference_threads: int,
              target_callback: Callable[[Path], None], resume_plan: Path | None = None,
              connected: bool = False, no_music: bool = False, no_sfx: bool = False,
              no_ambience: bool = False,
              music_volume: float = 0.22, sfx_volume: float = 0.70, memes: bool = False) -> Path:
    print("Understanding your idea (local model inference)...", flush=True)
    memory_path = db_path or ROOT / "outputs" / "vektale-experience.sqlite3"
    memory = ExperienceMemory(memory_path)
    relevant = _retrieve(memory, prompt)
    # Research is cache-only offline. Explicit connected mode sends only the
    # minimized public subject query to allowlisted APIs; no inference is remote.
    from vektale.research import research_topic
    research = research_topic(prompt, connected=connected, cache_dir=ROOT / "outputs" / "research-cache")
    profile["research"] = {"status": research.status, "connected": connected,
                            "requests_made": research.requests_made, "from_cache": research.from_cache,
                            "stale": research.stale, "query_disclosure":
                            "Connected mode sends a minimized subject query to external research providers." if connected else "No external requests; local cache only."}
    speech_budget = None
    speech_calibration = None
    if synthesize_narration:
        from vektale_speech import measure_words_per_second
        speech_calibration = measure_words_per_second(voice=voice)
        measured_wps = float(speech_calibration["words_per_second"])
        pause_reserve = min(1.05, max(0.0, duration * 0.20)) + 0.25
        available_speech = max(0.1, duration - pause_reserve)
        speech_budget = {
            "voice": speech_calibration["voice"],
            "words_per_second": measured_wps,
            "pause_reserve_seconds": pause_reserve,
            "available_seconds": available_speech,
            "estimated_words": max(1, int(available_speech * measured_wps * 0.88)),
        }
        profile["speech_budget"] = {**speech_budget, "calibration": speech_calibration}
        print(f"Measured {speech_calibration['voice']} at {measured_wps:.2f} words/s; narration budget {available_speech:.2f}s after {pause_reserve:.2f}s pauses.", flush=True)
    inference_started = time.perf_counter()
    if resume_plan:
        from vektale.ollama_local import ChatResult
        saved = json.loads(resume_plan.read_text(encoding="utf-8"))
        if saved.get("prompt") != prompt:
            raise ValueError("resume-plan prompt must exactly match the saved request")
        saved_plan = validate_plan(saved["plan"])
        aligned_plan = _validate_alignment(prompt, saved_plan)
        alignment_notes = []
        if aligned_plan["environment"] != saved_plan["environment"]:
            alignment_notes.append(
                f"deterministic alignment: environment {saved_plan['environment']} -> {aligned_plan['environment']}"
            )
        if aligned_plan["style"] != saved_plan["style"]:
            alignment_notes.append(
                f"deterministic alignment: style {saved_plan['style']} -> {aligned_plan['style']}"
            )
        if alignment_notes:
            profile["resumed_plan_alignment"] = alignment_notes
        response = ChatResult(aligned_plan,
                              saved.get("prompt_tokens"), saved.get("response_tokens"),
                              saved.get("inference_seconds", 0), saved["model"])
        model = saved["model"]
        profile["resumed_plan"] = str(resume_plan.resolve())
        profile["inference_origin"] = "saved_plan"
        profile["inference_reused"] = True
        inference_seconds = float(saved.get("inference_seconds", 0.0) or 0.0)
        profile["resume_plan_load_seconds"] = time.perf_counter() - inference_started
        print(f"Reusing real model plan from {resume_plan}; no whole-plan regeneration.", flush=True)
    else:
        response = plan_prompt(prompt, model=model, timeout=240, experiences=relevant, threads=inference_threads,
                               speech_budget=speech_budget,
                               research_context=research.prompt_context() if research.sources else None)
        inference_seconds = time.perf_counter() - inference_started
        profile["inference_origin"] = "local_ollama"
        profile["inference_reused"] = False
    plan = validate_plan(response.value)
    if response.repair_attempts:
        print(f"Repairing structured plan after {response.repair_attempts} bounded validation failure(s)...", flush=True)
    knowledge = None
    narration_script = None
    try:
        from vektale.specialist_knowledge import knowledge_for
        from vektale.narration import build_narration
        knowledge = knowledge_for(prompt)
        if any(fact.get("essential", True) for fact in knowledge["facts"]):
            narration_script = build_narration(knowledge["facts"])
    except (ImportError, KeyError, TypeError, ValueError):
        knowledge = None
        narration_script = None
    if narration_script:
        segments = {row["fact_id"]: row for row in narration_script["segments"]}
        for index, beat in enumerate(plan["beats"]):
            fact = knowledge["facts"][min(index, len(knowledge["facts"]) - 1)]
            segment = segments.get(fact["fact_id"])
            beat["label"] = str(fact.get("label") or beat["label"])[:40]
            # Non-spoken observation captions keep visual guidance separate from facts.
            beat["narration"] = (segment["text"] if segment else
                                  "Observe: " + str(fact.get("visual_demonstration", "Watch the visual model.")))[:220]
        plan = validate_plan(plan)
        spoken_narration = narration_script["spoken_narration"]
    else:
        spoken_narration = " ".join(beat["narration"] for beat in plan["beats"])
    profile["narration_evidence"] = (knowledge["verification_status"] if narration_script else
                                     "model_generated_not_fact_checked")
    print("Writing the story and storyboard...", flush=True)
    target = output_dir or ROOT / "outputs" / "generations" / f"{_safe_slug(plan['title'])}-{datetime.now():%Y%m%d-%H%M%S}"
    target = target.resolve()
    target.mkdir(parents=True, exist_ok=False)
    target_callback(target)
    _write_json(target / "research.json", research.to_dict())
    if narration_script:
        _write_json(target / "specialist-facts.json", {
            "verification_status": knowledge["verification_status"],
            "facts": knowledge["facts"], "sources": knowledge["sources"],
            "fact_to_narration": narration_script["fact_to_narration"],
            "spoken_narration": spoken_narration,
        })
    _write_json(target / "plan.json", {"prompt": prompt, "model": response.model, "inference_seconds": inference_seconds,
                                       "prompt_tokens": response.prompt_tokens, "response_tokens": response.response_tokens,
                                       "repair_attempts": response.repair_attempts, "repair_history": list(response.repair_history),
                                       "relevant_experiences": [row["id"] for row in relevant], "plan": plan})
    _write_json(target / "storyboard.json", {"title": plan["title"], "objective": plan["learning_objective"],
                                              "environment": plan["environment"], "style": plan["style"],
                                              "beats": plan["beats"]})
    print("Building a parameterized environment and directing animation...", flush=True)
    scene = compile_scene(plan, duration=duration, prompt=prompt)
    _prepare_audio_events(scene, plan, prompt, no_sfx=no_sfx, no_ambience=no_ambience)
    _attach_retrieved_images(scene, plan, prompt, target, connected=connected)
    _attach_memes(scene, plan, prompt, target, enabled=memes, connected=connected, duration=duration,
                  include_audio=not no_sfx)
    warnings = validate_scene(scene)
    _write_json(target / "scene-ir.json", scene)
    _write_json(target / "validation.json", {"valid": True, "warnings": warnings, "version": scene["version"]})
    profile.update({"model": response.model, "inference_seconds": inference_seconds,
               "inference_threads": inference_threads,
               "prompt_tokens": response.prompt_tokens, "response_tokens": response.response_tokens,
               "repair_attempts": response.repair_attempts, "repair_history": list(response.repair_history),
               "planning_memory_hits": [row["id"] for row in relevant], "stages": {}})
    _write_json(target / "narration.txt", spoken_narration + "\n", text=True)
    audio_path = None
    if synthesize_narration:
        print(f"Synthesizing narration offline ({voice or 'system voice'})...", flush=True)
        speech_start = time.perf_counter()
        from vektale_speech import synthesize_wav
        raw_audio = target / "narration-raw.wav"
        audio_path = target / "narration.wav"
        available = float(speech_budget["available_seconds"]) if speech_budget else max(0.1, duration - 0.25)
        fit_history: list[dict[str, Any]] = []
        for fit_round in range(MAX_DURATION_REPAIRS + 1):
            speech = synthesize_wav(spoken_narration, raw_audio, voice=voice)
            tempo = max(float(speech["duration_seconds"]) / available, 1.0)
            counts = [len(b["narration"].split()) for b in plan["beats"]]
            beat_seconds = available / len(counts)
            beat_measurements: list[float] = []
            if tempo > MAX_SPEECH_ACCEPT and fit_round < MAX_DURATION_REPAIRS and not narration_script:
                for i, beat in enumerate(plan["beats"]):
                    with tempfile.TemporaryDirectory(prefix="vektale-beat-measure-") as measure_dir:
                        measured = synthesize_wav(beat["narration"], Path(measure_dir) / f"beat-{i}.wav", voice=voice)
                    beat_measurements.append(float(measured["duration_seconds"]))
            fit_history.append({"round": fit_round, "raw_seconds": speech["duration_seconds"], "tempo": tempo,
                                "words": counts, "available_speech_seconds": available,
                                "allocated_seconds_per_beat": beat_seconds,
                                "measured_beat_seconds": beat_measurements})
            if narration_script or tempo <= MAX_SPEECH_ACCEPT or fit_round == MAX_DURATION_REPAIRS:
                break
            # Measure each beat with the selected SAPI voice and repair only beats
            # that exceed their allocated share. The final concatenated WAV remains
            # the end-to-end timing authority.
            over = [i for i, measured in enumerate(beat_measurements) if measured > beat_seconds]
            # Beats that merely echo the user's request are not narration; replace them too.
            prompt_key = re.sub(r"\W+", " ", prompt.casefold()).strip()
            over += [i for i, beat in enumerate(plan["beats"]) if i not in over and prompt_key and
                     re.sub(r"\W+", " ", beat["narration"].casefold()).strip() in prompt_key]
            if not over and beat_measurements:
                over = [max(range(len(beat_measurements)), key=beat_measurements.__getitem__)]
            print(f"Narration measured {speech['duration_seconds']:.1f}s for {available:.1f}s; beat budgets {beat_seconds:.2f}s, repairing beats {over}.", flush=True)
            repaired, notes = plan, []
            original_narration = tuple(beat["narration"] for beat in plan["beats"])
            for i in over:
                target_words = max(3, int(beat_seconds * float(speech_budget["words_per_second"] if speech_budget else counts[i] / max(speech["duration_seconds"], 0.1)) * 0.84))
                def measure_candidate(text: str) -> float:
                    with tempfile.TemporaryDirectory(prefix="vektale-candidate-measure-") as measure_dir:
                        measured = synthesize_wav(text, Path(measure_dir) / "candidate.wav", voice=voice)
                    return float(measured["duration_seconds"])
                try:
                    repaired, more = repair_narration(
                        repaired, [i], model=model, threads=inference_threads, target_words=target_words,
                        target_seconds=beat_seconds,
                        speech_words_per_second=float(speech_budget["words_per_second"] if speech_budget else counts[i] / max(speech["duration_seconds"], 0.1)),
                        measure_duration=measure_candidate, topic_prompt=prompt, extractive_fallback=True,
                        evidence=[s.get("excerpt", "") for s in research.sources])
                except NarrationRepairError as exc:
                    repaired, more = exc.plan, [str(exc), *exc.repair_notes]
                notes.extend(more)
            fit_history[-1]["repair_notes"] = notes
            plan = validate_plan(repaired)
            repaired_narration = tuple(beat["narration"] for beat in plan["beats"])
            if repaired_narration == original_narration:
                fit_history[-1]["repair_notes"].append(
                    "no narration changed after bounded repair; stopping duplicate fit retries"
                )
                break
            spoken_narration = " ".join(beat["narration"] for beat in plan["beats"])
        if tempo > MAX_SPEECH_ACCEPT:
            _write_json(target / "narration-fit-error.json", {"recoverable": True,
                        "plan": plan, "fit_history": fit_history,
                        "required_speedup": tempo, "maximum_speedup": MAX_SPEECH_ACCEPT})
            _write_json(target / "narration.txt", "\n\n".join(b["narration"] for b in plan["beats"]) + "\n", text=True)
            raise NarrationRepairError(
                f"narration needs {tempo:.2f}x speed-up to fit {duration}s (limit {MAX_SPEECH_ACCEPT}x); "
                "retry with a longer duration or edit narration.txt", plan, list(range(len(plan["beats"]))))
        _write_json(target / "narration.txt", spoken_narration + "\n", text=True)
        _write_json(target / "plan.json", {**json.loads((target / "plan.json").read_text(encoding="utf-8")), "plan": plan,
                                           "narration_fit": fit_history})
        scene = compile_scene(plan, duration=duration, prompt=prompt)
        _prepare_audio_events(scene, plan, prompt, no_sfx=no_sfx, no_ambience=no_ambience)
        _attach_retrieved_images(scene, plan, prompt, target, connected=connected)
        _attach_memes(scene, plan, prompt, target, enabled=memes, connected=connected, duration=duration,
                      include_audio=not no_sfx)
        validate_scene(scene)
        _write_json(target / "scene-ir.json", scene)
        filters = ",".join([*(f"atempo={factor:.6g}" for factor in _atempo_factors(tempo)),
                            "apad", f"atrim=duration={duration:.6g}"])
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise RuntimeError("offline narration normalization requires FFmpeg on PATH")
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(raw_audio),
                        "-filter:a", filters, "-ar", "22050", "-ac", "1", str(audio_path)],
                       check=True, timeout=120)
        profile["speech"] = {"engine": "Windows SAPI System.Speech", "voice": speech["voice"],
                             "voice_calibration": speech_calibration,
                             "pause_reserve_seconds": speech_budget["pause_reserve_seconds"] if speech_budget else 0.25,
                             "raw_duration_seconds": speech["duration_seconds"],
                             "video_fit_tempo_multiplier": tempo, "fit_history": fit_history,
                             "final_audio_duration_seconds": duration,
                             "synthesis_and_fit_seconds": time.perf_counter() - speech_start,
                             "wav": str(audio_path.name), "lip_sync": False,
                             "license_note": "Uses an installed system voice; redistribution rights are not certified."}
    if render:
        speech_track = audio_path
        audio_path = target / "audio-master.wav"
        from vektale_audio.production import MixOptions, render_scene_audio
        from vektale_audio.sound_library import SoundLibrary
        sound_events = [] if no_sfx else SoundLibrary(ROOT / "outputs" / "audio-cache" / "sfx").select_events(scene)
        if not no_sfx:
            from vektale_audio import SoundEvent
            for meme_audio in scene.get("metadata", {}).get("meme_audio", []):
                if meme_audio.get("status") != "retrieved":
                    continue
                relative = Path(str(meme_audio.get("project_asset", "")))
                raw_audio_file = target / relative
                audio_file = raw_audio_file.resolve()
                if (relative.is_absolute() or relative.parts[:1] != ("assets",)
                        or raw_audio_file.is_symlink()
                        or audio_file.parent != (target / "assets").resolve()
                        or not audio_file.is_file()):
                    raise ValueError("unsafe project meme audio reference")
                sound_events.append(SoundEvent(float(meme_audio["start"]), audio_file,
                                               float(meme_audio.get("gain", .18)),
                                               "meme." + str(meme_audio["id"])))
        disabled = tuple(name for name, enabled in (("sfx", no_sfx), ("ambience", no_ambience), ("music", no_music)) if enabled)
        prompt_l = prompt.lower()
        mood = ("electronic" if any(word in prompt_l for word in ("technology", "computer", "network")) else
                "playful" if any(word in prompt_l for word in ("funny", "humor", "humour", "comedy")) else
                "cinematic" if any(word in prompt_l for word in ("history", "historical", "journey")) else "educational")
        mix_profile = render_scene_audio(scene, audio_path, narration=speech_track,
            sound_events=sound_events,
            options=MixOptions(music=not no_music, mood=mood, disabled_layers=disabled,
                               volumes={"narration": 1.0, "dialogue": 1.0, "sfx": sfx_volume,
                                        "ambience": .30, "music": music_volume}))
        profile["audio_mix"] = mix_profile
        _write_json(target / "audio-timeline.json", mix_profile)
        _write_json(target / "attribution.json", {
            "music": mix_profile.get("music", []),
            "sound_effect_events": [{"time": event.time, "name": event.name,
                                      "license": "original procedural generation; project license unassigned"}
                                     for event in sound_events],
            "meme_audio": scene.get("metadata", {}).get("meme_audio", []),
            "project_license_resolved": False,
        })
    if render:
        from vektale.ollama_local import OllamaError, unload_model
        try:
            profile["sleep_scheduler"]["model_release"] = unload_model(model)
        except OllamaError as exc:
            profile["sleep_scheduler"]["model_release"] = {"error": str(exc), "released": False}
        print("Rendering frames and encoding the local video...", flush=True)
        export_started = time.perf_counter()
        render_profile: dict = {}
        export_scene(scene, target / "final.mp4", "mp4", profile=render_profile,
                     sample_process_tree=sample_process_tree, style=plan["style"], audio=audio_path,
                     checkpoint_dir=target / "render-checkpoint", plan=target / "plan.json",
                     narration=target / "narration.txt")
        profile["render_seconds"] = time.perf_counter() - export_started
        profile["render"] = render_profile
    profile["total_seconds"] = time.perf_counter() - started
    _write_json(target / "profile.json", profile)
    memory.remember("prompt_plan_success", plan["title"], {"topic": plan["topic"], "environment": plan["environment"],
                                                           "style": plan["style"], "beats": plan["beats"],
                                                           "model": model}, tags=[plan["environment"], plan["style"]])
    print(f"Generation artifacts: {target}", flush=True)
    if render:
        print(f"Video: {target / 'final.mp4'}", flush=True)
    print(f"Elapsed: {profile['total_seconds']:.2f}s", flush=True)
    return target


def _retrieve(memory: ExperienceMemory, prompt: str) -> list[dict]:
    """Very small deterministic token-overlap retrieval, with no embedding downloads."""
    words = {word for word in re.findall(r"[a-z0-9]+", prompt.lower()) if len(word) > 3}
    scored = []
    for row in memory.recent(100, kind="prompt_plan_success"):
        payload = row.get("payload", {})
        text = " ".join([row.get("summary", ""), str(payload.get("topic", "")),
                         str(payload.get("environment", ""))]).lower()
        overlap = len(words.intersection(re.findall(r"[a-z0-9]+", text)))
        if overlap:
            scored.append((overlap, row["id"], row))
    return [row for _, _, row in sorted(scored, key=lambda item: (-item[0], -item[1]))[:3]]


def _atempo_factors(speed: float) -> list[float]:
    """Express a positive speed ratio as FFmpeg atempo factors in [0.5, 2]."""
    if not isinstance(speed, (int, float)) or not 0 < speed < float("inf"):
        raise ValueError("audio tempo ratio must be finite and positive")
    factors: list[float] = []
    remaining = float(speed)
    while remaining > 2:
        factors.append(2.0)
        remaining /= 2.0
    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5
    factors.append(remaining)
    return factors


def _write_json(path: Path, value: object, *, text: bool = False) -> None:
    content = value if text else json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    path.write_text(content, encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prompt", nargs="?", help="Natural-language subject or story description")
    parser.add_argument("--prompt-file", type=Path, help="Read prompt from a local UTF-8 text file")
    parser.add_argument("--model", default=MODEL, help=f"Already installed local Ollama model (default: {MODEL})")
    parser.add_argument("--duration", type=float, default=15.0, help="Video length from 2 to 15 seconds")
    parser.add_argument("--output-dir", type=Path, help="New generation artifact directory (must not already exist)")
    parser.add_argument("--memory-db", type=Path, help="Local SQLite experience database path")
    parser.add_argument("--no-render", action="store_true", help="Generate/validate editable plan without video rendering")
    parser.add_argument("--sample-process-tree", action="store_true", help="Opt in to best-effort local process-tree sampling across full generation (requires psutil)")
    parser.add_argument("--no-process-sampling", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--synthesize-narration", action="store_true",
                        help="Generate an offline narration WAV with installed Windows SAPI voice and mux it into MP4")
    parser.add_argument("--resume-plan", type=Path, help="Reuse a saved model plan.json after recoverable failure")
    parser.add_argument("--voice", help="Rubbermach voice (Atlas, Nova, Mira, Vale via Pocket TTS; default Mira when installed) or an exact Windows SAPI voice name")
    parser.add_argument("--connected", action="store_true",
                        help="Enable bounded external subject research; this sends a minimized subject query to providers")
    parser.add_argument("--memes", action="store_true", help="Opt in to local meme search and procedural reaction composition; with --connected, also discover remote candidates")
    parser.add_argument("--no-music", action="store_true", help="Disable default procedural music bed")
    parser.add_argument("--no-sfx", action="store_true", help="Disable event-driven sound effects")
    parser.add_argument("--no-ambience", action="store_true", help="Disable scene ambience")
    parser.add_argument("--music-volume", type=float, default=0.22, help="Independent music gain from 0 to 1")
    parser.add_argument("--sfx-volume", type=float, default=0.70, help="Independent sound-effects gain from 0 to 2")
    parser.add_argument("--capabilities", action="store_true", help="Print machine-readable implemented capability inventory")
    args = parser.parse_args(argv)
    if args.capabilities:
        print(json.dumps(_capability_manifest(), indent=2, sort_keys=True))
        return 0
    try:
        if bool(args.prompt) == bool(args.prompt_file):
            parser.error("provide exactly one prompt argument or --prompt-file")
        prompt = args.prompt if args.prompt is not None else args.prompt_file.read_text(encoding="utf-8")
        voice = args.voice
        if voice is None and args.synthesize_narration:
            from vektale_speech import pocket_tts_ready
            voice = "Mira" if pocket_tts_ready() else None
        generate(prompt, output_dir=args.output_dir, model=args.model, duration=args.duration,
                 db_path=args.memory_db, render=not args.no_render,
                 sample_process_tree=args.sample_process_tree and not args.no_process_sampling,
                 synthesize_narration=args.synthesize_narration, voice=voice, resume_plan=args.resume_plan,
                 connected=args.connected, no_music=args.no_music, no_sfx=args.no_sfx,
                 no_ambience=args.no_ambience, music_volume=args.music_volume, sfx_volume=args.sfx_volume,
                 memes=args.memes)
        return 0
    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
        print(f"generation failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
