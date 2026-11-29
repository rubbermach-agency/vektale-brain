"""Reusable deterministic illustration geometry for renderer-ready Scene IR primitives.

Specs are normalized around a local origin and expand only to renderer-supported
primitive objects. No renderer changes are required.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping
import math

MAX_PARTS = 64
PALETTE = {
    "cloud01": "cloud01",
    "ink": "#263238", "cream": "#F5E6C8", "red": "#D95D4F",
    "blue": "#4D88A8", "gold": "#E8B85A", "green": "#658B68",
    "wood": "#966B45", "white": "#FFF9ED", "dark": "#35434A",
}

# Declarative local geometry. Coordinates are authored directly, not generated randomly.
_SPECS: dict[str, tuple[tuple[Any, ...], ...]] = {
    "cloud01": (
        # CC0 1.0, Jon Phillips / Open Clip Art Library, Wikimedia Commons
        # File:Cloud01.svg. Simplified from the original cubic outline to a
        # bounded polyline so it uses the existing Scene IR path renderer.
        ("path", ((0,-42),(12,-49),(25,-50),(37,-46),(46,-36),(48,-25),
                  (61,-24),(72,-16),(76,-4),(74,7),(68,15),(71,25),
                  (67,37),(58,43),(46,45),(37,41),(28,49),(16,51),
                  (5,47),(-3,39),(-15,43),(-28,42),(-39,36),(-44,27),
                  (-55,25),(-64,17),(-67,5),(-64,-6),(-56,-14),
                  (-46,-17),(-36,-14),(-33,-25),(-25,-34),(-14,-39),
                  (-4,-39)), "#FFFFFF"),
    ),

    "lantern": (
        ("ellipse", 0, 27, 24, 8, "#263238"), ("rect", 0, 0, 30, 36, "#E8B85A"),
        ("rect", 0, -2, 20, 25, "#FFF9ED"), ("path", ((-15,-18),(-9,-31),(9,-31),(15,-18)), "#263238"),
        ("path", ((-7,-31),(-7,-39),(7,-39),(7,-31)), "#263238"),
        ("path", ((0,-17),(0,13)), "#D95D4F", 2),
    ),
    "mushroom": (
        ("ellipse", 0, 13, 18, 29, "#F5E6C8"),
        ("path", ((-27,2),(-24,-8),(-14,-18),(0,-22),(14,-18),(24,-8),(27,2),(19,8),(-19,8)), "#D95D4F"),
        ("ellipse", -10, -8, 5, 5, "#FFF9ED"), ("ellipse", 8, -12, 6, 5, "#FFF9ED"),
        ("ellipse", 15, -2, 4, 4, "#FFF9ED"), ("ellipse", -3, 1, 4, 4, "#FFF9ED"),
    ),
    "sprout": (
        ("ellipse", 0, 22, 20, 7, "#263238"),
        ("path", ((0,20),(0,-9)), "#658B68", 5),
        ("path", ((0,1),(-10,-9),(-22,-8),(-16,2),(-5,7)), "#658B68"),
        ("path", ((0,-5),(10,-17),(22,-16),(16,-5),(5,1)), "#4D88A8"),
        ("ellipse", 0, -12, 8, 8, "#E8B85A"),
    ),
    "traveler": (
        ("ellipse", 0, 27, 17, 6, "#263238"),
        ("path", ((-8,21),(-10,4),(-5,-3),(6,-3),(10,19)), "#4D88A8"),
        ("path", ((-4,18),(-13,34)), "#263238", 5), ("path", ((7,18),(14,32)), "#263238", 5),
        ("path", ((-7,3),(-19,14)), "#D95D4F", 5), ("path", ((7,3),(17,12)), "#F5E6C8", 5),
        ("ellipse", 0, -12, 19, 21, "#F5E6C8"),
        ("path", ((-18,-14),(-15,-27),(-5,-32),(8,-29),(18,-18),(11,-20),(4,-24),(-4,-19)), "#35434A"),
        ("ellipse", -6, -11, 2.5, 3, "#263238"), ("ellipse", 6, -11, 2.5, 3, "#263238"),
        ("path", ((-4,-3),(0,-1),(4,-3)), "#D95D4F", 1.5),
        ("rect", 13, 8, 11, 23, "#D95D4F"),
    ),
}


def names() -> tuple[str, ...]:
    """Stable catalog of available, original asset designs."""
    return tuple(_SPECS)


def parts(name: str, *, scale: float = 1.0, colors: Mapping[str, str] | None = None) -> list[dict[str, Any]]:
    """Expand an asset into renderer-supported primitive objects.

    `scale` is applied to local geometry; callers may apply instance transforms
    separately. Colors can override palette entries by exact hex value.
    Returned objects are fresh values and safe to mutate.
    """
    if name not in _SPECS:
        raise ValueError(f"unknown illustration asset: {name!r}")
    if isinstance(scale, bool) or not isinstance(scale, (int, float)) or not math.isfinite(scale) or not 0 < scale <= 8:
        raise ValueError("scale must be finite and in (0, 8]")
    overrides = colors or {}
    result: list[dict[str, Any]] = []
    def color(value: str) -> str:
        return overrides.get(value, value)
    for spec in _SPECS[name]:
        kind = spec[0]
        if kind == "ellipse":
            _, x, y, w, h, fill = spec
            result.append({"type": "ellipse", "width": w*scale, "height": h*scale, "fill": color(fill), "transform": {"x": x*scale, "y": y*scale}})
        elif kind == "rect":
            _, x, y, w, h, fill = spec
            result.append({"type": "rect", "width": w*scale, "height": h*scale, "fill": color(fill), "transform": {"x": x*scale, "y": y*scale}})
        else:
            _, points, fill, *stroke = spec
            obj = {"type": "path", "points": [[x*scale,y*scale] for x,y in points], "closed": not stroke, "fill": color(fill) if not stroke else None, "transform": {}}
            if stroke: obj["stroke"] = {"color": color(fill), "width": stroke[0]*scale}
            result.append(obj)
    if len(result) > MAX_PARTS:
        raise ValueError("illustration exceeds primitive budget")
    return result


def spec(name: str) -> dict[str, Any]:
    """Return an immutable-by-convention copy of the raw declarative design."""
    if name not in _SPECS:
        raise ValueError(f"unknown illustration asset: {name!r}")
    return {"id": name, "parts": deepcopy(list(_SPECS[name]))}
