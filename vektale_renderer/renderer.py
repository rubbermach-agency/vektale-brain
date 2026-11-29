"""Small, headless Scene IR v1 renderer. Output is standards-based SVG."""

from __future__ import annotations

import argparse
import base64
import binascii
from collections import OrderedDict
import json
import math
from pathlib import Path
import re
import sys
from typing import Any, Mapping
from xml.sax.saxutils import escape
from io import BytesIO

from vektale.camera import CameraError, evaluate_camera, svg_transform
from vektale.styles import (PROFILES, StyleError, resolve_style, restyle_color,
                            svg_style_defs, svg_style_overlay)


class RenderError(ValueError):
    """The requested scene value cannot be represented by this renderer."""


_COLOR = re.compile(r"^#[0-9a-fA-F]{6}(?:[0-9a-fA-F]{2})?$")
_PROPS = {"x", "y", "rotation", "scaleX", "scaleY", "opacity"}
_STATIC_OBJECT_CACHE_MAX = 4096
_STATIC_OBJECT_CACHE_MAX_BYTES = 16 * 1024 * 1024
_STATIC_OBJECT_CACHE: OrderedDict[tuple[str, str], tuple[str, int]] = OrderedDict()
_STATIC_OBJECT_CACHE_BYTES = 0
_STATIC_OBJECT_CACHE_HITS = 0
_STATIC_OBJECT_CACHE_MISSES = 0
_STATIC_OBJECT_CACHE_EVICTIONS = 0
_MAX_IMAGE_BYTES = 2 * 1024 * 1024
_MAX_IMAGE_PIXELS = 8 * 1024 * 1024
_DATA_URI = re.compile(r"^data:(image/png|image/jpeg);base64,([A-Za-z0-9+/]+={0,2})$")


def clear_render_cache() -> None:
    """Clear cached SVG fragments and reset counters for deterministic benchmarks."""
    global _STATIC_OBJECT_CACHE_BYTES, _STATIC_OBJECT_CACHE_HITS, _STATIC_OBJECT_CACHE_MISSES, _STATIC_OBJECT_CACHE_EVICTIONS
    _STATIC_OBJECT_CACHE.clear()
    _STATIC_OBJECT_CACHE_BYTES = 0
    _STATIC_OBJECT_CACHE_HITS = 0
    _STATIC_OBJECT_CACHE_MISSES = 0
    _STATIC_OBJECT_CACHE_EVICTIONS = 0


def render_cache_info() -> dict[str, int]:
    """Return bounded-cache counters useful for profiling and diagnostics."""
    return {"size": len(_STATIC_OBJECT_CACHE), "max_size": _STATIC_OBJECT_CACHE_MAX,
            "bytes": _STATIC_OBJECT_CACHE_BYTES, "max_bytes": _STATIC_OBJECT_CACHE_MAX_BYTES,
            "hits": _STATIC_OBJECT_CACHE_HITS, "misses": _STATIC_OBJECT_CACHE_MISSES,
            "evictions": _STATIC_OBJECT_CACHE_EVICTIONS}


