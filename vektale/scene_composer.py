"""Compose library assets into a staged scene and animate them per beat.

Assets are placed by semantic zone (sky, horizon, ground, water) with a scale
chosen per asset kind (mountains large, clouds medium, objects small), instead
of floating as edge icons. Assets that a beat's label or narration refers to
stay hidden until that beat, then grow in. Rain beats get falling drops and
condensation beats grow the cloud.
"""
from __future__ import annotations

from typing import Any, Mapping, Sequence
import math
import re

from vektale import asset_library
from vektale.semantic_visuals import demonstration_lookup

W, H = 1280, 720
SKY = {"sun", "cloud", "rain_cloud", "snow_cloud", "lightning_cloud", "rainbow", "full_moon", "crescent_moon", "star",
       "comet", "milky_way", "ringed_planet", "satellite", "rocket", "airplane", "bird", "tornado", "snowflake",
       "high_voltage", "butterfly", "honeybee"}
HORIZON = {"mountain", "volcano", "desert", "house", "office_building", "factory", "school", "hospital",
           "classical_building", "castle", "tent", "deciduous_tree", "evergreen_tree", "palm_tree"}
WATER = {"water_wave"}
SIZE = {"mountain": 420, "volcano": 360, "desert": 360, "office_building": 260, "factory": 250, "castle": 250,
        "school": 230, "hospital": 230, "classical_building": 230, "house": 210, "tent": 170,
        "deciduous_tree": 210, "evergreen_tree": 210, "palm_tree": 210,
        "sun": 170, "cloud": 190, "rain_cloud": 190, "snow_cloud": 190, "lightning_cloud": 190, "rainbow": 220,
        "full_moon": 140, "crescent_moon": 130, "milky_way": 220, "ringed_planet": 160}
# Slots avoid the centered beat panel (x 360..920, y 185..545) where possible.
SKY_SLOTS = [(1090, 215), (190, 235), (980, 160), (300, 150), (1180, 330), (110, 360)]
HORIZON_SLOTS = [(170, 470), (1110, 470), (330, 500), (950, 500), (60, 520), (1230, 520)]
GROUND_SLOTS = [(250, 585), (1030, 585), (120, 600), (1160, 600), (380, 610), (900, 610)]
BEAT_START = 0.5


def _beat_window(index: int, count: int, duration: float) -> tuple[float, float]:
    start = min(BEAT_START, duration * .1)
    span = (duration - start) / max(1, count)
    return start + index * span, min(duration, start + (index + 1) * span)


def project_shadow(light: tuple[float, float], point: tuple[float, float], ground_y: float) -> tuple[float, float]:
    """Intersect the ray light -> occluder with a horizontal receiving plane.

    Screen coordinates increase downward. Reject geometry where the receiving
    plane is not beyond the occluder, rather than inventing a backwards shadow.
    """
    lx, ly = light
    px, py = point
    if not all(math.isfinite(v) for v in (lx, ly, px, py, ground_y)) or not ly < py <= ground_y:
        raise ValueError("light must be above the occluder and receiving plane")
    t = (ground_y - ly) / (py - ly)
    return lx + t * (px - lx), ground_y


def _path(ident: str, points: list[list[float]], color: str, *, fill: str | None = None,
          width: float = 4) -> dict[str, Any]:
    return {"id": ident, "type": "path", "transform": {"x": 0, "y": 0},
            "points": points, "closed": fill is not None, "fill": fill,
            "stroke": {"color": color, "width": width}, "keepColors": True}


def _growth(obj: dict[str, Any], start: float, end: float) -> None:
    """Grow a path from its first point, preserving the anatomical attachment."""
    x, y = obj["points"][0]
    obj["points"] = [[px - x, py - y] for px, py in obj["points"]]
    obj["transform"] = {"x": x, "y": y, "scaleX": .001, "scaleY": .001}
    obj["opacity"] = 0
    obj["keyframes"] = [
        {"time": start, "property": "opacity", "value": 0, "easing": "step"},
        {"time": min(end, start + .05), "property": "opacity", "value": 1, "easing": "step"},
        *[{"time": t, "property": p, "value": v, "easing": "easeInOut"}
          for p in ("scaleX", "scaleY") for t, v in ((start, .001), (end, 1))],
    ]


