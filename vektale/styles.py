"""Data-only visual style profiles and deterministic palette mapping."""
from __future__ import annotations

from copy import deepcopy
import colorsys
import math
import re
from typing import Any, Mapping


class StyleError(ValueError):
    pass


PROFILES: dict[str, dict[str, Any]] = {
    "cinematic-comic": {
        "background": "#13152B", "outline": "#111225", "outline_width": 2.5,
        "halftone": True, "halftone_opacity": 0.10, "vignette_opacity": 0.18,
        "palette": ["#171A36", "#34466B", "#4FC3D7", "#F4B942", "#E56B6F", "#F7E8CE", "#9266CC"],
        "roles": {"ink": "#111225", "paper": "#F7E8CE", "background": "#171A36", "accent": "#F4B942", "cool": "#4FC3D7", "warm": "#E56B6F"},
    },
    "clean-educational": {
        "background": "#F4F7FB", "outline": "#22314C", "outline_width": 1.3,
        "halftone": False, "halftone_opacity": 0.0, "vignette_opacity": 0.0,
        "palette": ["#243B64", "#2E78A6", "#44A58D", "#E5A13B", "#DD665E", "#F4F7FB", "#7957A6"],
        "roles": {"ink": "#22314C", "paper": "#F4F7FB", "background": "#F4F7FB", "accent": "#E5A13B", "cool": "#2E78A6", "warm": "#DD665E"},
    },
    "atmospheric-cinematic": {
        "background": "#101626", "outline": "#202638", "outline_width": 0.8,
        "halftone": False, "halftone_opacity": 0.0, "vignette_opacity": 0.30,
        "palette": ["#111827", "#263B56", "#376D7C", "#87B9AE", "#E2B36B", "#D7786C", "#DCE0E7"],
        "roles": {"ink": "#202638", "paper": "#DCE0E7", "background": "#263B56", "accent": "#E2B36B", "cool": "#87B9AE", "warm": "#D7786C"},
    },
}
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")


def resolve_style(style: str | Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Resolve a built-in profile or checked overrides without mutating shared data."""
    if style is None:
        return deepcopy(PROFILES["cinematic-comic"])
    if isinstance(style, str):
        if style not in PROFILES:
            raise StyleError(f"unknown visual style: {style}")
        return deepcopy(PROFILES[style])
    if not isinstance(style, Mapping):
        raise StyleError("style must be a profile name or mapping")
    name = style.get("profile", style.get("id", "cinematic-comic"))
    if not isinstance(name, str) or name not in PROFILES:
        raise StyleError(f"unknown visual style: {name!r}")
    result = deepcopy(PROFILES[name])
    overrides = {key: value for key, value in style.items() if key not in {"profile", "id"}}
    allowed = {"background", "outline", "outline_width", "halftone", "halftone_opacity", "vignette_opacity", "palette", "roles"}
    unknown = set(overrides) - allowed
    if unknown:
        raise StyleError(f"unsupported style properties: {', '.join(sorted(unknown))}")
    result.update(overrides)
    if not _COLOR.fullmatch(result["background"]) or not _COLOR.fullmatch(result["outline"]):
        raise StyleError("style colors must be #RRGGBB or #RRGGBBAA")
    for key in ("outline_width", "halftone_opacity", "vignette_opacity"):
        value = result[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise StyleError(f"{key} must be a finite non-negative number")
    if result["halftone_opacity"] > 1 or result["vignette_opacity"] > 1:
        raise StyleError("style overlay opacities must be between 0 and 1")
    if not isinstance(result["halftone"], bool):
        raise StyleError("halftone must be a boolean")
    if not isinstance(result["palette"], list) or not result["palette"] or any(not isinstance(c, str) or not _COLOR.fullmatch(c) for c in result["palette"]):
        raise StyleError("palette must be a non-empty array of hex colors")
    if not isinstance(result["roles"], Mapping) or any(not isinstance(k, str) or not isinstance(v, str) or not _COLOR.fullmatch(v) for k, v in result["roles"].items()):
        raise StyleError("roles must map names to hex colors")
    return result


def restyle_color(color: str, profile: Mapping[str, Any], role: str | None = None) -> str:
    """Map a source color into the selected palette, retaining nearest lightness.

    Explicit semantic roles are preferred. Otherwise the nearest palette hue and
    lightness are selected, allowing the same authored geometry to take new art direction.
    """
    if not isinstance(color, str) or not _COLOR.fullmatch(color):
        raise StyleError(f"invalid source color: {color!r}")
    if role and role in profile.get("roles", {}):
        return str(profile["roles"][role])[:7]
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    hue, lightness, saturation = colorsys.rgb_to_hls(r, g, b)
    swatches = profile["palette"]
    def score(candidate: str) -> float:
        cr, cg, cb = (int(candidate[i:i + 2], 16) / 255 for i in (1, 3, 5))
        ch, cl, _ = colorsys.rgb_to_hls(cr, cg, cb)
        hue_distance = min(abs(hue - ch), 1 - abs(hue - ch))
        return hue_distance * 0.70 + abs(lightness - cl) * 0.30
    selected = min(swatches, key=score)
    return selected[:7]


def svg_style_defs(width: int, height: int, profile: Mapping[str, Any]) -> str:
    """Return bounded in-document SVG definitions and subtle profile overlays."""
    chunks: list[str] = []
    if profile.get("halftone") and profile.get("halftone_opacity", 0) > 0:
        dot = profile.get("outline", "#111225")
        chunks.append(f'<pattern id="vektale-halftone" width="8" height="8" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="1" fill="{dot}"/></pattern>')
    if profile.get("vignette_opacity", 0) > 0:
        chunks.append('<radialGradient id="vektale-vignette"><stop offset="58%" stop-color="#000000" stop-opacity="0"/><stop offset="100%" stop-color="#000000" stop-opacity="1"/></radialGradient>')
    if not chunks:
        return ""
    return "<defs>" + "".join(chunks) + "</defs>"


def svg_style_overlay(width: int, height: int, profile: Mapping[str, Any]) -> str:
    """Return optional art-direction overlays after scene compositing."""
    chunks: list[str] = []
    halftone = float(profile.get("halftone_opacity", 0))
    if profile.get("halftone") and halftone > 0:
        chunks.append(f'<rect width="{width}" height="{height}" fill="url(#vektale-halftone)" opacity="{halftone:.6g}" pointer-events="none"/>')
    vignette = float(profile.get("vignette_opacity", 0))
    if vignette > 0:
        chunks.append(f'<rect width="{width}" height="{height}" fill="url(#vektale-vignette)" opacity="{vignette:.6g}" pointer-events="none"/>')
    return "".join(chunks)