def _num(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RenderError(f"{name} must be a finite number")
    return float(value)


def _color(value: Any, default: str = "none") -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not _COLOR.fullmatch(value):
        raise RenderError(f"unsupported color: {value!r}; expected #RRGGBB or #RRGGBBAA")
    return value[:7]


def _opacity(value: Any) -> tuple[str, str]:
    if value is None:
        return "none", "1"
    color = _color(value)
    if len(value) == 9:
        return color, f'{int(value[7:9], 16) / 255:.6g}'
    return color, "1"


def sample_value(base: float, keyframes: list[Mapping[str, Any]], prop: str, time: float) -> float:
    """Sample one animatable property using Scene IR v1 interpolation semantics."""
    frames = sorted((f for f in keyframes if f.get("property") == prop), key=lambda f: f["time"])
    if not frames:
        return base
    if time < frames[0]["time"]:
        return base
    left = frames[0]
    if time == left["time"]:
        return _num(left["value"], f"{prop} keyframe value")
    for right in frames[1:]:
        if time == right["time"]:
            return _num(right["value"], f"{prop} keyframe value")
        if time < right["time"]:
            a, b = _num(left["value"], prop), _num(right["value"], prop)
            easing = right.get("easing", "linear")
            if easing == "step":
                return a
            amount = (time - left["time"]) / (right["time"] - left["time"])
            if easing == "easeInOut":
                amount = amount * amount * (3 - 2 * amount)
            elif easing != "linear":
                raise RenderError(f"unsupported easing: {easing!r}")
            return a + (b - a) * amount
        left = right
    return _num(left["value"], f"{prop} keyframe value")


def _fmt(n: float) -> str:
    return format(n, ".8g")


def _embedded_image(obj: Mapping[str, Any]) -> tuple[str, int, int]:
    raw = obj.get("data")
    if not isinstance(raw, str) or not raw:
        raise RenderError("image requires embedded base64 PNG/JPEG data")
    match = _DATA_URI.fullmatch(raw)
    declared = match.group(1) if match else None
    encoded = match.group(2) if match else raw
    if len(encoded) > ((_MAX_IMAGE_BYTES + 2) // 3) * 4:
        raise RenderError("embedded image exceeds 2 MiB")
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise RenderError("image data must be valid base64") from exc
    if len(data) > _MAX_IMAGE_BYTES:
        raise RenderError("embedded image exceeds 2 MiB")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    else:
        raise RenderError("only PNG and JPEG raster images are supported")
    if declared is not None and declared != mime:
        raise RenderError("image data URI MIME type does not match its bytes")
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError as exc:
        raise RenderError("embedded raster images require Pillow (pip install pillow)") from exc
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format not in ("PNG", "JPEG"):
                raise RenderError("only PNG and JPEG raster images are supported")
            width, height = image.size
            if width < 1 or height < 1 or width * height > _MAX_IMAGE_PIXELS:
                raise RenderError("image dimensions exceed 8 megapixels")
            image.verify()
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise RenderError("invalid or unsafe raster image") from exc
    return "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii"), width, height


def _render_image(obj: Mapping[str, Any], common: str) -> str:
    uri, _, _ = _embedded_image(obj)
    w, h = _num(obj.get("width"), "image width"), _num(obj.get("height"), "image height")
    if w <= 0 or h <= 0:
        raise RenderError("image dimensions must be positive")
    preserve = obj.get("preserveAspectRatio", "xMidYMid slice")
    if preserve not in ("xMidYMid slice", "xMidYMid meet", "none"):
        raise RenderError("unsupported preserveAspectRatio")
    ident = "image-" + re.sub(r"[^A-Za-z0-9_.-]", "_", str(obj.get("id", "object")))
    mask = obj.get("mask")
    clip = prefix = ""
    if mask is not None:
        if not isinstance(mask, Mapping) or mask.get("type") not in ("circle", "rect"):
            raise RenderError("image mask must be a circle or rect")
        if mask["type"] == "circle":
            prefix = f'<defs><clipPath id="{ident}-clip"><circle cx="0" cy="0" r="{_fmt(min(w,h)/2)}"/></clipPath></defs>'
        else:
            mw, mh = _num(mask.get("width", w), "mask width"), _num(mask.get("height", h), "mask height")
            if mw <= 0 or mh <= 0: raise RenderError("mask dimensions must be positive")
            prefix = f'<defs><clipPath id="{ident}-clip"><rect x="{_fmt(-mw/2)}" y="{_fmt(-mh/2)}" width="{_fmt(mw)}" height="{_fmt(mh)}"/></clipPath></defs>'
        clip = f' clip-path="url(#{ident}-clip)"'
    return f'{prefix}<image {common} x="{_fmt(-w/2)}" y="{_fmt(-h/2)}" width="{_fmt(w)}" height="{_fmt(h)}" href="{uri}" preserveAspectRatio="{preserve}"{clip}/>'


def _render_object(obj: Mapping[str, Any], time: float,
                   style: Mapping[str, Any] | None = None) -> str:
    kind = obj.get("type")
    if kind not in {"rect", "ellipse", "path", "text", "image"}:
        raise RenderError(f"unsupported object type: {kind!r}")
    transform = obj.get("transform") or {}
    frames = obj.get("keyframes") or []
    values = {p: sample_value(_num(transform.get(p, obj.get("opacity", 1) if p == "opacity" else 1 if p in {"scaleX", "scaleY"} else 0), p), frames, p, time) for p in _PROPS}
    if not 0 <= values["opacity"] <= 1:
        raise RenderError("sampled opacity must be between 0 and 1")
    matrix = f'translate({_fmt(values["x"])} {_fmt(values["y"])}) rotate({_fmt(values["rotation"])}) scale({_fmt(values["scaleX"])} {_fmt(values["scaleY"])})'
    common = f'transform="{matrix}" opacity="{_fmt(values["opacity"])}"'
    if kind == "image":
        return _render_image(obj, common)
    fill, fill_op = _opacity(obj.get("fill"))
    if obj.get("keepColors"):
        style = None
    if style is not None and fill != "none":
        fill = restyle_color(fill, style, obj.get("styleRole"))
    alpha = f' fill-opacity="{fill_op}"' if fill_op != "1" else ""
    if kind == "rect":
        w, h = _num(obj.get("width"), "width"), _num(obj.get("height"), "height")
        if w <= 0 or h <= 0: raise RenderError("rect dimensions must be positive")
        if style is not None and "stroke" not in obj and style.get("outline_width", 0) > 0:
            return f'<rect {common} x="{_fmt(-w/2)}" y="{_fmt(-h/2)}" width="{_fmt(w)}" height="{_fmt(h)}" fill="{fill}"{alpha} stroke="{style["outline"]}" stroke-width="{_fmt(style["outline_width"])}" stroke-linejoin="round"/>'
        return f'<rect {common} x="{_fmt(-w/2)}" y="{_fmt(-h/2)}" width="{_fmt(w)}" height="{_fmt(h)}" fill="{fill}"{alpha}/>'
    if kind == "ellipse":
        w, h = _num(obj.get("width"), "width"), _num(obj.get("height"), "height")
        if w <= 0 or h <= 0: raise RenderError("ellipse dimensions must be positive")
        if style is not None and "stroke" not in obj and style.get("outline_width", 0) > 0:
            return f'<ellipse {common} rx="{_fmt(w/2)}" ry="{_fmt(h/2)}" fill="{fill}"{alpha} stroke="{style["outline"]}" stroke-width="{_fmt(style["outline_width"])}"/>'
        return f'<ellipse {common} rx="{_fmt(w/2)}" ry="{_fmt(h/2)}" fill="{fill}"{alpha}/>'
    if kind == "path":
        points = obj.get("points")
        if not isinstance(points, list) or len(points) < 2: raise RenderError("path requires at least two points")
        coords = [( _num(p[0], "point x"), _num(p[1], "point y")) for p in points if isinstance(p, (list, tuple)) and len(p) == 2]
        if len(coords) != len(points): raise RenderError("each path point must be an [x,y] pair")
        d = "M " + " L ".join(f"{_fmt(x)} {_fmt(y)}" for x, y in coords) + (" Z" if obj.get("closed", False) else "")
        extra = obj.get("subpaths") or []
        if not isinstance(extra, list) or len(extra) > 256: raise RenderError("subpaths must be a list of at most 256 point lists")
        for sub in extra:
            if not isinstance(sub, list) or len(sub) < 2: raise RenderError("each subpath requires at least two points")
            sc = [(_num(p[0], "point x"), _num(p[1], "point y")) for p in sub if isinstance(p, (list, tuple)) and len(p) == 2]
            if len(sc) != len(sub): raise RenderError("each subpath point must be an [x,y] pair")
            d += " M " + " L ".join(f"{_fmt(x)} {_fmt(y)}" for x, y in sc) + (" Z" if obj.get("closed", False) else "")
        rule = ' fill-rule="evenodd"' if obj.get("fillRule") == "evenodd" else ""
        stroke = obj.get("stroke") or {}
        scolor, sop = _opacity(stroke.get("color")) if stroke.get("color") is not None else ("none", "1")
        if style is not None and scolor != "none":
            scolor = restyle_color(scolor, style, obj.get("strokeRole"))
        sw = _num(stroke.get("width", 1), "stroke width")
        if style is not None and "stroke" not in obj and style.get("outline_width", 0) > 0:
            scolor, sop, sw = style["outline"], "1", float(style["outline_width"])
        if sw <= 0: raise RenderError("stroke width must be positive")
        return f'<path {common} d="{d}" fill="{fill}"{alpha}{rule} stroke="{scolor}" stroke-opacity="{sop}" stroke-width="{_fmt(sw)}" stroke-linecap="round" stroke-linejoin="round"/>'
    text = obj.get("text")
    if not isinstance(text, str): raise RenderError("text object requires string text")
    size = _num(obj.get("fontSize", 16), "fontSize")
    if size <= 0: raise RenderError("fontSize must be positive")
    family = escape(str(obj.get("fontFamily", "sans-serif")), {'"': "&quot;"})
    return f'<text {common} text-anchor="middle" dominant-baseline="central" font-family="{family}" font-size="{_fmt(size)}" fill="{fill}"{alpha}>{escape(text)}</text>'
def _render_cached_static_object(obj: Mapping[str, Any], style: Mapping[str, Any] | None,
                                 time: float) -> str:
    """Cache only objects whose serialized fragment cannot vary with frame time."""
    global _STATIC_OBJECT_CACHE_BYTES, _STATIC_OBJECT_CACHE_HITS, _STATIC_OBJECT_CACHE_MISSES, _STATIC_OBJECT_CACHE_EVICTIONS
    if obj.get("keyframes"):
        return _render_object(obj, time, style)
    key = (json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False),
           json.dumps(style, sort_keys=True, separators=(",", ":"), ensure_ascii=False) if style is not None else "")
    entry = _STATIC_OBJECT_CACHE.get(key)
    if entry is not None:
        _STATIC_OBJECT_CACHE_HITS += 1
        _STATIC_OBJECT_CACHE.move_to_end(key)
        return entry[0]
    _STATIC_OBJECT_CACHE_MISSES += 1
    fragment = _render_object(obj, 0, style)
    entry_bytes = len(key[0].encode("utf-8")) + len(key[1].encode("utf-8")) + len(fragment.encode("utf-8"))
    if entry_bytes <= _STATIC_OBJECT_CACHE_MAX_BYTES:
        _STATIC_OBJECT_CACHE[key] = (fragment, entry_bytes)
        _STATIC_OBJECT_CACHE_BYTES += entry_bytes
        while (len(_STATIC_OBJECT_CACHE) > _STATIC_OBJECT_CACHE_MAX or
               _STATIC_OBJECT_CACHE_BYTES > _STATIC_OBJECT_CACHE_MAX_BYTES):
            _, (_, evicted_bytes) = _STATIC_OBJECT_CACHE.popitem(last=False)
            _STATIC_OBJECT_CACHE_BYTES -= evicted_bytes
            _STATIC_OBJECT_CACHE_EVICTIONS += 1
    return fragment


