"""Deterministic semantic checks for prompt-plan visual motifs.

The lookup catalog maps concept phrases to existing symbolic visual assets. Unknown
concepts are deliberately left alone: this layer corrects clear substitutions but
never guesses an unrelated motif for an unseen subject.
"""
from __future__ import annotations

import re
from typing import Any

# Canonical visual enums are the available assets in the compact scene grammar.
# Phrase aliases cover concepts, not individual prompt demos.
_SEMANTIC_ASSETS: dict[str, tuple[str, ...]] = {
    "sun": ("sun", "sunlight", "solar", "sun ray", "daylight"),
    "leaf": ("leaf", "leaves", "plant", "plants", "tree", "trees", "photosynthesis", "chlorophyll", "seedling"),
    "orbit": ("planet", "planets", "orbit", "orbital", "moon", "asteroid", "solar system", "astronomy"),
    "nodes": ("network", "networks", "node", "nodes", "connection", "connections", "processor", "processors", "circuit", "circuits", "data", "computer", "computers", "internet"),
    "wave": ("wave", "waves", "sound", "audio", "signal", "signals", "frequency", "vibration"),
    "gear": ("gear", "gears", "machine", "machines", "mechanism", "mechanisms", "engine", "engines"),
    "drop": ("water", "rain", "moisture", "drop", "droplet", "droplets", "river", "ocean", "evaporation", "precipitation"),
    "cloud": ("cloud", "clouds", "cloud formation", "cloud formations", "cloudscape"),
    "spark": ("energy", "electricity", "electric", "spark", "sparks", "lightning", "heat", "fire"),
    "person": ("person", "people", "human", "humans", "traveler", "traveler", "student", "students", "scientist", "scientists"),
    "box": ("box", "container", "containers", "storage", "package", "packages", "server", "servers", "building", "buildings"),
}

_NEGATION_PREFIX = re.compile(
    r"\b(?:no|not|never|without|avoid(?:ing)?|omit(?:ting)?|exclude(?:d|s|ing)?|don't|dont|"
    r"do\s+not|must\s+not|should\s+not)\b(?:\s+\w+){0,4}\s*$"
)


def demonstration_lookup(text: str) -> tuple[str, ...]:
    """Recognize supported mechanisms without mapping them to unrelated icons.

    This is a capability lookup, not a narration or lesson template. Explicit
    exclusions suppress a mechanism just as they suppress catalog motifs.
    """
    patterns = {
        "shadow": r"\b(?:shadows?|umbra|penumbra)\b",
        "germination": r"\b(?:germinat\w*|radicle|seed\s+(?:growth|sprouts?|grows?))\b",
    }
    selected = []
    for concept, pattern in patterns.items():
        matches = list(re.finditer(pattern, text.lower()))
        if any(not _NEGATION_PREFIX.search(re.split(r"[,.;:!?]", text.lower()[:m.start()])[-1][-60:]) for m in matches):
            selected.append(concept)
    return tuple(selected)


def _mentions(text: str) -> list[tuple[str, bool]]:
    """Return (canonical asset, negated) phrase mentions in deterministic order."""
    if not isinstance(text, str) or not text.strip():
        return []
    found: list[tuple[str, bool]] = []
    # Punctuation and adversative conjunctions end a simple exclusion scope:
    # “no leaves, but show clouds” excludes leaves, not clouds.
    segments = re.split(r"[,.;:!?]+|\b(?:but|however|except|instead)\b", text.lower())
    for segment in segments:
        normalized = re.sub(r"[^a-z0-9']+", " ", segment).strip()
        for visual, phrases in _SEMANTIC_ASSETS.items():
            for phrase in phrases:
                for match in re.finditer(rf"\b{re.escape(phrase)}\b", normalized):
                    prefix = normalized[max(0, match.start() - 60):match.start()]
                    found.append((visual, bool(_NEGATION_PREFIX.search(prefix))))
    return found


def semantic_asset_lookup(text: str) -> tuple[str, ...]:
    """Return positively mentioned available visuals in stable canonical order.

    Simple nearby negations such as “do not show leaves”, “without rain”, or
    “avoid clouds” are exclusions, not semantic asset requirements.
    """
    mentions = _mentions(text)
    return tuple(visual for visual in _SEMANTIC_ASSETS
                 if any(asset == visual and not negated for asset, negated in mentions))


def negated_asset_lookup(text: str) -> tuple[str, ...]:
    """Return explicitly excluded catalog visuals in stable canonical order."""
    mentions = _mentions(text)
    return tuple(visual for visual in _SEMANTIC_ASSETS
                 if any(asset == visual and negated for asset, negated in mentions))


def align_visuals(prompt: str, plan: dict[str, Any]) -> dict[str, Any]:
    """Ensure an explicit prompt concept is represented, repairing one beat at most.

    If the plan already contains every motif associated with the prompt, it is retained.
    Otherwise redundant or unrelated beats are reassigned to missing canonical assets.
    At most one beat per required motif is changed, never exceeding the plan's beat
    budget. Unmapped prompts remain untouched, avoiding fabricated substitutions.
    """
    required = semantic_asset_lookup(prompt)
    forbidden = set(negated_asset_lookup(prompt))
    if not required and not forbidden:
        return plan
    # Remove an explicitly forbidden motif. Prefer visuals semantically named
    # by this beat's label/narration, then a positively requested prompt asset.
    for beat in plan["beats"]:
        current = beat["visual"]
        if current not in forbidden:
            continue
        local = semantic_asset_lookup(f"{beat['label']} {beat['narration']}")
        alternatives = [asset for asset in local if asset not in forbidden]
        if not alternatives:
            alternatives = [asset for asset in required if asset not in forbidden]
        if alternatives:
            beat["visual"] = alternatives[0]

    required = tuple(asset for asset in required if asset not in forbidden)
    required_set = set(required)
    represented = {asset for beat in plan["beats"] for asset in semantic_asset_lookup(beat["visual"])}
    missing = [asset for asset in required if asset not in represented]
    if not missing:
        return plan

    # Replace only redundant/unrelated motifs. Preserve one instance of every
    # already represented prompt concept, and cap changes to the available beats.
    for visual in missing[:len(plan["beats"])]:
        counts = {asset: sum(asset in semantic_asset_lookup(beat["visual"]) for beat in plan["beats"])
                  for asset in required_set}
        replaceable = next((index for index in range(len(plan["beats"]) - 1, -1, -1)
                            if not any(asset in semantic_asset_lookup(plan["beats"][index]["visual"])
                                       and counts.get(asset, 0) <= 1 for asset in required_set)), None)
        if replaceable is None:
            break
        plan["beats"][replaceable]["visual"] = visual
    return plan


def visual_alignment_corrections(prompt: str, original: dict[str, Any], aligned: dict[str, Any]) -> list[str]:
    """Describe deterministic motif corrections for reproducible diagnostics."""
    required = semantic_asset_lookup(prompt)
    if not required:
        return []
    notes = []
    for index, (before, after) in enumerate(zip(original.get("beats", []), aligned["beats"])):
        if before.get("visual") != after["visual"]:
            notes.append(f"deterministic alignment: beats[{index}].visual {before.get('visual')} -> {after['visual']}")
    return notes
