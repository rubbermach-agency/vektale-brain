"""Runtime loader and semantic retrieval for the licensed SVG asset library.

The library lives in ``assets/svg_library`` (100 Tabler Icons, MIT, see its
``manifest.json`` and ``tabler/LICENSE``). Assets are verified against their
recorded SHA-256, parsed with the standard library only, and can be embedded
into generated SVG scenes as recolored, scaled ``<g>`` groups.
"""
from __future__ import annotations

import hashlib
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "assets" / "svg_library" / "manifest.json"
SVG_NS = "http://www.w3.org/2000/svg"
_ALLOWED = {"path", "circle", "ellipse", "rect", "line", "polyline", "polygon"}
_SYNONYMS = {
    "photosynthesis": "leaf sun", "plants": "plant", "forest": "trees", "lake": "ripple fish",
    "ocean": "ship fish", "sea": "ship fish", "rain": "cloud-rain", "storm": "cloud-storm",
    "electricity": "bolt bulb plug", "energy": "bolt sun battery", "space": "planet rocket",
    "earth": "globe world", "money": "coin cash", "student": "school book", "teacher": "school",
    "doctor": "heart", "body": "heart brain lungs bone", "cell": "microscope dna", "gene": "dna",
    "chemistry": "flask atom", "physics": "atom magnet", "weather": "cloud sun wind",
    "time": "clock hourglass", "city": "building", "factory": "building-factory",
}
_STOP = {"a", "an", "the", "of", "and", "or", "in", "on", "to", "with", "how", "why", "what", "is", "are", "for", "about"}


@dataclass(frozen=True)
class SvgAsset:
    id: str
    path: str
    category: str
    tags: tuple[str, ...]
    sha256: str

    @property
    def name(self) -> str:
        return self.id.split(":", 1)[1]


@lru_cache(maxsize=1)
def manifest() -> dict:
    return json.loads(MANIFEST.read_text(encoding="utf8"))


def assets() -> list[SvgAsset]:
    return [SvgAsset(a["id"], a["path"], a["category"], tuple(a["tags"]), a["sha256"]) for a in manifest()["assets"]]


def get(asset_id: str) -> SvgAsset:
    if ":" not in asset_id:
        asset_id = f"tabler:{asset_id}"
    for a in assets():
        if a.id == asset_id:
            return a
    raise KeyError(asset_id)


@lru_cache(maxsize=256)
def load_elements(asset_id: str) -> tuple[ET.Element, ...]:
    """Return verified drawable child elements, dropping Tabler's invisible bounding path."""
    asset = get(asset_id)
    data = (ROOT / asset.path).read_bytes()
    if hashlib.sha256(data).hexdigest() != asset.sha256:
        raise ValueError(f"checksum mismatch for {asset.id}")
    root = ET.fromstring(data)
    out = []
    for el in root:
        tag = el.tag.split("}")[-1]
        if tag not in _ALLOWED or el.get("stroke") == "none":
            continue
        clean = ET.Element(tag, {k: v for k, v in el.attrib.items() if not k.startswith("on")})
        out.append(clean)
    return tuple(out)


def _tokens(text: str) -> list[str]:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in _STOP]
    expanded = []
    for w in words:
        expanded.append(w)
        if w in _SYNONYMS:
            expanded.extend(_SYNONYMS[w].split())
        elif w.endswith("s") and len(w) > 3:
            expanded.append(w[:-1])
    return expanded


def search(query: str, limit: int = 5) -> list[tuple[SvgAsset, float]]:
    """Rank assets by lexical/semantic overlap with ``query`` (deterministic, offline)."""
    toks = _tokens(query)
    if not toks:
        return []
    scored = []
    for a in assets():
        name_parts = set(a.name.split("-"))
        tags = set(a.tags)
        s = 0.0
        for t in toks:
            if t == a.name:
                s += 4
            elif t in name_parts:
                s += 2.5
            elif t in tags:
                s += 1
            elif len(t) > 4 and any(tag.startswith(t) or t.startswith(tag) for tag in tags if len(tag) > 3):
                s += 0.4
        if s:
            scored.append((a, s / (1 + 0.05 * len(tags))))
    scored.sort(key=lambda p: (-p[1], p[0].id))
    return scored[:limit]


def best(query: str) -> SvgAsset | None:
    hits = search(query, 1)
    return hits[0][0] if hits else None


def render_group(asset_id: str, x: float, y: float, size: float = 96, color: str = "#1f2937",
                 stroke_width: float = 2.0) -> str:
    """Serialize an asset as an SVG ``<g>`` placed at (x, y) with the given pixel size."""
    if not re.fullmatch(r"#[0-9a-fA-F]{3,8}|[a-zA-Z]+", color):
        raise ValueError("unsafe color")
    s = size / 24.0
    g = ET.Element("g", {
        "data-asset": get(asset_id).id, "transform": f"translate({x:g} {y:g}) scale({s:g})",
        "fill": "none", "stroke": color, "stroke-width": f"{stroke_width:g}",
        "stroke-linecap": "round", "stroke-linejoin": "round",
    })
    for el in load_elements(get(asset_id).id):
        child = ET.SubElement(g, el.tag, dict(el.attrib))
        if child.get("fill") == "currentColor":
            child.set("fill", color)
    return ET.tostring(g, encoding="unicode")


def attribution() -> str:
    m = manifest()
    return f"{m['source']} {m['version']} ({m['license']}), {m['upstream']}. {m['attribution']}"