def _resolve_instance(scene: Mapping[str, Any], obj: Mapping[str, Any], time: float = 0) -> list[dict[str, Any]]:
    """Expand a bounded v2 primitive/group or procedural character definition."""
    ref = obj.get("ref")
    definitions = scene.get("definitions", {})
    if not isinstance(ref, str) or not isinstance(definitions, Mapping):
        raise RenderError("instance requires a resolvable local definition reference")
    definition = next((entry for category in ("characters", "environments")
                       for entry in definitions.get(category, [])
                       if isinstance(entry, Mapping) and entry.get("id") == ref), None)
    if definition is None or not isinstance(definition.get("root"), Mapping):
        raise RenderError(f"definition has no renderable root: {ref!r}")
    root = definition["root"]
    parent = obj.get("transform", {})
    if not isinstance(parent, Mapping):
        raise RenderError("instance transform must be an object")
    if root.get("type") == "procedural-rig":
        try:
            from vektale.character import CharacterDesign, CharacterRig, character_geometry
            joints = root.get("joints", [])
            if not isinstance(joints, list) or not joints or len(joints) > 128:
                raise RenderError("procedural rig must contain 1..128 joints")
            rig = CharacterRig.from_definition(definition)
            for joint in joints:
                if not isinstance(joint, Mapping):
                    raise RenderError("procedural rig joints must be objects")
                track = joint.get("keyframes", [])
                if not isinstance(track, list) or len(track) > 256:
                    raise RenderError("joint keyframes must be a list of at most 256 entries")
                if track:
                    if any(frame.get("property") != "angle" or frame.get("time", -1) < 0
                           for frame in track if isinstance(frame, Mapping)):
                        raise RenderError("joint tracks support non-negative angle keyframes only")
                    if any(not isinstance(frame, Mapping) for frame in track):
                        raise RenderError("joint keyframes must be objects")
                    rig.set_angle(joint["name"], sample_value(rig.angles[joint["name"]], track, "angle", time))
            design_data = root.get("design", {})
            expression = design_data.get("expression", "neutral")
            for entry in design_data.get("expressions", [])[:64]:
                if isinstance(entry, Mapping) and _num(entry.get("time", 0), "expression time") <= time:
                    expression = entry.get("expression", expression)
            design = CharacterDesign(
                str(definition.get("id", "character")),
                colors=design_data.get("colors", CharacterDesign("default").colors),
                widths=design_data.get("widths", CharacterDesign("default").widths),
                head_radius=design_data.get("head_radius", 10),
                outfit=design_data.get("outfit"),
                expression=expression,
                hair_style=design_data.get("hair_style", "short"),
            )
            geometry = character_geometry(rig, design)
            for window in design_data.get("holdWindows", [])[:64]:
                if isinstance(window, Mapping) and _num(window.get("start", 0), "hold start") <= time <= _num(window.get("end", 0), "hold end"):
                    wx, wy, _ = rig.fk()["right_wrist"]
                    lx, ly, _ = rig.fk()["left_wrist"]
                    geometry["parts"].append({"name": "held_prop", "kind": "polygon", "color": str(window.get("color", "#C8813A")),
                                              "points": [[min(wx, lx) - 5, min(wy, ly) - 10], [max(wx, lx) + 5, min(wy, ly) - 10],
                                                         [max(wx, lx) + 5, max(wy, ly) + 4], [min(wx, lx) - 5, max(wy, ly) + 4]]})
            keep = bool(design_data.get("keepColors"))
            prototypes = []
            for part in geometry["parts"]:
                if part["kind"] == "segment":
                    prototypes.append({"type": "path", "points": [part["from"], part["to"]],
                                       "stroke": {"color": part["color"], "width": part["width"]},
                                       "transform": {}})
                elif part["kind"] == "polyline":
                    prototypes.append({"type": "path", "points": part["points"],
                                       "stroke": {"color": part["color"], "width": part["width"]},
                                       "transform": {}})
                elif part["kind"] == "circle":
                    diameter = part["radius"] * 2
                    prototypes.append({"type": "ellipse", "width": diameter, "height": diameter,
                                       "fill": part["color"],
                                       "transform": {"x": part["center"][0], "y": part["center"][1]}})
                elif part["kind"] == "polygon":
                    prototypes.append({"type": "path", "points": part["points"], "closed": True,
                                       "fill": part["color"], "transform": {}})
            if keep:
                for proto in prototypes:
                    proto["keepColors"] = True
        except (KeyError, TypeError, ValueError) as exc:
            raise RenderError(f"invalid procedural character {ref!r}: {exc}") from exc
    else:
        children = root.get("objects", root.get("children"))
        prototypes = children if isinstance(children, list) else [root]
    if len(prototypes) > 256:
        raise RenderError("instance definition exceeds 256 primitive children")
    expanded: list[dict[str, Any]] = []
    compose = bool(obj.get("composeKeyframes")) and isinstance(obj.get("keyframes"), list)
    if compose:
        # Sample the instance's own track once and treat it as the parent transform,
        # so children keep their rig-local layout instead of inheriting raw keyframes.
        frames = obj["keyframes"]
        sampled = dict(parent)
        for prop, default in (("x", 0), ("y", 0), ("rotation", 0), ("scaleX", 1), ("scaleY", 1)):
            sampled[prop] = sample_value(_num(parent.get(prop, default), f"instance {prop}"), frames, prop, time)
        parent = sampled
    for index, proto in enumerate(prototypes):
        if not isinstance(proto, Mapping) or proto.get("type") not in {"rect", "ellipse", "path", "text", "image"}:
            raise RenderError(f"unsupported definition primitive in {ref!r}")
        local = dict(proto)
        child_transform = local.get("transform", {})
        if not isinstance(child_transform, Mapping):
            raise RenderError("definition child transform must be an object")
        parent_x, parent_y = _num(parent.get("x", 0), "instance x"), _num(parent.get("y", 0), "instance y")
        parent_rotation = math.radians(_num(parent.get("rotation", 0), "instance rotation"))
        parent_sx, parent_sy = _num(parent.get("scaleX", 1), "instance scaleX"), _num(parent.get("scaleY", 1), "instance scaleY")
        child_x, child_y = _num(child_transform.get("x", 0), "child x"), _num(child_transform.get("y", 0), "child y")
        local["transform"] = {
            "x": parent_x + child_x * math.cos(parent_rotation) * parent_sx - child_y * math.sin(parent_rotation) * parent_sy,
            "y": parent_y + child_x * math.sin(parent_rotation) * parent_sx + child_y * math.cos(parent_rotation) * parent_sy,
            "rotation": _num(parent.get("rotation", 0), "instance rotation") + _num(child_transform.get("rotation", 0), "child rotation"),
            "scaleX": parent_sx * _num(child_transform.get("scaleX", 1), "child scaleX"),
            "scaleY": parent_sy * _num(child_transform.get("scaleY", 1), "child scaleY"),
        }
        local["id"] = f"{obj.get('id', 'instance')}-{index}"
        if "keyframes" in obj and not compose:
            local["keyframes"] = obj["keyframes"]
        elif compose and "opacity" in obj:
            local["opacity"] = obj["opacity"]
        expanded.append(local)
    return expanded


