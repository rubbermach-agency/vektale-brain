"""Filled illustration asset library (assets/library, Fluent Emoji flat, MIT).

Loads catalog.json, parses each SVG safely (no entities, no external refs,
byte cap), flattens path data (M L H V C S Q T A Z, abs/rel) into bounded
polylines, and expands assets into renderer-ready Scene IR ``path`` objects.
Multi-subpath shapes keep holes via ``subpaths`` + ``fillRule``.

Semantic retrieval maps prompt nouns to assets through ids, names and
synonyms, honours simple negation ("no trees", "without cars"), and reports
unmatched nouns instead of substituting unrelated art.
"""
from __future__ import annotations

import json
import math
import re
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1] / "assets" / "library"
MAX_SVG_BYTES = 200_000
MAX_POINTS_PER_ASSET = 6000
CURVE_STEPS = 8
_SVG_NS = "{http://www.w3.org/2000/svg}"


@lru_cache(maxsize=1)
def catalog() -> dict[str, Any]:
    return json.loads((ROOT / "catalog.json").read_text(encoding="utf-8"))


def assets() -> list[dict[str, Any]]:
    return list(catalog()["assets"])


def get(asset_id: str) -> dict[str, Any]:
    for entry in catalog()["assets"]:
        if entry["id"] == asset_id:
            return entry
    raise KeyError(f"unknown library asset: {asset_id!r}")


# ---------------------------------------------------------------- path parsing
_TOKEN = re.compile(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")
_ARGS = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}


def _arc(x0, y0, rx, ry, phi, large, sweep, x, y) -> list[tuple[float, float]]:
    if rx == 0 or ry == 0:
        return [(x, y)]
    rx, ry = abs(rx), abs(ry)
    c, s = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (x0 - x) / 2, (y0 - y) / 2
    x1, y1 = c * dx + s * dy, -s * dx + c * dy
    lam = x1 * x1 / (rx * rx) + y1 * y1 / (ry * ry)
    if lam > 1:
        rx, ry = rx * math.sqrt(lam), ry * math.sqrt(lam)
    num = rx * rx * ry * ry - rx * rx * y1 * y1 - ry * ry * x1 * x1
    den = rx * rx * y1 * y1 + ry * ry * x1 * x1
    k = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        k = -k
    cx1, cy1 = k * rx * y1 / ry, -k * ry * x1 / rx
    cx, cy = c * cx1 - s * cy1 + (x0 + x) / 2, s * cx1 + c * cy1 + (y0 + y) / 2
    a1 = math.atan2((y1 - cy1) / ry, (x1 - cx1) / rx)
    a2 = math.atan2((-y1 - cy1) / ry, (-x1 - cx1) / rx)
    da = a2 - a1
    if sweep and da < 0:
        da += math.tau
    elif not sweep and da > 0:
        da -= math.tau
    n = max(2, int(abs(da) / (math.pi / 8)) + 1)
    out = []
    for i in range(1, n + 1):
        a = a1 + da * i / n
        px, py = rx * math.cos(a), ry * math.sin(a)
        out.append((c * px - s * py + cx, s * px + c * py + cy))
    return out


def flatten_path(d: str) -> list[list[tuple[float, float]]]:
    """Flatten SVG path data into closed-or-open polylines (list of subpaths)."""
    tokens = _TOKEN.findall(d)
    subpaths: list[list[tuple[float, float]]] = []
    cur: list[tuple[float, float]] = []
    x = y = sx = sy = 0.0
    last_ctrl: tuple[float, float] | None = None
    last_cmd = ""
    i = 0
    cmd = ""
    while i < len(tokens):
        if tokens[i].isalpha():
            cmd = tokens[i]
            i += 1
            if cmd in "Zz":
                if cur:
                    subpaths.append(cur)
                cur, x, y, last_ctrl, last_cmd = [], sx, sy, None, "Z"
                continue
        elif not cmd:
            raise ValueError("path data must start with a command")
        n = _ARGS[cmd.upper()]
        args = [float(t) for t in tokens[i:i + n]]
        if len(args) < n:
            break
        i += n
        rel = cmd.islower()
        up = cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        if up == "M":
            if cur:
                subpaths.append(cur)
            x, y = ox + args[0], oy + args[1]
            sx, sy = x, y
            cur = [(x, y)]
            cmd = "l" if rel else "L"
            last_ctrl = None
        elif up == "L":
            x, y = ox + args[0], oy + args[1]
            cur.append((x, y)); last_ctrl = None
        elif up == "H":
            x = (x if rel else 0.0) + args[0]
            cur.append((x, y)); last_ctrl = None
        elif up == "V":
            y = (y if rel else 0.0) + args[0]
            cur.append((x, y)); last_ctrl = None
        elif up in "CS":
            if up == "C":
                c1 = (ox + args[0], oy + args[1]); c2 = (ox + args[2], oy + args[3]); e = (ox + args[4], oy + args[5])
            else:
                c1 = (2 * x - last_ctrl[0], 2 * y - last_ctrl[1]) if last_ctrl and last_cmd in "CS" else (x, y)
                c2 = (ox + args[0], oy + args[1]); e = (ox + args[2], oy + args[3])
            for k in range(1, CURVE_STEPS + 1):
                t = k / CURVE_STEPS; u = 1 - t
                cur.append((u**3 * x + 3 * u * u * t * c1[0] + 3 * u * t * t * c2[0] + t**3 * e[0],
                            u**3 * y + 3 * u * u * t * c1[1] + 3 * u * t * t * c2[1] + t**3 * e[1]))
            x, y = e; last_ctrl = c2
        elif up in "QT":
            if up == "Q":
                q = (ox + args[0], oy + args[1]); e = (ox + args[2], oy + args[3])
            else:
                q = (2 * x - last_ctrl[0], 2 * y - last_ctrl[1]) if last_ctrl and last_cmd in "QT" else (x, y)
                e = (ox + args[0], oy + args[1])
            for k in range(1, CURVE_STEPS + 1):
                t = k / CURVE_STEPS; u = 1 - t
                cur.append((u * u * x + 2 * u * t * q[0] + t * t * e[0], u * u * y + 2 * u * t * q[1] + t * t * e[1]))
            x, y = e; last_ctrl = q
        elif up == "A":
            e = (ox + args[5], oy + args[6])
            cur.extend(_arc(x, y, args[0], args[1], args[2], bool(args[3]), bool(args[4]), *e))
            x, y = e; last_ctrl = None
        last_cmd = up
    if cur:
        subpaths.append(cur)
    return [p for p in subpaths if len(p) >= 2]