def compose_demonstration(beats: Sequence[Mapping[str, Any]], duration: float,
                          context: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Build a concept demonstration, not a scripted video or narration template.

    All geometry is ordinary editable Scene IR. Timings are fractions of the
    supplied segment, independent of beat count. Unknown subjects return empty.
    """
    text = context + " " + " ".join(f"{b.get('label', '')} {b.get('narration', '')}" for b in beats)
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration must be finite and positive")
    mechanisms = demonstration_lookup(text)
    if "shadow" in mechanisms:
        ground, x, top = 540., 620., 340.
        times = [0., duration * .5, duration]
        objects = [{"id": "demo-shadow-ground", "type": "rect", "transform": {"x": 640, "y": 590},
                    "width": 1120, "height": 100, "fill": "#44536B", "keepColors": True}]
        # A thin opaque post has a single top boundary ray and a grounded base.
        # Shadow and ray are sampled from the SAME source positions. Linear
        # source motion at constant height keeps projection exactly linear.
        lights = [(240., 180.), (380., 180.), (780., 180.)]
        tips = [project_shadow(light, (x, top), ground)[0] for light in lights]
        shadow = {"id": "demo-shadow-projection", "type": "rect", "transform": {"x": (x + tips[0])/2, "y": ground + 6},
                  "width": 1, "height": 12, "fill": "#111827", "keepColors": True, "keyframes": []}
        # Signed scale mirrors the strip when the source crosses the post.
        for t, tip in zip(times, tips):
            shadow["keyframes"].extend([
                {"time": t, "property": "x", "value": (x + tip)/2, "easing": "linear"},
                {"time": t, "property": "scaleX", "value": tip-x, "easing": "linear"}])
        objects.append(shadow)
        source = {"id": "demo-shadow-source", "type": "ellipse", "transform": {"x": lights[0][0], "y": lights[0][1]},
                  "width": 50, "height": 50, "fill": "#FFE08A", "keepColors": True,
                  "keyframes": [{"time": t, "property": "x", "value": p[0], "easing": "linear"} for t, p in zip(times, lights)]}
        objects.append(source)
        # A ray is a unit segment transformed from the light to the ground tip.
        # Rotation interpolation would bend this relationship, so show sampled
        # construction rays only at each held measurement, not a misleading tween.
        for i, (light, tip) in enumerate(zip(lights, tips)):
            ray = _path(f"demo-shadow-ray-{i}", [list(light), [tip, ground]], "#FFE08A", width=2)
            ray["opacity"] = 0
            t = times[i]
            ray["keyframes"] = [{"time": t, "property": "opacity", "value": .8, "easing": "step"},
                                {"time": min(duration, t + duration*.035), "property": "opacity", "value": 0, "easing": "step"}]
            objects.append(ray)
        objects.append({"id": "demo-shadow-occluder", "type": "rect", "transform": {"x": x, "y": (top+ground)/2},
                        "width": 24, "height": ground-top, "fill": "#D7E3F0", "keepColors": True})
        return objects, [{"asset": "shadow-demonstration", "zone": "demonstration", "hierarchy": "midground",
                          "relationships": ["source→occluder→receiving-plane", "shadow-opposite-source"],
                          "framing": [80, 150, 1200, 640], "projectionSamples": [{"time": t, "light": list(l), "tip": [tip, ground]} for t, l, tip in zip(times, lights, tips)]}]
    if "germination" in mechanisms:
        objects = [{"id": "demo-seed-soil", "type": "rect", "transform": {"x": 640, "y": 535},
                    "width": 1040, "height": 210, "fill": "#614632", "keepColors": True},
                   _path("demo-seed-surface", [[120, 430], [1160, 430]], "#BB9761", width=5),
                   {"id": "demo-seed-coat", "type": "ellipse", "transform": {"x": 640, "y": 465, "scaleX": 1.3},
                    "width": 50, "height": 50, "fill": "#BD8855", "keepColors": True}]
        # Root first, downward into soil. Shoot follows upward through surface.
        root = _path("demo-seed-radicle", [[640, 480], [635, 510], [645, 550], [632, 600]], "#F2DCAD", width=9)
        _growth(root, duration*.15, duration*.48)
        objects.append(root)
        for i, points in enumerate(([[640, 535], [609, 553], [590, 574]], [[640, 565], [673, 583], [686, 602]])):
            branch = _path(f"demo-seed-root-branch-{i}", points, "#F2DCAD", width=4)
            _growth(branch, duration*.5, duration*.72)
            objects.append(branch)
        shoot = _path("demo-seed-shoot", [[640, 458], [653, 423], [644, 381], [640, 328]], "#8BCF72", width=12)
        _growth(shoot, duration*.48, duration*.78)
        objects.append(shoot)
        for i, points in enumerate(([[640, 350], [603, 310], [575, 316], [596, 347]],
                                    [[640, 338], [680, 294], [708, 303], [683, 336]])):
            leaf = _path(f"demo-seed-leaf-{i}", points, "#84CF66", fill="#84CF66", width=2)
            _growth(leaf, duration*.79, duration*.96)
            objects.append(leaf)
        return objects, [{"asset": "germination-demonstration", "zone": "demonstration", "hierarchy": "midground",
                          "relationships": ["seed-below-soil-surface", "radicle-before-shoot", "root-down-shoot-up", "leaves-after-emergence"],
                          "framing": [120, 270, 1160, 640]}]
    # Build this as a mechanism when cycle stages are described, rather than
    # supplying a fixed narrated clip. All positions are procedural Scene IR.
    if "water cycle" in mechanisms or re.search(r"\bwater\s+cycle\b", text, re.I) or all(
            re.search(pattern, text, re.I) for pattern in
            (r"\bevaporat\w*\b", r"\bcondens\w*\b", r"\bprecipitat\w*\b", r"\brunoff\b")):
        ground_y, sea_y = 590., 625.
        objects: list[dict[str, Any]] = [
            {"id": "demo-water-cycle-sun", "type": "ellipse", "transform": {"x": 205, "y": 320},
             "width": 78, "height": 78, "fill": "#FFD34F", "stroke": {"color": "#F29A38", "width": 8}, "keepColors": True},
            {"id": "demo-water-cycle-sea", "type": "rect", "transform": {"x": 340, "y": 650},
             "width": 680, "height": 140, "fill": "#087FAB", "keepColors": True},
            {"id": "demo-water-cycle-land", "type": "rect", "transform": {"x": 1010, "y": 555},
             "width": 540, "height": 270, "fill": "#82965A", "keepColors": True},
            _path("demo-water-cycle-shore", [[680, sea_y], [730, ground_y]], "#55C7E8", width=5),
            _path("demo-water-cycle-slope", [[730, ground_y], [900, 470], [1080, 390], [1280, 390]], "#6D8751", width=8),
            {"id": "demo-water-cycle-cloud", "type": "ellipse", "transform": {"x": 890, "y": 245},
             "width": 230, "height": 105, "fill": "#D9EAF4", "keepColors": True, "opacity": 0,
             "keyframes": [
                 {"time": duration*.34, "property": "opacity", "value": 0, "easing": "step"},
                 {"time": duration*.5, "property": "opacity", "value": 1, "easing": "easeInOut"},
                 {"time": duration*.34, "property": "scaleX", "value": .2, "easing": "easeInOut"},
                 {"time": duration*.5, "property": "scaleX", "value": 1, "easing": "easeInOut"},
                 {"time": duration*.34, "property": "scaleY", "value": .2, "easing": "easeInOut"},
                 {"time": duration*.5, "property": "scaleY", "value": 1, "easing": "easeInOut"}]},
        ]
        for i, (dx, dy) in enumerate(((-58, 0), (58, 0), (0, -58), (0, 58), (-42, -42), (42, -42), (-42, 42), (42, 42))):
            ray = _path(f"demo-water-cycle-sun-ray-{i}", [[205 + dx * .72, 320 + dy * .72],
                                                             [205 + dx, 320 + dy]], "#F29A38", width=7)
            objects.append(ray)
        for i, (x, y, width, height) in enumerate(((810, 250, 118, 105), (865, 218, 132, 125), (930, 247, 112, 100))):
            puff = {"id": f"demo-water-cycle-cloud-puff-{i}", "type": "ellipse",
                    "transform": {"x": x, "y": y, "scaleX": .2, "scaleY": .2},
                    "width": width, "height": height, "fill": "#D9EAF4", "keepColors": True,
                    "opacity": 0, "keyframes": [
                        {"time": duration*.34, "property": "opacity", "value": 0, "easing": "step"},
                        {"time": duration*.5, "property": "opacity", "value": 1, "easing": "easeInOut"},
                        {"time": duration*.34, "property": "scaleX", "value": .2, "easing": "easeInOut"},
                        {"time": duration*.5, "property": "scaleX", "value": 1, "easing": "easeInOut"},
                        {"time": duration*.34, "property": "scaleY", "value": .2, "easing": "easeInOut"},
                        {"time": duration*.5, "property": "scaleY", "value": 1, "easing": "easeInOut"}]}
            objects.append(puff)
        # Vapor rises from the sea toward the cloud; rain descends to the
        # elevated slope, and a connected stream follows the slope back to sea.
        vapor_start, vapor_end = duration*.12, duration*.34
        for i, x in enumerate((220, 330, 440)):
            vapor = _path(f"demo-water-cycle-vapor-{i}", [[x, 600], [x-8, 550], [x+8, 500], [x, 450], [x+18, 400]], "#D8F6FF", width=6)
            _growth(vapor, vapor_start, vapor_end)
            objects.append(vapor)
        condensation = _path("demo-water-cycle-condensation", [[530, 370], [620, 320], [720, 300], [790, 270]], "#8FD5EA", width=6)
        _growth(condensation, duration*.34, duration*.5)
        objects.append(condensation)
        condensation_cloud = {"id": "demo-water-cycle-condensation-cloud", "type": "ellipse",
                              "transform": {"x": 890, "y": 245, "scaleX": .2, "scaleY": .2},
                              "width": 230, "height": 105, "fill": "#D9EAF4", "keepColors": True,
                              "opacity": 0, "keyframes": [
                                  {"time": duration*.34, "property": "opacity", "value": 0, "easing": "step"},
                                  {"time": duration*.5, "property": "opacity", "value": 1, "easing": "easeInOut"},
                                  {"time": duration*.34, "property": "scaleX", "value": .2, "easing": "easeInOut"},
                                  {"time": duration*.5, "property": "scaleX", "value": 1, "easing": "easeInOut"},
                                  {"time": duration*.34, "property": "scaleY", "value": .2, "easing": "easeInOut"},
                                  {"time": duration*.5, "property": "scaleY", "value": 1, "easing": "easeInOut"}]}
        objects.append(condensation_cloud)
        rain_start, rain_end = duration*.52, duration*.7
        for i, x in enumerate((850, 900, 950, 1000)):
            rain = _path(f"demo-water-cycle-precipitation-{i}", [[x, 300], [x-5, 350], [x+3, 400], [x+20, 450]], "#72BFE0", width=6)
            _growth(rain, rain_start, rain_end)
            objects.append(rain)
        runoff = _path("demo-water-cycle-runoff", [[1060, 400], [1000, 430], [930, 475], [850, 525], [770, 570], [680, 610]], "#55C7E8", width=12)
        _growth(runoff, duration*.72, duration*.94)
        objects.append(runoff)
        flow = {"id": "demo-water-cycle-runoff-flow", "type": "ellipse",
                "transform": {"x": 1060, "y": 400}, "width": 24, "height": 30,
                "fill": "#B8F2FF", "keepColors": True,
                "keyframes": [
                    {"time": duration*.72, "property": "x", "value": 1060, "easing": "linear"},
                    {"time": duration*.94, "property": "x", "value": 680, "easing": "linear"},
                    {"time": duration*.72, "property": "y", "value": 400, "easing": "linear"},
                    {"time": duration*.94, "property": "y", "value": 610, "easing": "linear"}]}
        objects.append(flow)
        return objects, [{"asset": "water-cycle-demonstration", "zone": "demonstration", "hierarchy": "midground",
                          "relationships": ["evaporation-up-from-sea", "vapor-condenses-at-cloud", "precipitation-down-from-cloud", "runoff-downhill-to-sea"],
                          "framing": [0, 190, 1280, 690]}]
    return [], []


def _reveal(objs: list[dict[str, Any]], start: float, *, grow: float = 0.35, dur: float = 0.8) -> None:
    for obj in objs:
        obj["opacity"] = 0
        obj["keyframes"] = [
            {"time": round(max(0, start - 0.01), 3), "property": "opacity", "value": 0, "easing": "linear"},
            {"time": round(start + dur * .6, 3), "property": "opacity", "value": 1, "easing": "easeInOut"},
            {"time": round(max(0, start - 0.01), 3), "property": "scaleX", "value": grow, "easing": "linear"},
            {"time": round(start + dur, 3), "property": "scaleX", "value": 1, "easing": "easeInOut"},
            {"time": round(max(0, start - 0.01), 3), "property": "scaleY", "value": grow, "easing": "linear"},
            {"time": round(start + dur, 3), "property": "scaleY", "value": 1, "easing": "easeInOut"},
        ]


def _drift(objs: list[dict[str, Any]], x: float, duration: float, amount: float = 24) -> None:
    for obj in objs:
        frames = obj.setdefault("keyframes", [])
        frames += [{"time": 0, "property": "x", "value": x, "easing": "easeInOut"},
                   {"time": round(duration, 3), "property": "x", "value": x + amount, "easing": "easeInOut"}]


def _rain(cloud_xy: tuple[float, float], start: float, end: float, ground_y: float, serial: str) -> list[dict[str, Any]]:
    drops: list[dict[str, Any]] = []
    cx, cy = cloud_xy
    for k in range(7):
        x = cx - 60 + k * 20
        offset = (k % 3) * 0.22
        for part in asset_library.expand("droplet", x, cy + 40, size=26, prefix=f"{serial}-drop{k}"):
            frames = [{"time": round(start - 0.01, 3), "property": "opacity", "value": 0, "easing": "step"}]
            t = start + offset
            while t + 0.7 <= end:
                frames += [{"time": round(t, 3), "property": "y", "value": cy + 40, "easing": "step"},
                           {"time": round(t + 0.01, 3), "property": "opacity", "value": 0.95, "easing": "step"},
                           {"time": round(t + 0.7, 3), "property": "y", "value": ground_y, "easing": "linear"},
                           {"time": round(t + 0.71, 3), "property": "opacity", "value": 0, "easing": "step"}]
                t += 0.75
            part["opacity"] = 0
            part["keyframes"] = frames
            drops.append(part)
    return drops


def _is_liquid_water_context(text: str) -> bool:
    return bool(re.search(r"\b(?:droplets?|rain(?:fall)?|precipitation)\b", text, re.IGNORECASE))


def _vapor_paths(start: float, end: float, serial: str) -> list[dict[str, Any]]:
    paths = []
    for index, x in enumerate((270, 1010, 320, 960)):
        points = [[0, 0], [8, -18], [0, -36], [8, -54], [0, -72]]
        paths.append({
            "id": f"{serial}-{index}", "type": "path", "transform": {"x": x, "y": 610},
            "points": points, "closed": False, "fill": None,
            "stroke": {"color": "#D8F6FF", "width": 5}, "opacity": 0.0,
            "keyframes": [
                {"time": round(max(0, start - .01), 3), "property": "opacity", "value": 0, "easing": "step"},
                {"time": round(start + .25, 3), "property": "opacity", "value": .72, "easing": "easeInOut"},
                {"time": round(end, 3), "property": "opacity", "value": .35, "easing": "easeInOut"},
                {"time": round(max(0, start - .01), 3), "property": "y", "value": 610, "easing": "linear"},
                {"time": round(end, 3), "property": "y", "value": 455, "easing": "easeInOut"},
            ],
        })
    return paths


def composition_layers(objects: Sequence[dict[str, Any]], placements: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Partition the existing compose result into supported Scene IR layers.

    Scientific relationships stay on one plane so camera parallax cannot detach
    a shadow from its occluder or roots from their seed.
    """
    buckets: dict[str, list[dict[str, Any]]] = {"background": [], "midground": [], "foreground": []}
    for obj in objects:
        row = next((p for p in placements if obj["id"].startswith(f"library-{p['asset']}-")), None)
        hierarchy = row.get("hierarchy", "midground") if row else "midground"
        buckets[hierarchy].append(obj)
    return [{"id": f"library-{name}", "name": f"Library {name.title()}", "visible": True, "locked": False,
             "depth": depth, "parallax": parallax, "objects": buckets[name]}
            for name, depth, parallax in (("background", 2, .35), ("midground", 3, .75), ("foreground", 4, 1.0))
            if buckets[name]]


def spatial_relationships(text: str, asset_ids: Sequence[str]) -> list[dict[str, str]]:
    """Resolve explicit pairwise relationships using the actual library catalog.

    Ambiguous multi-subject clauses are left alone instead of fabricating a
    relation. Returned IDs can also be consumed by an image compositor.
    """
    allowed = set(asset_ids)
    result = []
    for clause in re.split(r"[.;!?]", text):
        match = re.search(r"\b(beside|next to|above|below|under|near)\b", clause, re.I)
        if not match:
            continue
        left = [a for a in asset_library.resolve(clause[:match.start()])["include"] if a in allowed]
        right = [a for a in asset_library.resolve(clause[match.end():])["include"] if a in allowed]
        if len(left) == len(right) == 1 and left[0] != right[0]:
            result.append({"subject": left[0], "relation": match.group().lower(), "object": right[0]})
    return result


def compose(asset_ids: Sequence[str], beats: Sequence[Mapping[str, Any]], duration: float,
            *, context: str = "") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Return (objects, placements). Objects are back-to-front Scene IR paths."""
    demo_objects, demo_places = compose_demonstration(beats, duration, context)
    if demo_objects:
        return demo_objects, demo_places
    beat_refs: dict[str, int] = {}
    vapor_beats: list[tuple[float, float, int]] = []
    for i, beat in enumerate(beats):
        text = f"{beat.get('label', '')}. {beat.get('narration', '')}"
        refs = asset_library.resolve(text)["include"]
        for ident in refs:
            if ident == "droplet" and not _is_liquid_water_context(text):
                continue
            beat_refs.setdefault(ident, i)
        if re.search(r"\b(?:vapor|evaporation)\b", text, re.IGNORECASE) and not re.search(r"\bcondens", text, re.IGNORECASE):
            vapor_beats.append((*_beat_window(i, len(beats), duration), i))
    zones = {"sky": [], "horizon": [], "ground": [], "water": []}
    entries = {entry["id"]: entry for entry in asset_library.assets()}
    relationships = spatial_relationships(context + ". " + ". ".join(
        f"{b.get('label', '')} {b.get('narration', '')}" for b in beats), asset_ids)
    related_positions: dict[str, tuple[float, float]] = {}
    for relation in relationships:
        subject, target = relation["subject"], relation["object"]
        if relation["relation"] in ("beside", "next to", "near"):
            related_positions.update({subject: (440, 510), target: (830, 510)})
        else:
            upper, lower = (subject, target) if relation["relation"] == "above" else (target, subject)
            related_positions.update({upper: (640, 275), lower: (640, 530)})
    for ident in dict.fromkeys(asset_ids):
        if ident not in entries:
            continue  # Retrieval diagnostics own unknown assets, never substitute.
        categories = entries[ident].get("categories", [])
        zone = "water" if ident in WATER else "sky" if ident in SKY else "horizon" if ident in HORIZON or "buildings" in categories else "ground"
        zones[zone].append(ident)
    back: list[dict[str, Any]] = []
    front: list[dict[str, Any]] = []
    placements: list[dict[str, Any]] = []
    positions: dict[str, tuple[float, float]] = {}
    for zone, slots in (("horizon", HORIZON_SLOTS), ("sky", SKY_SLOTS), ("ground", GROUND_SLOTS)):
        count = len(zones[zone])
        for index, ident in enumerate(zones[zone]):
            # Preserve established sparse framing, but never silently discard the
            # seventh requested asset. Dense casts use evenly spaced staging.
            x, y = slots[index] if count <= len(slots) else (100 + 1080*(index+.5)/count, {"sky": 225, "horizon": 480, "ground": 585}[zone])
            size = SIZE.get(ident, 120 if zone == "ground" else 150)
            if count > len(slots):
                size = min(size, 1000/count)
            if zone == "horizon":
                y = y - size * 0.32  # sit the base on the horizon line
            if ident in related_positions:
                x, y = related_positions[ident]
            objs = asset_library.expand(ident, x, y, size=size, prefix=f"library-{ident}")
            positions[ident] = (x, y)
            placements.append({"asset": ident, "zone": zone, "hierarchy": "midground" if ident in related_positions else "foreground" if zone == "ground" else "background",
                               "relationships": [r for r in relationships if ident in (r["subject"], r["object"])],
                               "framing": [round(x-size/2, 1), round(y-size/2, 1), round(x+size/2, 1), round(y+size/2, 1)],
                               "x": x, "y": round(y, 1), "size": size,
                               "beat": beat_refs.get(ident)})
            if ident in beat_refs:
                start, end = _beat_window(beat_refs[ident], len(beats), duration)
                _reveal(objs, start, grow=0.2 if ident.endswith("cloud") or ident == "cloud" else 0.4)
            elif zone == "sky" and "cloud" in ident:
                _drift(objs, x, duration)
            (back if zone != "ground" else front).extend(objs)
    if zones["water"]:
        # A continuous water plane with a few low-profile wave crests, rather than
        # a row of repeated square emoji silhouettes.
        front.append({"id": "library-water-plane", "type": "rect", "transform": {"x": W/2, "y": 654},
                      "width": W + 100, "height": 142, "fill": "#087FAB", "keepColors": True})
        for tile, x in enumerate((130, 470, 810, 1150)):
            objs = asset_library.expand("water_wave", x, 634, size=150, prefix=f"library-water_wave-{tile}")
            for obj in objs:
                obj["transform"]["scaleY"] = 0.45
            front.extend(objs)
        placements.append({"asset": "water_wave", "zone": "water", "x": W / 2, "y": 654, "size": 150,
                           "beat": beat_refs.get("water_wave")})
    for start, end, beat_index in vapor_beats:
        front.extend(_vapor_paths(start, end, f"library-vapor-{beat_index}"))
    # Rain: falling drops under the rain cloud (or a cloud) during the rain beat.
    for i, beat in enumerate(beats):
        refs = asset_library.resolve(f"{beat.get('label', '')}. {beat.get('narration', '')}")["include"]
        if "rain_cloud" in refs:
            source = positions.get("rain_cloud") or positions.get("cloud")
            if source:
                start, end = _beat_window(i, len(beats), duration)
                front.extend(_rain(source, start + 0.6, end, 600, f"library-rain-{i}"))
    # Guard short saved-plan segments: no generated animation exceeds the clip.
    for obj in back + front:
        for frame in obj.get("keyframes", []):
            frame["time"] = round(max(0, min(duration, frame["time"])), 6)
    return back + front, placements