def _resolve_camera_target(scene: Mapping[str, Any], camera: Mapping[str, Any], time: float,
                           state: dict[str, float]) -> dict[str, float]:
    target = camera.get("target", camera.get("follow"))
    if not isinstance(target, str):
        return state
    for layer in scene.get("layers", []):
        for obj in layer.get("objects", []):
            if obj.get("id") == target:
                transform = obj.get("transform", {})
                frames = obj.get("keyframes", [])
                result = dict(state)
                result["x"] = sample_value(_num(transform.get("x", state["x"]), "target x"), frames, "x", time)
                result["y"] = sample_value(_num(transform.get("y", state["y"]), "target y"), frames, "y", time)
                offset = camera.get("offset", {})
                if isinstance(offset, Mapping):
                    result["x"] += _num(offset.get("x", 0), "camera offset x")
                    result["y"] += _num(offset.get("y", 0), "camera offset y")
                return result
    raise RenderError(f"camera target does not exist: {target!r}")


def render_frame(scene: Mapping[str, Any], time: float = 0, background: str | None = None,
                 style: str | Mapping[str, Any] | None = None, *, use_cache: bool = True) -> str:
    """Render a Scene IR mapping into a complete SVG document at time in seconds."""
    t = _num(time, "time")
    canvas = scene.get("canvas")
    if not isinstance(canvas, Mapping): raise RenderError("scene requires canvas")
    width, height = int(canvas["width"]), int(canvas["height"])
    if width <= 0 or height <= 0: raise RenderError("canvas dimensions must be positive")
    selected_style: str | Mapping[str, Any] | None = style
    if selected_style is None:
        styles = scene.get("styles")
        if isinstance(styles, list) and styles:
            first = styles[0]
            selected_style = first if isinstance(first, Mapping) and first.get("profile") else None
    try:
        profile = resolve_style(selected_style) if selected_style is not None else None
    except StyleError as exc:
        raise RenderError(str(exc)) from exc
    chunks = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">']
    if profile is not None:
        chunks.append(svg_style_defs(width, height, profile))
    bg_value = background if background is not None else (profile.get("background") if profile is not None else scene.get("background"))
    if bg_value is not None:
        bg, alpha = _opacity(bg_value)
        chunks.append(f'<rect width="100%" height="100%" fill="{bg}" fill-opacity="{alpha}"/>')
    camera = scene.get("camera") if scene.get("version", 1) == 2 or "camera" in scene else None
    try:
        camera_state = evaluate_camera(camera, t, width, height)
        if isinstance(camera, Mapping):
            camera_state = _resolve_camera_target(scene, camera, t, camera_state)
    except CameraError as exc:
        raise RenderError(str(exc)) from exc
    for layer in scene.get("layers", []):
        if not layer.get("visible", True): continue
        opacity = _num(layer.get("opacity", 1), "layer opacity")
        if not 0 <= opacity <= 1: raise RenderError("layer opacity must be between 0 and 1")
        depth = layer.get("parallax", 1.0) if camera is not None else 1.0
        try:
            transform = svg_transform(camera_state, width, height, depth) if camera is not None else None
        except CameraError as exc:
            raise RenderError(str(exc)) from exc
        attr = f' transform="{transform}"' if transform is not None else ""
        chunks.append(f'<g opacity="{_fmt(opacity)}"{attr}>')
        for obj in layer.get("objects", []):
            if obj.get("type") == "instance":
                for child in _resolve_instance(scene, obj, t):
                    chunks.append(_render_object(child, t, profile))
            else:
                chunks.append(_render_cached_static_object(obj, profile, t) if use_cache else _render_object(obj, t, profile))
        chunks.append("</g>")
    transition = scene.get("transition")
    if scene.get("version") == 2 and isinstance(transition, Mapping) and transition.get("type") == "fade":
        duration = _num(transition.get("duration", 0), "transition duration")
        if duration > 0:
            mode = transition.get("mode", "in")
            if mode == "in":
                amount = max(0.0, min(1.0, 1.0 - t / duration))
            elif mode == "out":
                amount = max(0.0, min(1.0, 1.0 - (float(canvas.get("duration", 0)) - t) / duration))
            else:
                raise RenderError("fade transition mode must be 'in' or 'out'")
            if amount > 0:
                chunks.append(f'<rect width="100%" height="100%" fill="#000000" opacity="{_fmt(amount)}" pointer-events="none"/>')
    if profile is not None:
        chunks.append(svg_style_overlay(width, height, profile))
    chunks.append("</svg>")
    return "\n".join(chunks)


