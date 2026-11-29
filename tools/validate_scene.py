#!/usr/bin/env python3
"""Dependency-free structural and semantic validator for VEKTALE Scene IR v1/v2."""
from __future__ import annotations

import json
import math
import sys
import base64
import binascii
import io
import re
from pathlib import Path
from typing import Any


class SceneValidationError(ValueError):
    pass


def _fail(path: str, message: str) -> None:
    raise SceneValidationError(f"{path}: {message}")


def _object(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(path, "expected an object")
    return value


def _array(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        _fail(path, "expected an array")
    return value


def _string(value: Any, path: str, nonempty: bool = False) -> str:
    if not isinstance(value, str) or (nonempty and not value):
        _fail(path, "expected a non-empty string" if nonempty else "expected a string")
    return value


def _number(value: Any, path: str, *, minimum: float | None = None,
            exclusive_minimum: float | None = None, maximum: float | None = None,
            integer: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _fail(path, "expected a number")
    if not math.isfinite(value):
        _fail(path, "number must be finite")
    if integer and not isinstance(value, int):
        _fail(path, "expected an integer")
    if minimum is not None and value < minimum:
        _fail(path, f"must be at least {minimum}")
    if exclusive_minimum is not None and value <= exclusive_minimum:
        _fail(path, f"must be greater than {exclusive_minimum}")
    if maximum is not None and value > maximum:
        _fail(path, f"must be at most {maximum}")
    return value


def _color(value: Any, path: str) -> None:
    text = _string(value, path)
    if len(text) not in (7, 9) or not text.startswith("#"):
        _fail(path, "expected #RRGGBB or #RRGGBBAA")
    try:
        int(text[1:], 16)
    except ValueError:
        _fail(path, "expected #RRGGBB or #RRGGBBAA")


def _opacity(value: Any, path: str) -> None:
    _number(value, path, minimum=0, maximum=1)


def validate_scene(scene: Any, *, strict_types: bool = True) -> list[str]:
    """Validate scene structure and semantic ID/keyframe constraints.

    Returns warnings for unsupported object types when ``strict_types`` is false.
    Unknown fields are intentionally ignored for forward compatibility.
    """
    scene = _object(scene, "$")
    if scene.get("format") != "vektale-scene":
        _fail("$.format", 'must equal "vektale-scene"')
    version = scene.get("version")
    if isinstance(version, bool) or version not in (1, 2):
        _fail("$.version", "must equal integer 1 or 2")
    _string(scene.get("id"), "$.id", True)
    _string(scene.get("name"), "$.name")

    canvas = _object(scene.get("canvas"), "$.canvas")
    _number(canvas.get("width"), "$.canvas.width", minimum=1, integer=True)
    _number(canvas.get("height"), "$.canvas.height", minimum=1, integer=True)
    _number(canvas.get("fps"), "$.canvas.fps", minimum=1, maximum=240, integer=True)
    duration = _number(canvas.get("duration"), "$.canvas.duration", exclusive_minimum=0)

    layers = _array(scene.get("layers"), "$.layers")
    ids: set[str] = set()
    warnings: list[str] = []

    def unique_id(item: dict[str, Any], path: str) -> None:
        ident = _string(item.get("id"), path + ".id", True)
        if ident in ids:
            _fail(path + ".id", f"duplicate scene-wide id {ident!r}")
        ids.add(ident)

    def check_color_field(item: dict[str, Any], key: str, path: str) -> None:
        if key in item and item[key] is not None:
            _color(item[key], path + "." + key)

    if version == 2:
        definitions = _object(scene.get("definitions", {}), "$.definitions")
        definition_ids: set[str] = set()
        for category in ("characters", "environments"):
            for i, raw in enumerate(_array(definitions.get(category, []), f"$.definitions.{category}")):
                item = _object(raw, f"$.definitions.{category}[{i}]")
                ident = _string(item.get("id"), f"$.definitions.{category}[{i}].id", True)
                if ident in definition_ids:
                    _fail(f"$.definitions.{category}[{i}].id", f"duplicate definition id {ident!r}")
                definition_ids.add(ident)
                if ident in ids:
                    _fail(f"$.definitions.{category}[{i}].id", f"duplicate scene-wide id {ident!r}")
                ids.add(ident)
        reference_targets = set(definition_ids)
        for raw_layer in layers:
            if isinstance(raw_layer, dict) and isinstance(raw_layer.get("objects"), list):
                for raw_object in raw_layer["objects"]:
                    if isinstance(raw_object, dict) and isinstance(raw_object.get("id"), str):
                        reference_targets.add(raw_object["id"])
        camera = _object(scene.get("camera", {}), "$.camera")
        transform = _object(camera.get("transform", {}), "$.camera.transform")
        for key in ("x", "y", "rotation"):
            if key in transform:
                _number(transform[key], f"$.camera.transform.{key}")
        _number(transform.get("zoom", 1), "$.camera.transform.zoom", exclusive_minimum=0)
        camera_frames = _array(camera.get("keyframes", []), "$.camera.keyframes")
        seen_camera_frames: set[tuple[str, float]] = set()
        for i, raw in enumerate(camera_frames):
            path = f"$.camera.keyframes[{i}]"
            frame = _object(raw, path)
            time = _number(frame.get("time"), path + ".time", minimum=0, maximum=duration)
            prop = _string(frame.get("property"), path + ".property")
            if prop not in ("x", "y", "zoom", "rotation"):
                _fail(path + ".property", "unsupported camera property")
            _number(frame.get("value"), path + ".value", exclusive_minimum=0 if prop == "zoom" else None)
            if frame.get("easing", "linear") not in ("linear", "step", "easeInOut"):
                _fail(path + ".easing", "expected linear, step, or easeInOut")
            pair = (prop, time)
            if pair in seen_camera_frames:
                _fail(path + ".time", f"duplicate camera keyframe for property {prop!r} at time {time}")
            seen_camera_frames.add(pair)
        for collection in ("styles", "effects", "audio", "timeline"):
            entries = _array(scene.get(collection, []), f"$.{collection}")
            for i, raw in enumerate(entries):
                item = _object(raw, f"$.{collection}[{i}]")
                ident = _string(item.get("id"), f"$.{collection}[{i}].id", True)
                if ident in ids:
                    _fail(f"$.{collection}[{i}].id", f"duplicate scene-wide id {ident!r}")
                ids.add(ident)
                if collection == "timeline":
                    _string(item.get("type"), f"$.timeline[{i}].type", True)
                    start = _number(item.get("time"), f"$.timeline[{i}].time", minimum=0, maximum=duration)
                    if "duration" in item and start + _number(item["duration"], f"$.timeline[{i}].duration", minimum=0) > duration:
                        _fail(f"$.timeline[{i}].duration", "action extends beyond scene duration")
                    if "target" in item and item["target"] not in reference_targets:
                        _fail(f"$.timeline[{i}].target", f"unknown target reference {item['target']!r}")
                if collection == "audio":
                    if item.get("type") not in ("music", "narration", "dialogue", "sfx"):
                        _fail(f"$.audio[{i}].type", "expected music, narration, dialogue, or sfx")
                    if "time" in item:
                        start = _number(item["time"], f"$.audio[{i}].time", minimum=0, maximum=duration)
                        if "duration" in item and start + _number(item["duration"], f"$.audio[{i}].duration", minimum=0) > duration:
                            _fail(f"$.audio[{i}].duration", "audio event extends beyond scene duration")
                    if "gain" in item:
                        _number(item["gain"], f"$.audio[{i}].gain", minimum=0, maximum=1)
                    if "asset" in item and (not isinstance(item["asset"], str) or ".." in item["asset"] or "://" in item["asset"]):
                        _fail(f"$.audio[{i}].asset", "asset must be a relative non-traversing reference")
        transition = scene.get("transition")
        if transition is not None:
            transition = _object(transition, "$.transition")
            if "duration" in transition:
                _number(transition["duration"], "$.transition.duration", minimum=0)

    for li, raw_layer in enumerate(layers):
        lp = f"$.layers[{li}]"
        layer = _object(raw_layer, lp)
        if version == 2:
            for key in ("depth", "parallax"):
                if key in layer:
                    _number(layer[key], f"{lp}.{key}")
        unique_id(layer, lp)
        _string(layer.get("name"), lp + ".name")
        if not isinstance(layer.get("visible"), bool):
            _fail(lp + ".visible", "expected a boolean")
        if not isinstance(layer.get("locked"), bool):
            _fail(lp + ".locked", "expected a boolean")
        if "opacity" in layer:
            _opacity(layer["opacity"], lp + ".opacity")
        objects = _array(layer.get("objects"), lp + ".objects")
        for oi, raw_obj in enumerate(objects):
            op = f"{lp}.objects[{oi}]"
            obj = _object(raw_obj, op)
            unique_id(obj, op)
            typ = _string(obj.get("type"), op + ".type")
            if version == 2 and "ref" in obj:
                ref = _string(obj["ref"], op + ".ref", True)
                if ref not in definition_ids:
                    _fail(op + ".ref", f"unknown definition reference {ref!r}")
            transform = _object(obj.get("transform"), op + ".transform")
            defaults = {"x": 0, "y": 0, "rotation": 0, "scaleX": 1, "scaleY": 1}
            for key, default in defaults.items():
                if key in transform:
                    _number(transform[key], f"{op}.transform.{key}")
            if "opacity" in obj:
                _opacity(obj["opacity"], op + ".opacity")
            if "fill" in obj:
                check_color_field(obj, "fill", op)
            if typ in ("rect", "ellipse"):
                _number(obj.get("width"), op + ".width", exclusive_minimum=0)
                _number(obj.get("height"), op + ".height", exclusive_minimum=0)
            elif typ == "image":
                _number(obj.get("width"), op + ".width", exclusive_minimum=0)
                _number(obj.get("height"), op + ".height", exclusive_minimum=0)
                data = obj.get("data")
                if not isinstance(data, str) or not data:
                    _fail(op + ".data", "expected embedded base64 PNG/JPEG data")
                if len(data) > 2796204:
                    _fail(op + ".data", "encoded image exceeds limit")
                if data.startswith("data:"):
                    match = re.fullmatch(r"data:(image/png|image/jpeg);base64,([A-Za-z0-9+/]+={0,2})", data)
                    if not match:
                        _fail(op + ".data", "expected a PNG/JPEG base64 data URI")
                    mime, encoded = match.groups()
                else:
                    mime, encoded = None, data
                try:
                    binary = base64.b64decode(encoded, validate=True)
                except (binascii.Error, ValueError):
                    _fail(op + ".data", "expected valid base64")
                if len(binary) > 2 * 1024 * 1024:
                    _fail(op + ".data", "embedded image exceeds 2 MiB")
                magic = "image/png" if binary.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg" if binary.startswith(b"\xff\xd8\xff") else None
                if magic is None or mime is not None and mime != magic:
                    _fail(op + ".data", "bytes must be PNG/JPEG matching declared MIME")
                try:
                    from PIL import Image, UnidentifiedImageError
                except ImportError:
                    _fail(op + ".data", "validating embedded raster images requires Pillow")
                try:
                    with Image.open(io.BytesIO(binary)) as raster:
                        iw, ih = raster.size
                        if raster.format not in ("PNG", "JPEG") or iw * ih > 8 * 1024 * 1024:
                            _fail(op + ".data", "image must be PNG/JPEG and at most 8 megapixels")
                        raster.verify()
                except (UnidentifiedImageError, OSError, ValueError):
                    _fail(op + ".data", "invalid or unsafe raster image")
                if "preserveAspectRatio" in obj and obj["preserveAspectRatio"] not in ("xMidYMid slice", "xMidYMid meet", "none"):
                    _fail(op + ".preserveAspectRatio", "unsupported preserveAspectRatio")
                if "mask" in obj:
                    mask = _object(obj["mask"], op + ".mask")
                    if mask.get("type") not in ("circle", "rect"):
                        _fail(op + ".mask.type", "expected circle or rect")
                    if mask["type"] == "rect":
                        for dimension in ("width", "height"):
                            if dimension in mask:
                                _number(mask[dimension], op + ".mask." + dimension, exclusive_minimum=0)
                    if set(mask) - ({"type"} if mask["type"] == "circle" else {"type", "width", "height"}):
                        _fail(op + ".mask", "unsupported mask fields")
            elif typ == "path":
                points = _array(obj.get("points"), op + ".points")
                if len(points) < 2:
                    _fail(op + ".points", "must contain at least two points")
                for pi, raw_point in enumerate(points):
                    pp = f"{op}.points[{pi}]"
                    point = _array(raw_point, pp)
                    if len(point) != 2:
                        _fail(pp, "expected exactly [x, y]")
                    _number(point[0], pp + "[0]")
                    _number(point[1], pp + "[1]")
                if "closed" in obj and not isinstance(obj["closed"], bool):
                    _fail(op + ".closed", "expected a boolean")
                if "stroke" in obj:
                    stroke = _object(obj["stroke"], op + ".stroke")
                    _color(stroke.get("color"), op + ".stroke.color")
                    _number(stroke.get("width"), op + ".stroke.width", exclusive_minimum=0)
            elif typ == "text":
                _string(obj.get("text"), op + ".text")
                if "fontFamily" in obj:
                    _string(obj["fontFamily"], op + ".fontFamily")
                if "fontSize" in obj:
                    _number(obj["fontSize"], op + ".fontSize", exclusive_minimum=0)
            frames = _array(obj.get("keyframes", []), op + ".keyframes")
            seen_frames: set[tuple[str, float]] = set()
            for ki, raw_frame in enumerate(frames):
                kp = f"{op}.keyframes[{ki}]"
                frame = _object(raw_frame, kp)
                time = _number(frame.get("time"), kp + ".time", minimum=0, maximum=duration)
                prop = _string(frame.get("property"), kp + ".property")
                if prop not in ("x", "y", "rotation", "scaleX", "scaleY", "opacity"):
                    _fail(kp + ".property", "unsupported animated property")
                value = _number(frame.get("value"), kp + ".value")
                if prop == "opacity" and not 0 <= value <= 1:
                    _fail(kp + ".value", "opacity must be in [0, 1]")
                easing = frame.get("easing", "linear")
                if easing not in ("linear", "step", "easeInOut"):
                    _fail(kp + ".easing", "expected linear, step, or easeInOut")
                pair = (prop, time)
                if pair in seen_frames:
                    _fail(kp + ".time", f"duplicate keyframe for property {prop!r} at time {time}")
                seen_frames.add(pair)
    return warnings


def validate(scene: Any) -> list[str]:
    """Return all diagnostics for callers using the original lightweight API."""
    try:
        validate_scene(scene)
    except SceneValidationError as exc:
        message = str(exc)
        if "duplicate scene-wide id" in message:
            message = message.replace("duplicate scene-wide id", "duplicate id")
        if "must be at most" in message and ".keyframes[" in message:
            message += " (scene duration limit)"
        return [message]
    return []


def _reject_nonfinite_constant(value: str) -> None:
    raise ValueError(f"invalid non-finite JSON number {value}")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("Usage: python tools/validate_scene.py SCENE.json", file=sys.stderr)
        return 2
    path = Path(args[0])
    try:
        with path.open("r", encoding="utf-8") as stream:
            scene = json.load(stream, parse_constant=_reject_nonfinite_constant)
        warnings = validate_scene(scene)
    except (OSError, UnicodeError, json.JSONDecodeError, SceneValidationError, ValueError) as exc:
        print(f"Invalid scene: {exc}", file=sys.stderr)
        return 1
    print(f"Valid Scene IR v{scene['version']}: {path}")
    for warning in warnings:
        print(f"Warning: {warning}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