# ---------------------------------------------------------------- svg loading
def _safe_parse(path: Path) -> ET.Element:
    data = path.read_bytes()
    if len(data) > MAX_SVG_BYTES:
        raise ValueError(f"svg exceeds byte cap: {path.name}")
    text = data.decode("utf-8")
    if "<!DOCTYPE" in text or "<!ENTITY" in text or "xlink:href" in text or "href=\"http" in text:
        raise ValueError(f"svg contains disallowed constructs: {path.name}")
    return ET.fromstring(text)


def _shape_to_d(el: ET.Element) -> str | None:
    tag = el.tag.replace(_SVG_NS, "")
    g = lambda k, dflt=0.0: float(el.get(k, dflt))  # noqa: E731
    if tag == "path":
        return el.get("d")
    if tag == "rect":
        x, y, w, h = g("x"), g("y"), g("width"), g("height")
        return f"M{x} {y}H{x + w}V{y + h}H{x}Z"
    if tag in ("circle", "ellipse"):
        cx, cy = g("cx"), g("cy")
        rx = g("r") if tag == "circle" else g("rx")
        ry = g("r") if tag == "circle" else g("ry")
        return f"M{cx - rx} {cy}A{rx} {ry} 0 1 0 {cx + rx} {cy}A{rx} {ry} 0 1 0 {cx - rx} {cy}Z"
    return None


@lru_cache(maxsize=256)
def _shapes(asset_id: str) -> tuple[tuple[str, str, float, tuple[tuple[tuple[float, float], ...], ...]], ...]:
    entry = get(asset_id)
    root = _safe_parse(ROOT / entry["path"])
    vb = [float(v) for v in re.split(r"[ ,]+", root.get("viewBox", "0 0 32 32").strip())]
    cx, cy = vb[0] + vb[2] / 2, vb[1] + vb[3] / 2
    norm = max(vb[2], vb[3])
    out = []
    total = 0
    skip = {"defs", "clipPath", "filter", "mask", "linearGradient", "radialGradient"}

    def walk(el: ET.Element, inherited_opacity: float) -> None:
        nonlocal total
        tag = el.tag.replace(_SVG_NS, "")
        if tag in skip:
            return
        op = inherited_opacity * float(el.get("opacity", 1))
        d = _shape_to_d(el)
        fill = el.get("fill", "#000000")
        if d and fill and fill != "none" and fill.startswith("#"):
            polys = flatten_path(d)
            total += sum(len(p) for p in polys)
            if total > MAX_POINTS_PER_ASSET:
                raise ValueError(f"asset exceeds point budget: {asset_id}")
            out.append((fill, el.get("fill-rule", "nonzero"), op,
                        tuple(tuple(((px - cx) / norm, (py - cy) / norm) for px, py in p) for p in polys)))
        for child in el:
            walk(child, op)

    walk(root, 1.0)
    return tuple(out)


def expand(asset_id: str, x: float, y: float, size: float = 160.0, prefix: str | None = None) -> list[dict[str, Any]]:
    """Return Scene IR path objects drawing ``asset_id`` centered at (x, y), ``size`` px wide."""
    if not (isinstance(size, (int, float)) and math.isfinite(size) and 0 < size <= 2000):
        raise ValueError("size must be finite and in (0, 2000]")
    prefix = prefix or f"lib-{asset_id}"
    objs = []
    for index, (fill, rule, op, polys) in enumerate(_shapes(asset_id)):
        pts = [[[round(px * size, 2), round(py * size, 2)] for px, py in poly] for poly in polys]
        obj: dict[str, Any] = {"id": f"{prefix}-{index}", "type": "path", "transform": {"x": x, "y": y},
                               "fill": fill, "points": pts[0], "closed": True,
                               "libraryAsset": asset_id, "keepColors": True}
        if len(pts) > 1:
            obj["subpaths"] = pts[1:]
        if rule == "evenodd":
            obj["fillRule"] = "evenodd"
        if op < 1:
            obj["opacity"] = round(op, 3)
        objs.append(obj)
    return objs