class Renderer:
    """Convenience object for rendering scenes and writing SVG frames."""
    def render(self, scene: Mapping[str, Any], time: float = 0, background: str | None = None,
               style: str | Mapping[str, Any] | None = None) -> str:
        return render_frame(scene, time, background, style)

    def write_frame(self, scene: Mapping[str, Any], path: str | Path, time: float = 0,
                    background: str | None = None, style: str | Mapping[str, Any] | None = None) -> Path:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(self.render(scene, time, background, style), encoding="utf-8")
        return target


def render_sequence(scene: Mapping[str, Any], output_dir: str | Path, fps: float | None = None,
                    background: str | None = None, style: str | Mapping[str, Any] | None = None) -> list[Path]:
    """Write one SVG per frame for the scene duration; frame times are n/fps."""
    canvas = scene["canvas"]
    rate = _num(fps if fps is not None else canvas["fps"], "fps")
    duration = _num(canvas["duration"], "duration")
    if rate <= 0 or duration <= 0: raise RenderError("fps and duration must be positive")
    count = math.ceil(duration * rate)
    renderer, folder = Renderer(), Path(output_dir)
    folder.mkdir(parents=True, exist_ok=True)
    return [renderer.write_frame(scene, folder / f"frame-{i:06d}.svg", i / rate, background, style) for i in range(count)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render Vektale Scene IR JSON to SVG frames")
    parser.add_argument("scene", type=Path)
    parser.add_argument("output", type=Path, help="SVG file for one frame, or directory for --sequence")
    parser.add_argument("--time", type=float, default=0)
    parser.add_argument("--sequence", action="store_true")
    parser.add_argument("--fps", type=float)
    parser.add_argument("--background")
    parser.add_argument("--style", choices=tuple(PROFILES), help="apply a named VEKTALE visual style profile")
    args = parser.parse_args(argv)
    try:
        scene = json.loads(args.scene.read_text(encoding="utf-8"))
        if args.sequence: render_sequence(scene, args.output, args.fps, args.background, args.style)
        else: Renderer().write_frame(scene, args.output, args.time, args.background, args.style)
    except (OSError, json.JSONDecodeError, RenderError, KeyError, TypeError) as exc:
        print(f"render error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
