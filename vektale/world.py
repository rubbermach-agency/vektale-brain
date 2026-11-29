"""Deterministic procedural environment templates and safe local asset access.

Generated environments contain editable Scene IR v1 primitive layers. They do
not fetch network assets.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import re
from typing import Any, Mapping


@dataclass(frozen=True)
class Asset:
    id: str
    path: str
    media_type: str
    license: str
    attribution: str = ""


class AssetRegistry:
    """Allowlisted local asset registry. Paths may not escape the configured root."""
    def __init__(self, root: str | Path, entries: Mapping[str, Mapping[str, str]] | None = None,
                 *, max_bytes: int = 20_000_000):
        self.root = Path(root).resolve()
        self.max_bytes = max_bytes
        if max_bytes < 1:
            raise ValueError("max_bytes must be positive")
        self._assets: dict[str, Asset] = {}
        for asset_id, row in (entries or {}).items():
            self.register(asset_id, row.get("path", ""), row.get("media_type", ""),
                          row.get("license", ""), row.get("attribution", ""))

    def register(self, asset_id: str, path: str, media_type: str, license: str,
                 attribution: str = "") -> Asset:
        if not asset_id or not all(c.isalnum() or c in "-_" for c in asset_id):
            raise ValueError("asset id must contain only letters, digits, '-' or '_'")
        if not path or not media_type or not license:
            raise ValueError("path, media_type and license are required")
        candidate = (self.root / path).resolve()
        try:
            candidate.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("asset path escapes registry root") from exc
        if candidate.is_symlink():
            raise ValueError("symbolic-link assets are not allowed")
        asset = Asset(asset_id, path, media_type, license, attribution)
        self._assets[asset_id] = asset
        return asset

    def get(self, asset_id: str) -> Asset:
        try:
            return self._assets[asset_id]
        except KeyError as exc:
            raise KeyError(f"asset is not registered: {asset_id}") from exc

    def load_bytes(self, asset_id: str) -> bytes:
        asset = self.get(asset_id)
        path = (self.root / asset.path).resolve()
        try:
            path.relative_to(self.root)
        except ValueError as exc:
            raise ValueError("asset path escapes registry root") from exc
        if path.is_symlink() or not path.is_file():
            raise ValueError("asset must be a regular local file")
        if path.stat().st_size > self.max_bytes:
            raise ValueError("asset exceeds configured size limit")
        return path.read_bytes()

    def manifest(self) -> list[dict[str, str]]:
        return [asset.__dict__.copy() for asset in sorted(self._assets.values(), key=lambda x: x.id)]


# All scene families are editable plain data. Parallax factors are relative to camera motion.
FAMILIES: dict[str, dict[str, Any]] = {
    "temperate": {"palette": ["#87B9D8", "#5E8C52", "#263D35"], "layers": [
        {"id":"sky", "depth":0, "parallax":0.05, "elements":["clouds"]},
        {"id":"hills", "depth":1, "parallax":0.25, "elements":["ridge"]},
        {"id":"ground", "depth":2, "parallax":1.0, "elements":["grass", "trees"]}]},
    "desert": {"palette": ["#F2C879", "#D88B4A", "#75452F"], "layers": [
        {"id":"sky", "depth":0, "parallax":0.04, "elements":["sun"]},
        {"id":"dunes", "depth":1, "parallax":0.2, "elements":["dune"]},
        {"id":"ground", "depth":2, "parallax":1.0, "elements":["rocks", "cacti"]}]},
    "tundra": {"palette": ["#B8D8E8", "#7898A8", "#344956"], "layers": [
        {"id":"sky", "depth":0, "parallax":0.03, "elements":["aurora"]},
        {"id":"mountains", "depth":1, "parallax":0.18, "elements":["peaks"]},
        {"id":"snowfield", "depth":2, "parallax":1.0, "elements":["snow", "pines"]}]},
    "urban": {"palette": ["#18243B", "#455B75", "#F5C96A"], "layers": [
        {"id":"sky", "depth":0, "parallax":0.04, "elements":["moon", "stars"]},
        {"id":"skyline", "depth":1, "parallax":0.25, "elements":["buildings"]},
        {"id":"street", "depth":2, "parallax":1.0, "elements":["road", "lights"]}]},
    "interior": {"palette": ["#D8C5A2", "#A16F50", "#3E3940"], "layers": [
        {"id":"wall", "depth":0, "parallax":0.0, "elements":["wall", "window"]},
        {"id":"furnishings", "depth":1, "parallax":0.2, "elements":["shelves", "lamp"]},
        {"id":"foreground", "depth":2, "parallax":1.0, "elements":["table", "plant"]}]},
    "nature": {"palette": ["#9BCBE0", "#4E9866", "#244C3B"], "layers": [
        {"id":"canopy", "depth":0, "parallax":0.05, "elements":["sun", "canopy"]},
        {"id":"woodland", "depth":1, "parallax":0.28, "elements":["trees", "birds"]},
        {"id":"forest-floor", "depth":2, "parallax":1.0, "elements":["ground", "flowers"]}]},
    "science_tech": {"palette": ["#10243B", "#167C80", "#53E0CF"], "layers": [
        {"id":"deep-space", "depth":0, "parallax":0.03, "elements":["stars", "planet"]},
        {"id":"interface", "depth":1, "parallax":0.2, "elements":["grid", "panels"]},
        {"id":"instruments", "depth":2, "parallax":1.0, "elements":["console", "readouts"]}]},
    "abstract_cosmic": {"palette": ["#17132F", "#6C3F91", "#F28FB8"], "layers": [
        {"id":"nebula", "depth":0, "parallax":0.02, "elements":["nebula", "stars"]},
        {"id":"orbitals", "depth":1, "parallax":0.18, "elements":["orbits", "planets"]},
        {"id":"foreground-shapes", "depth":2, "parallax":0.8, "elements":["shapes", "glow"]}]},
}


def _geometry(family: str, palette: list[str], rng: random.Random,
              density: float, scale: float, limit: int = 96) -> list[list[dict[str, Any]]]:
    """Build renderer-supported primitive objects, grouped by the three layers."""
    w, h = 1280, 720
    palette = palette + [palette[-1]] * (3 - len(palette))
    layers: list[list[dict[str, Any]]] = [[], [], []]
    serial = 0

    def add(layer: int, kind: str, x: float, y: float, color: str,
            width: float = 1, height: float = 1, points: list[list[float]] | None = None) -> None:
        nonlocal serial
        if sum(map(len, layers)) >= limit:
            return
        serial += 1
        obj: dict[str, Any] = {"id": f"{family}-{serial:03d}", "type": kind,
                               "transform": {"x": round(x, 2), "y": round(y, 2), "scaleX": 1, "scaleY": 1},
                               "fill": color}
        if kind in {"rect", "ellipse"}:
            obj.update(width=round(max(1, width), 2), height=round(max(1, height), 2))
        else:
            obj.update(points=points or [], closed=True)
        layers[layer].append(obj)

    count = max(2, min(24, round(5 + density * 12)))
    if family in {"temperate", "desert", "tundra", "nature"}:
        add(0, "rect", w/2, h*.24, palette[0], w, h*.48)
        for i in range(count):
            x = i * w / max(1, count-1)
            top = h * (.42 + rng.random()*.16)
            add(1, "path", 0, 0, palette[1], points=[[x-w/count, h], [x, top], [x+w/count, h]])
            add(2, "rect", w/2, h*.86, palette[2], w, h*.28)
            if i % 2 == 0:
                add(2, "ellipse", x, top-22, palette[1], 48*scale, 58*scale)
    elif family == "urban":
        add(0, "rect", w/2, h/2, palette[0], w, h)
        for i in range(count):
            bw = w/count*.72; bh = 100 + rng.random()*250
            x = (i+.5)*w/count
            add(1, "rect", x, h-bh/2-100, palette[1], bw, bh)
            for yy in range(int(h-bh-80), int(h-110), 52):
                add(1, "rect", x, yy, palette[2], max(3,bw*.12), 8)
        add(2, "rect", w/2, h-45, palette[0], w, 90)
    elif family == "interior":
        add(0, "rect", w/2, h/2, palette[0], w, h)
        add(0, "rect", w*.72, h*.34, palette[2], 220, 200)
        for i in range(min(count, 12)):
            add(1, "rect", 100+i*95, h*.55, palette[1], 72, 150+rng.random()*80)
        add(2, "rect", w/2, h*.82, palette[2], w*.9, 45)
    elif family == "science_tech":
        add(0, "rect", w/2, h/2, palette[0], w, h)
        for i in range(count):
            x=(i+.5)*w/count
            add(1, "path", 0, 0, palette[2], points=[[x,0],[x,h]])
            add(1, "path", 0, 0, palette[2], points=[[0,(i+1)*h/(count+1)],[w,(i+1)*h/(count+1)]])
        add(2, "rect", w/2, h*.82, palette[1], w*.86, 110)
    else:
        add(0, "rect", w/2, h/2, palette[0], w, h)
        for i in range(count):
            x,y=rng.random()*w,rng.random()*h
            add(i%3, "ellipse", x,y,palette[(i+1)%len(palette)], 20+rng.random()*100, 20+rng.random()*100)
        # A thin open ribbon. It used to be a closed filled zigzag that drew huge
        # translucent triangles across the frame.
        ribbon = [[x, h*.62 + math.sin(x/170)*h*.06] for x in range(0, w+1, 40)]
        add(2, "path", 0, 0, palette[2], points=ribbon)
        layers[2][-1].update(closed=False, fill=None, stroke={"color": palette[2], "width": 2.5}, opacity=0.55)
    return layers


def generate_environment(family: str, *, seed: int = 0, parameters: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Return stable environment metadata plus editable renderer-ready geometry."""
    if family not in FAMILIES:
        raise ValueError(f"unknown environment family: {family}")
    data = deepcopy(FAMILIES[family])
    overrides = dict(parameters or {})
    allowed = {"palette", "density", "scale", "wind"}
    unknown = set(overrides) - allowed
    if unknown:
        raise ValueError(f"unsupported parameters: {', '.join(sorted(unknown))}")
    for key, value in overrides.items():
        if key == "palette":
            if not isinstance(value, list) or not value or any(not isinstance(c, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", c) for c in value):
                raise ValueError("palette must be a non-empty list of hex color strings")
        elif not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value) or value < 0:
            raise ValueError(f"{key} must be a finite non-negative number")
        data[key] = deepcopy(value)
    rng = random.Random(int.from_bytes(hashlib.sha256(str(seed).encode()).digest()[:8], "big"))
    data["family"] = family
    data["seed"] = seed
    density = data.get("density", 0.5)
    scale = data.get("scale", 1.0)
    if density > 1 or scale > 10:
        raise ValueError("density must be at most 1 and scale at most 10")
    geometry = _geometry(family, data["palette"], rng, density, scale)
    data["scene"] = {"format":"vektale-scene", "version":1, "id":f"world-{family}-{seed}",
        "name":f"{family.replace('_', ' ').title()} Environment",
        "canvas":{"width":1280,"height":720,"fps":24,"duration":1},
        "layers":[{"id":layer["id"],"name":layer["id"].replace("-", " ").title(),"visible":True,"locked":False,
                    "depth":layer["depth"],"parallax":layer["parallax"],"objects":geometry[i]}
                   for i,layer in enumerate(data["layers"])]}
    data["placements"] = [{"element": element, "x": round(rng.random(), 6), "scale": round(0.75 + rng.random() * 0.5, 6)}
                          for layer in data["layers"] for element in layer["elements"]]
    return data


def canonical_json(environment: Mapping[str, Any]) -> str:
    return json.dumps(environment, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
