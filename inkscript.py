"""INKScript source parser and compiler for VEKTALE Scene IR.

INKScript intentionally uses JSON syntax (a compact, familiar YAML-like data DSL)
so parsing requires only Python's standard library and source remains non-executable.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any


class InkScriptError(ValueError):
    """Invalid INKScript source or scene data."""


def parse(source: str) -> dict[str, Any]:
    """Parse INKScript JSON text and validate its Scene IR structure."""
    try:
        scene = json.loads(source, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"non-finite number {value}")))
    except (json.JSONDecodeError, ValueError) as exc:
        raise InkScriptError(f"invalid INKScript: {exc}") from exc
    validate(scene)
    return scene


def validate(scene: Any) -> None:
    """Raise InkScriptError if scene violates essential Scene IR v1 constraints."""
    def need(ok: bool, message: str) -> None:
        if not ok:
            raise InkScriptError(message)

    def number(v: Any) -> bool:
        return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)

    need(isinstance(scene, dict), "scene must be an object")
    need(scene.get("format") == "vektale-scene", "format must be 'vektale-scene'")
    need(scene.get("version") == 1, "version must be 1")
    for field in ("id", "name"):
        need(isinstance(scene.get(field), str) and bool(scene[field]), f"{field} must be a non-empty string")
    canvas = scene.get("canvas")
    need(isinstance(canvas, dict), "canvas must be an object")
    for field in ("width", "height", "fps"):
        value = canvas.get(field)
        need(isinstance(value, int) and not isinstance(value, bool), f"canvas.{field} must be an integer")
        need(value > 0 and (field != "fps" or value <= 240), f"canvas.{field} is out of range")
    need(number(canvas.get("duration")) and canvas["duration"] > 0, "canvas.duration must be positive")
    layers = scene.get("layers")
    need(isinstance(layers, list), "layers must be an array")
    ids: set[str] = set()
    def unique_id(value: Any, label: str) -> None:
        need(isinstance(value, str) and bool(value), f"{label}.id must be a non-empty string")
        need(value not in ids, f"duplicate id: {value}")
        ids.add(value)

    for li, layer in enumerate(layers):
        need(isinstance(layer, dict), f"layers[{li}] must be an object")
        unique_id(layer.get("id"), f"layers[{li}]")
        need(isinstance(layer.get("name"), str), f"layers[{li}].name must be a string")
        need(isinstance(layer.get("visible"), bool) and isinstance(layer.get("locked"), bool), f"layers[{li}] needs visible/locked booleans")
        objects = layer.get("objects")
        need(isinstance(objects, list), f"layers[{li}].objects must be an array")
        for oi, obj in enumerate(objects):
            label = f"layers[{li}].objects[{oi}]"
            need(isinstance(obj, dict), f"{label} must be an object")
            unique_id(obj.get("id"), label)
            need(isinstance(obj.get("type"), str) and bool(obj["type"]), f"{label}.type must be a string")
            transform = obj.get("transform")
            need(isinstance(transform, dict), f"{label}.transform must be an object")
            for key, default in (("x", 0), ("y", 0), ("rotation", 0), ("scaleX", 1), ("scaleY", 1)):
                need(number(transform.get(key, default)), f"{label}.transform.{key} must be finite")
            frames = obj.get("keyframes", [])
            need(isinstance(frames, list), f"{label}.keyframes must be an array")
            seen: set[tuple[str, float]] = set()
            for fi, frame in enumerate(frames):
                flabel = f"{label}.keyframes[{fi}]"
                need(isinstance(frame, dict), f"{flabel} must be an object")
                t, prop, val = frame.get("time"), frame.get("property"), frame.get("value")
                need(number(t) and 0 <= t <= canvas["duration"], f"{flabel}.time out of range")
                need(prop in {"x", "y", "rotation", "scaleX", "scaleY", "opacity"}, f"{flabel}.property is unsupported")
                need(number(val), f"{flabel}.value must be finite")
                need(prop != "opacity" or 0 <= val <= 1, f"{flabel}.opacity out of range")
                key = (prop, t)
                need(key not in seen, f"duplicate keyframe at {t} for {prop}")
                seen.add(key)
                need(frame.get("easing", "linear") in {"linear", "step", "easeInOut"}, f"{flabel}.easing is unsupported")


def loads(source: str) -> dict[str, Any]:
    """Alias for parse."""
    return parse(source)


def load(path: str | Path) -> dict[str, Any]:
    """Read and parse an INKScript file."""
    return parse(Path(path).read_text(encoding="utf-8"))


def dumps(scene: dict[str, Any], *, indent: int = 2) -> str:
    """Validate and serialize Scene IR as INKScript."""
    validate(scene)
    return json.dumps(scene, ensure_ascii=False, indent=indent, allow_nan=False) + "\n"
