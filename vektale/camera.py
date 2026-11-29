"""Deterministic camera track evaluation for Scene IR.

Camera coordinates are the world-space point at the viewport center. Optional
layer ``depth`` scales camera motion: 0 is screen-locked, 1 follows the world.
"""
from __future__ import annotations

import math
from typing import Any, Mapping


class CameraError(ValueError):
    """Camera state or timeline is invalid."""


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise CameraError(f"{label} must be a finite number")
    return float(value)


def sample_track(base: float, keyframes: list[Mapping[str, Any]], prop: str, time: float) -> float:
    """Sample a sorted or unsorted scalar keyframe track using right-key easing."""
    t = _finite(time, "time")
    rows = sorted((row for row in keyframes if row.get("property") == prop), key=lambda row: _finite(row.get("time"), "keyframe time"))
    if not rows or t < _finite(rows[0].get("time"), "keyframe time"):
        return _finite(base, prop)
    left = rows[0]
    lt = _finite(left.get("time"), "keyframe time")
    lv = _finite(left.get("value"), f"{prop} value")
    if t == lt:
        return lv
    for right in rows[1:]:
        rt = _finite(right.get("time"), "keyframe time")
        rv = _finite(right.get("value"), f"{prop} value")
        if t <= rt:
            if t == rt:
                return rv
            easing = right.get("easing", "linear")
            u = (t - lt) / (rt - lt)
            if easing == "step":
                u = 0.0
            elif easing == "easeInOut":
                u = u * u * (3.0 - 2.0 * u)
            elif easing == "easeIn":
                u = u * u
            elif easing == "easeOut":
                u = 1.0 - (1.0 - u) * (1.0 - u)
            elif easing != "linear":
                raise CameraError(f"unsupported easing: {easing!r}")
            return lv + (rv - lv) * u
        left, lt, lv = right, rt, rv
    return lv


def evaluate_camera(camera: Mapping[str, Any] | None, time: float, width: float, height: float) -> dict[str, float]:
    """Return interpolated x/y/zoom/rotation, defaulting to a centered camera."""
    w, h = _finite(width, "width"), _finite(height, "height")
    if w <= 0 or h <= 0:
        raise CameraError("camera viewport dimensions must be positive")
    if camera is None:
        camera = {}
    if not isinstance(camera, Mapping):
        raise CameraError("camera must be an object")
    transform = camera.get("transform", {})
    if not isinstance(transform, Mapping):
        raise CameraError("camera.transform must be an object")
    frames = camera.get("keyframes", [])
    if not isinstance(frames, list):
        raise CameraError("camera.keyframes must be an array")
    result = {
        "x": sample_track(_finite(transform.get("x", w / 2), "camera x"), frames, "x", time),
        "y": sample_track(_finite(transform.get("y", h / 2), "camera y"), frames, "y", time),
        "zoom": sample_track(_finite(transform.get("zoom", 1.0), "camera zoom"), frames, "zoom", time),
        "rotation": sample_track(_finite(transform.get("rotation", 0.0), "camera rotation"), frames, "rotation", time),
    }
    if result["zoom"] <= 0 or result["zoom"] > 100:
        raise CameraError("camera zoom must be in (0, 100]")
    return result


def svg_transform(state: Mapping[str, float], width: float, height: float, depth: float = 1.0) -> str:
    """Build an SVG transform for a camera-relative layer (depth 0..1)."""
    w, h, d = _finite(width, "width"), _finite(height, "height"), _finite(depth, "layer depth")
    if not 0 <= d <= 1:
        raise CameraError("layer depth must be in [0, 1]")
    x, y = _finite(state.get("x"), "camera x"), _finite(state.get("y"), "camera y")
    zoom = _finite(state.get("zoom"), "camera zoom")
    rotation = _finite(state.get("rotation"), "camera rotation")
    effective_zoom = 1.0 + (zoom - 1.0) * d
    effective_rotation = rotation * d
    effective_x = w / 2 + (x - w / 2) * d
    effective_y = h / 2 + (y - h / 2) * d
    fmt = lambda n: format(n, ".8g")
    return (f"translate({fmt(w / 2)} {fmt(h / 2)}) "
            f"scale({fmt(effective_zoom)}) rotate({fmt(-effective_rotation)}) "
            f"translate({fmt(-effective_x)} {fmt(-effective_y)})")