# ---------------------------------------------------------------- retrieval
_NEGATION = re.compile(r"\b(?:no|not|never|without|avoid(?:ing)?|omit(?:ting)?|exclud\w*|don't|dont|"
                       r"do\s+not|must\s+not|should\s+not)\b(?:\s+\w+){0,4}\s*$")

# Multi-word concepts that must win over single-word synonyms ("water cycle" is
# not a bicycle). Each maps to the assets that concept legitimately implies.
CONCEPTS: dict[str, tuple[str, ...]] = {
    "water cycle": ("droplet",), "hydrologic cycle": ("droplet",), "hydrological cycle": ("droplet",),
    "carbon cycle": (), "nitrogen cycle": (), "rock cycle": ("rock",), "life cycle": (), "lifecycle": (),
    "business cycle": (), "news cycle": (), "sleep cycle": (), "moon cycle": ("full_moon",),
    "lunar cycle": ("full_moon",), "cell cycle": ("microbe",), "krebs cycle": (), "day night cycle": ("sun", "crescent_moon"),
    "cycle": (), "cycles": (), "solar panel": (), "solar system": ("sun", "ringed_planet"),
    "food chain": (), "key idea": (), "key concept": (), "plant cell": ("seedling", "microbe"),
    # Thermal effects are not visual fire intent. Require fire/flame wording.
    "heat": (), "heating": (), "heated": (), "heats": (), "warm": (), "warms": (), "warming": (),
    "hot": (), "temperature": (), "thermal": (),
}


@lru_cache(maxsize=1)
def _phrase_index() -> tuple[tuple[str, tuple[str, ...]], ...]:
    rows: list[tuple[str, tuple[str, ...]]] = []
    for entry in catalog()["assets"]:
        phrases = {entry["id"].replace("_", " "), entry["name"].lower(), *map(str.lower, entry["synonyms"])}
        for p in phrases:
            rows.append((p, (entry["id"],)))
    known = {e["id"] for e in catalog()["assets"]}
    for phrase, ids in CONCEPTS.items():
        rows.append((phrase, tuple(i for i in ids if i in known)))
    # Longer phrases first so "rain cloud" wins over "cloud" and concepts win over words.
    return tuple(sorted(rows, key=lambda r: (-len(r[0]), r[0])))


def resolve(text: str) -> dict[str, list[str]]:
    """Map prompt text to {'include': [...], 'exclude': [...]} asset ids (stable order)."""
    include: list[str] = []
    exclude: list[str] = []
    if not isinstance(text, str):
        return {"include": include, "exclude": exclude}
    segments = re.split(r"[,.;:!?]+|\b(?:but|however|except|instead)\b", text.lower())
    for seg in segments:
        norm = " " + re.sub(r"[^a-z0-9']+", " ", seg).strip() + " "
        taken = [False] * len(norm)
        for phrase, idents in _phrase_index():
            for m in re.finditer(rf"(?<= ){re.escape(phrase)}(?:e?s)?(?= )", norm):
                if any(taken[m.start():m.end()]):
                    continue
                for k in range(m.start(), m.end()):
                    taken[k] = True
                target = exclude if _NEGATION.search(norm[:m.start()]) else include
                for ident in idents:
                    if ident not in target:
                        target.append(ident)
    include = [i for i in include if i not in exclude]
    return {"include": include, "exclude": exclude}


_STOP = set("""a an the and or of in on at to for with from by about into over under is are was were be been
being this that these those it its as how why what when where which who show shows showing explain explains
make video scene animation draw some many few their his her our your my we you they i there here very more
most less than then so do does not no without never avoid don't dont must should can could will would also
simple short lesson about up down out off one two three four five learn learning teach kids works work through
between while during each other like using use used process cycle""".split())


def unsupported_nouns(text: str, limit: int = 12) -> list[str]:
    """Content words in ``text`` not covered by any library phrase (reported, never substituted)."""
    if not isinstance(text, str):
        return []
    lowered = " " + re.sub(r"[^a-z0-9']+", " ", text.lower()) + " "
    for phrase, _ in _phrase_index():
        lowered = re.sub(rf"(?<= ){re.escape(phrase)}(?:e?s)?(?= )", " ", lowered)
    out: list[str] = []
    for w in lowered.split():
        if len(w) > 2 and w not in _STOP and not w.isdigit() and w not in out:
            out.append(w)
    return out[:limit]


def attribution_lines(ids: Iterable[str]) -> list[str]:
    return sorted({f"{get(i)['name']}: {get(i)['attribution']} ({get(i)['source_url']})" for i in ids})
