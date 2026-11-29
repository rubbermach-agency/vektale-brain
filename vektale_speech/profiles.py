"""Truthful voice inventory and per-role selection without substitute aliases.

Pocket aliases below are provenance records, not installed SAPI voices. They
remain unavailable until a separately verified Pocket backend is integrated.
"""
from __future__ import annotations

import json
import os
import subprocess
from dataclasses import asdict, dataclass, field
from typing import Mapping

from . import SpeechSynthesisError, pocket_tts_ready, synthesize_wav, synthesize_pocket_wav
from .pocket_tts_engine import load_voice_manifest


@dataclass(frozen=True)
class VoiceProfile:
    id: str
    label: str
    backend: str
    voice: str | None
    available: bool
    language: str = ""
    license: str = "unverified installed Windows voice terms"
    blocker: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


def _build_pocket_profiles() -> tuple[VoiceProfile, ...]:
    ready = pocket_tts_ready()
    manifest = load_voice_manifest()
    lic = str(manifest.get("license", "CC-BY-4.0"))
    voices = manifest.get("voices", {})
    rows = []
    for alias, label, preset in (
        ("atlas", "Atlas", "javert"), ("nova", "Nova", "alba"),
        ("mira", "Mira", "fantine"), ("vale", "Vale", "marius"),
    ):
        entry = voices.get(alias, {}) if isinstance(voices, dict) else {}
        actual_preset = str(entry.get("preset") or preset)
        actual_label = str(entry.get("label") or label)
        rows.append(VoiceProfile(
            id=f"pocket:{alias}",
            label=f"{actual_label} ({actual_preset})",
            backend="pocket-tts",
            voice=alias,
            available=ready,
            language="en",
            license=f"Kyutai Pocket TTS ({lic}, kyutai/pocket-tts-without-voice-cloning); Rubbermach Desktop manifest verified",
            blocker="" if ready else "Pocket TTS runtime or local weights not installed",
        ))
    return tuple(rows)


POCKET_PROFILES = _build_pocket_profiles()


def list_voice_profiles(*, include_unavailable: bool = False) -> list[VoiceProfile]:
    """Enumerate exact enabled local SAPI names, never guessed speaker aliases.

    Enumeration failure is explicit. Non-Windows hosts have no SAPI profiles.
    Calling this function does not synthesize or download anything.
    """
    profiles: list[VoiceProfile] = []
    if os.name == "nt":
        script = (
            "$ErrorActionPreference='Stop'; Add-Type -AssemblyName System.Speech; "
            "$s=New-Object System.Speech.Synthesis.SpeechSynthesizer; try { "
            "$v=@($s.GetInstalledVoices() | Where-Object {$_.Enabled} | "
            "ForEach-Object { @{name=$_.VoiceInfo.Name; culture=$_.VoiceInfo.Culture.Name} }); "
            "ConvertTo-Json -InputObject $v -Compress } finally { $s.Dispose() }"
        )
        try:
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, text=True, timeout=30, check=False,
            )
            if result.returncode:
                raise SpeechSynthesisError(result.stderr.strip() or "SAPI enumeration failed")
            entries = json.loads(result.stdout.lstrip("\ufeff"))
            if not isinstance(entries, list):
                raise ValueError("Expected voice array")
            for entry in entries:
                name = entry["name"]
                if not isinstance(name, str) or not name.strip():
                    raise ValueError("Invalid installed voice name")
                profiles.append(VoiceProfile(
                    id=f"sapi:{name}", label=name, backend="sapi", voice=name,
                    available=True, language=entry.get("culture", ""),
                ))
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
            raise SpeechSynthesisError(f"Cannot enumerate installed SAPI voices: {exc}") from exc
    profiles.sort(key=lambda profile: profile.id)
    pocket = [p for p in _build_pocket_profiles() if include_unavailable or p.available]
    return pocket + profiles


@dataclass(frozen=True)
class VoiceSelection:
    """Stable profile IDs for narration and individual character IDs."""
    narrator: str | None = None
    characters: Mapping[str, str] = field(default_factory=dict)

    def profile_for(self, character_id: str | None = None) -> str | None:
        if character_id is None:
            return self.narrator
        return self.characters.get(character_id, self.narrator)


def synthesize_profile_wav(
    text: str, output_path: str | os.PathLike[str], *,
    profile_id: str | None = None, selection: VoiceSelection | None = None,
    character_id: str | None = None, fallback_profile_id: str | None = None,
    rate: int = 0, volume: int = 100,
) -> dict[str, int | float | str]:
    """Render a selected speaker. No implicit fallback for unavailable selections.

    None preserves the original functioning SAPI default. Explicit fallback IDs
    are allowed but metadata always records requested and actual identities.
    """
    if selection is not None and profile_id is not None:
        raise ValueError("Use profile_id or selection, not both")
    requested = selection.profile_for(character_id) if selection is not None else profile_id
    if requested is None:
        metadata = synthesize_wav(text, output_path, rate=rate, volume=volume)
        metadata.update(backend="sapi", requested_profile="system default", actual_profile="system default", fallback_used=0)
        return metadata
    profiles = {p.id: p for p in list_voice_profiles(include_unavailable=True)}
    if requested not in profiles:
        raise SpeechSynthesisError(f"Unknown voice profile: {requested}")
    selected = profiles[requested]
    fallback_reason = ""
    if not selected.available:
        if fallback_profile_id is None:
            raise SpeechSynthesisError(f"Voice profile {requested} unavailable: {selected.blocker}")
        fallback_reason = selected.blocker
        selected = profiles.get(fallback_profile_id)
        if selected is None or not selected.available:
            raise SpeechSynthesisError(f"Fallback profile unavailable: {fallback_profile_id}")
    if selected.backend == "pocket-tts":
        metadata = synthesize_pocket_wav(text, output_path, voice=str(selected.voice))
    elif selected.backend == "sapi":
        metadata = synthesize_wav(text, output_path, voice=selected.voice, rate=rate, volume=volume)
    else:
        raise SpeechSynthesisError(f"Unsupported voice backend: {selected.backend}")
    metadata.update(
        backend=selected.backend, requested_profile=requested, actual_profile=selected.id,
        fallback_used=int(bool(fallback_reason)), fallback_reason=fallback_reason,
    )
    return metadata
