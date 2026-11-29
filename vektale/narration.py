"""Deterministic narration from externally validated facts, with no model calls.

This module validates structure, not truth. The caller must validate each factual
statement against its sources before setting ``validated=True``. Only whitespace
is compressed: paraphrases and lexical overlap are not evidence of equivalence.
Actual synthesis of this exact script with the selected voice is authoritative.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable, Mapping
from typing import Any

MAX_SPEEDUP = 1.35


class NarrationError(ValueError):
    """Invalid facts or timing inputs, never an invitation to drop a fact."""


def _text(value: Any, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise NarrationError(f"{name} must be non-empty text")
    return " ".join(value.split())


def _positive(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise NarrationError(f"{name} must be a finite positive number")
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise NarrationError(f"{name} must be a finite positive number")
    return number


def build_narration(facts: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Build a script preserving every essential statement in input order.

    Each fact requires ``fact_id``, ``statement``, ``validated=True`` and
    ``source_ids`` (a sequence of stable IDs, empty only for caller-validated
    local facts). ``essential`` defaults to True. Optional ``label`` and
    ``visual_demonstration`` occupy separate channels, never substitute for an
    essential spoken statement. Nonessential statements become optional details.
    No arbitrary length/word cap truncates an essential fact. One segment per
    essential fact provides an unambiguous fact-to-narration mapping.
    """
    segments: list[dict[str, Any]] = []
    labels: list[dict[str, Any]] = []
    demonstrations: list[dict[str, Any]] = []
    optional: list[dict[str, Any]] = []
    mapping: dict[str, dict[str, Any]] = {}
    seen: set[str] = set()
    for fact in facts:
        if not isinstance(fact, Mapping):
            raise NarrationError("each fact must be an object")
        fact_id = _text(fact.get("fact_id"), "fact_id")
        if fact_id in seen:
            raise NarrationError(f"duplicate fact_id: {fact_id}")
        seen.add(fact_id)
        if fact.get("validated") is not True:
            raise NarrationError(f"fact {fact_id} has not been validated")
        statement = _text(fact.get("statement"), "statement")
        sources = fact.get("source_ids")
        if not isinstance(sources, (list, tuple)):
            raise NarrationError("source_ids must be a list or tuple of stable IDs")
        source_ids = list(dict.fromkeys(_text(item, "source_id") for item in sources))
        essential = fact.get("essential", True)
        if not isinstance(essential, bool):
            raise NarrationError("essential must be boolean")
        base = {"fact_id": fact_id, "source_ids": source_ids}
        if essential:
            segment_id = f"narration-{len(segments) + 1}"
            segments.append({**base, "segment_id": segment_id, "text": statement})
            mapping[fact_id] = {"segment_id": segment_id, "source_ids": source_ids.copy()}
        else:
            optional.append({**base, "text": statement})
        for key, channel in (("label", labels), ("visual_demonstration", demonstrations)):
            if fact.get(key) is not None:
                channel.append({**base, "text": _text(fact[key], key)})
    if not segments:
        raise NarrationError("at least one validated essential fact is required")
    return {
        "spoken_narration": " ".join(segment["text"] for segment in segments),
        "segments": segments,
        "on_screen_labels": labels,
        "visual_demonstrations": demonstrations,
        "optional_details": optional,
        "fact_to_narration": mapping,
        "essential_fact_ids": [segment["fact_id"] for segment in segments],
        "compression": "whitespace_only",
    }


def assess_duration(
    script: Mapping[str, Any], *, synthesized_seconds: float,
    requested_seconds: float, voice: str, max_speedup: float = MAX_SPEEDUP,
    reserved_seconds: float = 0.0,
) -> dict[str, Any]:
    """Assess measured exact-script audio, without changing script or duration.

    ``synthesized_seconds`` must be the actual audio duration for ``voice``, not
    a word-rate estimate. ``reserved_seconds`` is the caller's silence/transition
    allowance. Returned speedup is a required playback transform, not synthesis.
    An insufficient result explicitly requires a user-approved longer duration
    or narrower fact scope. Nothing silently removes essential content.
    """
    measured = _positive(synthesized_seconds, "synthesized_seconds")
    requested = _positive(requested_seconds, "requested_seconds")
    speed_limit = _positive(max_speedup, "max_speedup")
    if not 1 <= speed_limit <= MAX_SPEEDUP:
        raise NarrationError("max_speedup must be between 1 and 1.35")
    if isinstance(reserved_seconds, bool) or not isinstance(reserved_seconds, (int, float)):
        raise NarrationError("reserved_seconds must be finite and nonnegative")
    if not math.isfinite(reserved_seconds) or reserved_seconds < 0:
        raise NarrationError("reserved_seconds must be finite and nonnegative")
    selected_voice = _text(voice, "voice")
    if not script.get("segments") or not script.get("essential_fact_ids"):
        raise NarrationError("script must contain essential narration")
    available = requested - reserved_seconds
    required_speedup = max(1.0, measured / available) if available > 0 else math.inf
    fits = required_speedup <= speed_limit
    minimum = measured / speed_limit + reserved_seconds
    return {
        "status": "fits" if fits else "needs_longer_duration_or_narrower_scope",
        "requested_seconds": requested,
        "synthesized_seconds": measured,
        "voice": selected_voice,
        "reserved_seconds": float(reserved_seconds),
        "speedup": required_speedup if fits else None,
        "max_speedup": speed_limit,
        "minimum_duration_seconds": minimum,
        "natural_duration_seconds": measured + reserved_seconds,
        "essential_fact_ids": list(script["essential_fact_ids"]),
        "actions": [] if fits else [
            {"action": "request_longer_duration", "minimum_seconds": minimum},
            {"action": "request_narrower_scope", "fact_ids": list(script["essential_fact_ids"]),
             "requires_user_approval": True},
        ],
    }


def measure_narration(
    script: Mapping[str, Any], *, voice: str,
    synthesize: Callable[..., Mapping[str, Any]], output_path: Any,
    requested_seconds: float, max_speedup: float = MAX_SPEEDUP,
    reserved_seconds: float = 0.0,
) -> dict[str, Any]:
    """Synthesize once using the existing synthesize_wav-compatible callable.

    No retries, calibration estimates, model inference, downloads, or repairs.
    The returned audio metadata and output path remain available even on overrun.
    A custom synthesizer must honor the explicit voice argument or raise.
    """
    selected_voice = _text(voice, "voice")
    text = _text(script.get("spoken_narration"), "spoken_narration")
    # Validate the timing request before doing any synthesis work.
    assess_duration(script, synthesized_seconds=1.0, requested_seconds=requested_seconds,
                    voice=selected_voice, max_speedup=max_speedup, reserved_seconds=reserved_seconds)
    metadata = dict(synthesize(text, output_path, voice=selected_voice))
    result = assess_duration(script, synthesized_seconds=metadata.get("duration_seconds"),
                             requested_seconds=requested_seconds, voice=selected_voice,
                             max_speedup=max_speedup, reserved_seconds=reserved_seconds)
    return {**result, "audio_metadata": metadata, "output_path": str(output_path)}
