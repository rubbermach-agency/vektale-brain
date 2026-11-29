"""Data-defined 2D character rigs and deterministic animation primitives.

This module is intentionally standalone: existing Scene IR and renderer APIs do not
change. Joint angles are degrees, positions are local units, and +Y points down.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Mapping


class RigError(ValueError):
    """Invalid rig or animation data."""


def _finite(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RigError(f"{name} must be a finite number")
    return float(value)


@dataclass(frozen=True)
class Joint:
    name: str
    parent: str | None = None
    x: float = 0.0
    y: float = 0.0
    length: float = 0.0
    angle: float = 0.0
    min_angle: float = -180.0
    max_angle: float = 180.0

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "Joint":
        return cls(str(data["name"]), data.get("parent"), *(_finite(data.get(k, d), k) for k, d in (("x", 0), ("y", 0), ("length", 0), ("angle", 0), ("min_angle", -180), ("max_angle", 180))))


@dataclass
class CharacterRig:
    joints: dict[str, Joint]
    angles: dict[str, float] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "CharacterRig":
        entries = data.get("joints")
        if not isinstance(entries, list): raise RigError("joints must be a list")
        joints = [Joint.from_dict(item) for item in entries]
        result = cls({j.name: j for j in joints})
        if len(result.joints) != len(joints): raise RigError("joint names must be unique")
        for joint in joints:
            if joint.parent is not None and joint.parent not in result.joints: raise RigError(f"unknown parent for {joint.name}: {joint.parent}")
            if joint.length < 0 or joint.min_angle > joint.max_angle: raise RigError(f"invalid limits or length for {joint.name}")
        result._topological()
        result.angles = {name: joint.angle for name, joint in result.joints.items()}
        return result

    def _topological(self) -> list[str]:
        order, visiting, visited = [], set(), set()
        def visit(name: str) -> None:
            if name in visiting: raise RigError("joint hierarchy contains a cycle")
            if name in visited: return
            visiting.add(name)
            parent = self.joints[name].parent
            if parent: visit(parent)
            visiting.remove(name); visited.add(name); order.append(name)
        for name in self.joints: visit(name)
        return order

    def set_angle(self, name: str, angle: float) -> None:
        if name not in self.joints: raise RigError(f"unknown joint: {name}")
        joint = self.joints[name]
        self.angles[name] = min(joint.max_angle, max(joint.min_angle, _finite(angle, "angle")))

    def fk(self) -> dict[str, tuple[float, float, float]]:
        """Return each joint's world origin and world angle."""
        world: dict[str, tuple[float, float, float]] = {}
        for name in self._topological():
            joint = self.joints[name]; angle = self.angles.get(name, joint.angle)
            if joint.parent is None: world[name] = (joint.x, joint.y, angle); continue
            px, py, pa = world[joint.parent]; radians = math.radians(pa)
            world[name] = (px + joint.x * math.cos(radians) - joint.y * math.sin(radians), py + joint.x * math.sin(radians) + joint.y * math.cos(radians), pa + angle)
        return world

    def to_definition(self, character_id: str, *, name: str = "", states: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Serialize this rig to Scene IR v2's generic character definition shape.

        This is a data adapter only. It does not upgrade a v1 scene or imply that
        renderers understand articulated rigs. Callers place the result in
        ``scene['definitions']['characters']`` for v2-capable consumers.
        """
        if not isinstance(character_id, str) or not character_id.strip():
            raise RigError("character_id must be a non-empty string")
        return {
            "id": character_id,
            **({"name": name} if name else {}),
            "root": {"type": "procedural-rig", "coordinate_system": "2d-y-down-degrees", "joints": [
                {"name": j.name, "parent": j.parent, "x": j.x, "y": j.y, "length": j.length,
                 "angle": self.angles.get(j.name, j.angle), "min_angle": j.min_angle, "max_angle": j.max_angle}
                for j in (self.joints[k] for k in self._topological())
            ]},
            "parts": [],
            "metadata": {"animation_states": dict(states or {})},
        }

    @classmethod
    def from_definition(cls, definition: Mapping[str, Any]) -> "CharacterRig":
        """Load a character definition produced by :meth:`to_definition`."""
        root = definition.get("root")
        if not isinstance(root, Mapping) or root.get("type") != "procedural-rig":
            raise RigError("character definition root must be a procedural-rig")
        if root.get("coordinate_system") != "2d-y-down-degrees":
            raise RigError("unsupported rig coordinate system")
        return cls.from_dict({"joints": root.get("joints")})

    def solve_two_bone_ik(self, root: str, mid: str, end: str, target: tuple[float, float], bend: int = 1) -> tuple[float, float]:
        """Solve a planar two-link chain, setting root/mid local angles; returns them."""
        if bend not in (-1, 1): raise RigError("bend must be -1 or 1")
        a, b = self.joints[root].length, self.joints[mid].length
        if a <= 0 or b <= 0 or self.joints[mid].parent != root or self.joints[end].parent != mid: raise RigError("IK requires a valid two-link chain with positive lengths")
        pose = self.fk(); ox, oy, base = pose[root]; dx, dy = _finite(target[0], "target x") - ox, _finite(target[1], "target y") - oy
        distance = math.hypot(dx, dy); distance = min(a + b - 1e-9, max(abs(a - b) + 1e-9, distance))
        cosine = min(1.0, max(-1.0, (distance * distance - a * a - b * b) / (2 * a * b)))
        elbow = bend * math.degrees(math.acos(cosine))
        direction = math.degrees(math.atan2(dy, dx))
        shoulder = direction - math.degrees(math.atan2(b * math.sin(math.radians(elbow)), a + b * math.cos(math.radians(elbow))))
        parent = self.joints[root].parent
        parent_angle = pose[parent][2] if parent else 0.0
        self.set_angle(root, shoulder - parent_angle)
        self.set_angle(mid, elbow)
        return self.angles[root], self.angles[mid]


def blend_states(states: Mapping[str, Mapping[str, float]], weights: Mapping[str, float]) -> dict[str, float]:
    """Weighted blend of named scalar channels (expressions, visemes or poses)."""
    total = sum(max(0.0, _finite(w, "weight")) for w in weights.values())
    if total > 1 + 1e-9: raise RigError("state weights must sum to at most 1")
    result: dict[str, float] = {}
    for state, weight in weights.items():
        if state not in states: raise RigError(f"unknown state: {state}")
        w = max(0.0, float(weight))
        for channel, value in states[state].items(): result[channel] = result.get(channel, 0.0) + _finite(value, channel) * w
    return result


def compose_locomotion(*layers: Mapping[str, float]) -> dict[str, float]:
    """Add locomotion offsets by channel, enabling walk + bounce + gesture composition."""
    result: dict[str, float] = {}
    for layer in layers:
        for channel, value in layer.items(): result[channel] = result.get(channel, 0.0) + _finite(value, channel)
    return result


def apply_pose(rig: CharacterRig, pose: Mapping[str, float], weight: float = 1.0) -> None:
    w = _finite(weight, "weight")
    if not 0 <= w <= 1: raise RigError("pose weight must be between 0 and 1")
    for name, angle in pose.items(): rig.set_angle(name, rig.angles.get(name, rig.joints[name].angle) * (1-w) + _finite(angle, name) * w)


@dataclass(frozen=True)
class CharacterDesign:
    """Stable, reusable visual identity and proportions for a simple 2D character."""
    character_id: str
    colors: Mapping[str, str] = field(default_factory=lambda: {
        "skin": "#e6ad83", "clothing": "#4777b8", "accent": "#e7b84b",
        "hair": "#49352d", "eye": "#20242a", "mouth": "#8f3d46",
    })
    widths: Mapping[str, float] = field(default_factory=lambda: {
        "head": 18, "torso": 20, "upper_arm": 5, "lower_arm": 4,
        "upper_leg": 7, "lower_leg": 6, "hand": 4, "foot": 6,
    })
    head_radius: float = 10
    # Optional richer look. Absent values keep the original geometry byte-for-byte.
    outfit: Mapping[str, str] | None = None
    expression: str = "neutral"
    hair_style: str = "short"

    def __post_init__(self) -> None:
        if not isinstance(self.character_id, str) or not self.character_id.strip():
            raise RigError("character_id must be a non-empty string")
        for key, width in self.widths.items():
            if _finite(width, f"width {key}") <= 0: raise RigError(f"width {key} must be positive")
        if _finite(self.head_radius, "head_radius") <= 0: raise RigError("head_radius must be positive")
        if self.expression not in EXPRESSIONS: raise RigError(f"unknown expression: {self.expression!r}")


EXPRESSIONS = ("neutral", "happy", "surprised", "thinking", "sad")


def _face(parts: list[dict[str, Any]], x: float, y: float, radius: float, design: "CharacterDesign") -> None:
    """Expression-specific eyes, brows and mouth (only used for outfit designs)."""
    expr, eye, mouth = design.expression, design.colors["eye"], design.colors["mouth"]
    eye_r = radius * (.13 if expr == "surprised" else .09)
    for name, dx in (("left_eye", -radius*.34), ("right_eye", radius*.34)):
        parts.append({"name": name, "kind": "circle", "center": [x+dx, y-radius*.05], "radius": eye_r, "color": eye})
        lift = {"surprised": .5, "thinking": .38 if dx > 0 else .28, "sad": .3}.get(expr, .32)
        tilt = {"sad": .08 if dx < 0 else -.08, "thinking": -.06 if dx > 0 else 0}.get(expr, 0)
        parts.append({"name": name.replace("eye", "brow"), "kind": "segment",
                      "from": [x+dx-radius*.17, y-radius*(lift+tilt)], "to": [x+dx+radius*.17, y-radius*(lift-tilt)],
                      "width": max(1, radius*.08), "color": design.colors["hair"]})
    my = y + radius*.42
    if expr == "happy":
        parts.append({"name": "mouth", "kind": "polygon", "points": [[x-radius*.34, my-radius*.06], [x+radius*.34, my-radius*.06],
                      [x+radius*.2, my+radius*.18], [x, my+radius*.24], [x-radius*.2, my+radius*.18]], "color": mouth})
    elif expr == "surprised":
        parts.append({"name": "mouth", "kind": "circle", "center": [x, my+radius*.05], "radius": radius*.13, "color": mouth})
    elif expr == "sad":
        parts.append({"name": "mouth", "kind": "polyline", "points": [[x-radius*.24, my+radius*.12], [x, my], [x+radius*.24, my+radius*.12]],
                      "width": max(1, radius*.08), "color": mouth})
    elif expr == "thinking":
        parts.append({"name": "mouth", "kind": "segment", "from": [x-radius*.05, my+radius*.06], "to": [x+radius*.28, my-radius*.02],
                      "width": max(1, radius*.08), "color": mouth})
    else:
        parts.append({"name": "mouth", "kind": "polyline", "points": [[x-radius*.22, my], [x, my+radius*.08], [x+radius*.22, my]],
                      "width": max(1, radius*.08), "color": mouth})


def _outfit_geometry(rig: "CharacterRig", design: "CharacterDesign") -> dict[str, Any]:
    """Clothed character: shoes, trousers, shirt with sleeves, hair styles, expressive face."""
    pose = rig.fk(); o = dict(design.outfit or {}); c = design.colors; w = design.widths
    shirt, pants, shoes = o.get("shirt", c["clothing"]), o.get("pants", "#3b4252"), o.get("shoes", "#2b2b2b")
    parts: list[dict[str, Any]] = []
    def p(n: str) -> list[float]: return list(pose[n][:2])
    def seg(name, a, b, width, color): parts.append({"name": name, "kind": "segment", "from": a, "to": b, "width": float(width), "color": color})
    def foot(side: str) -> list[float]:
        x, y, a = pose[f"{side}_ankle"]; r = math.radians(a); return [x + math.cos(r)*w["foot"]*1.6, y + math.sin(r)*w["foot"]*1.6]
    # Far side first (left = far), then torso, then near side for depth.
    for side, shade in (("left", .82), ("right", 1.0)):
        if side == "right":
            seg("torso", p("hip"), p("neck"), w["torso"], shirt)
            seg("belt", [p("hip")[0]-w["torso"]*.45, p("hip")[1]], [p("hip")[0]+w["torso"]*.45, p("hip")[1]], w["upper_leg"]*.5, o.get("belt", c["accent"]))
        seg(f"{side}_upper_leg", p(f"{side}_hip"), p(f"{side}_knee"), w["upper_leg"], _shade(pants, shade))
        seg(f"{side}_lower_leg", p(f"{side}_knee"), p(f"{side}_ankle"), w["lower_leg"], _shade(pants, shade))
        seg(f"{side}_foot", p(f"{side}_ankle"), foot(side), w["lower_leg"]*1.05, shoes)
        seg(f"{side}_upper_arm", p(f"{side}_shoulder"), p(f"{side}_elbow"), w["upper_arm"]*1.25, _shade(shirt, shade))
        seg(f"{side}_lower_arm", p(f"{side}_elbow"), p(f"{side}_wrist"), w["lower_arm"], c["skin"])
        x, y, _ = pose[f"{side}_wrist"]
        parts.append({"name": f"{side}_hand", "kind": "circle", "center": [x, y], "radius": w["hand"], "color": c["skin"]})
    x, y, _ = pose["head"]; r = float(design.head_radius)
    seg("neck_skin", p("neck"), [x, y + r*.6], w["lower_arm"]*1.2, c["skin"])
    if design.hair_style == "long":
        parts.append({"name": "hair_back", "kind": "polygon", "points": [[x-r*1.05, y-r*.2], [x-r*1.1, y+r*1.25], [x+r*1.1, y+r*1.25], [x+r*1.05, y-r*.2]], "color": c["hair"]})
    parts.append({"name": "head", "kind": "circle", "center": [x, y], "radius": r, "color": c["skin"]})
    if design.hair_style == "bun":
        parts.append({"name": "hair_bun", "kind": "circle", "center": [x, y-r*1.15], "radius": r*.45, "color": c["hair"]})
    if design.hair_style != "bald":
        parts.append({"name": "hair", "kind": "polygon", "points": [[x-r*1.02, y-r*.05], [x-r*.9, y-r*.7], [x-r*.4, y-r*1.05], [x+r*.3, y-r*1.08],
                      [x+r*.9, y-r*.72], [x+r*1.02, y-r*.05], [x+r*.7, y-r*.45], [x-r*.6, y-r*.5]], "color": c["hair"]})
    _face(parts, x, y, r, design)
    return {"character_id": design.character_id, "parts": parts}


def _shade(color: str, k: float) -> str:
    if k >= 1 or not isinstance(color, str) or len(color) < 7: return color
    return "#" + "".join(f"{max(0, min(255, int(int(color[i:i+2], 16)*k))):02X}" for i in (1, 3, 5))


def character_geometry(rig: CharacterRig, design: CharacterDesign) -> dict[str, Any]:
    """Build simple vector primitives from FK. Segments are endpoint pairs; consumers
    may render them as rounded strokes. All coordinates use rig's +Y-down space.
    Recognized joint names are head, neck, torso/hip, shoulder/elbow/wrist and
    hip/knee/ankle with optional left/right prefixes or suffixes.
    """
    pose = rig.fk()
    if design.outfit is not None and all(k in pose for k in ("hip", "neck", "head", "left_wrist", "right_wrist", "left_ankle", "right_ankle")):
        return _outfit_geometry(rig, design)
    parts: list[dict[str, Any]] = []
    def end(name: str) -> tuple[float, float]:
        x, y, angle = pose[name]
        radians = math.radians(angle)
        length = rig.joints[name].length
        return x + math.cos(radians) * length, y + math.sin(radians) * length
    def segment(name: str, start: str, finish: str, width_key: str, color: str) -> None:
        if start not in pose: return
        sx, sy = pose[start][:2]
        if finish in pose:
            ex, ey = pose[finish][:2]
        else:
            ex, ey = end(start)
        parts.append({"name": name, "kind": "segment", "from": [sx, sy], "to": [ex, ey],
                      "width": float(design.widths[width_key]), "color": design.colors[color]})
    # Torso is a centered capsule-like segment when both anchors are present.
    segment("torso", "neck", "hip", "torso", "clothing")
    for side in ("left", "right"):
        for upper, lower, wrist, label in ((f"{side}_shoulder", f"{side}_elbow", f"{side}_wrist", side),):
            segment(f"{label}_upper_arm", upper, lower, "upper_arm", "clothing")
            segment(f"{label}_lower_arm", lower, wrist, "lower_arm", "skin")
            if wrist in pose:
                x, y, _ = pose[wrist]; parts.append({"name": f"{label}_hand", "kind": "circle", "center": [x,y], "radius": design.widths["hand"], "color": design.colors["skin"]})
        segment(f"{side}_upper_leg", f"{side}_hip", f"{side}_knee", "upper_leg", "clothing")
        segment(f"{side}_lower_leg", f"{side}_knee", f"{side}_ankle", "lower_leg", "clothing")
        ankle = f"{side}_ankle"
        if ankle in pose:
            x,y,a=pose[ankle]; r=math.radians(a)
            parts.append({"name":f"{side}_foot","kind":"segment","from":[x,y],"to":[x+math.cos(r)*design.widths["foot"],y+math.sin(r)*design.widths["foot"]],"width":design.widths["lower_leg"],"color":design.colors["accent"]})
    head = "head" if "head" in pose else "neck" if "neck" in pose else None
    if head:
        x,y,_=pose[head]; radius=float(design.head_radius)
        parts.append({"name":"head","kind":"circle","center":[x,y],"radius":radius,"color":design.colors["skin"]})
        if "hair" in design.colors:
            parts.append({"name": "hair", "kind": "polygon",
                          "points": [[x-radius, y-radius*.15], [x-radius*.82, y-radius*.82],
                                     [x-radius*.25, y-radius*.62], [x+radius*.08, y-radius*1.05],
                                     [x+radius*.48, y-radius*.72], [x+radius*.92, y-radius*.18],
                                     [x+radius*.55, y-radius*.02]],
                          "color": design.colors["hair"]})
        for name, dx in (("left_eye", -radius*.32), ("right_eye", radius*.32)):
            parts.append({"name":name,"kind":"circle","center":[x+dx,y-radius*.08],"radius":max(1,radius*.07),"color":design.colors["eye"]})
        parts.append({"name":"mouth","kind":"segment","from":[x-radius*.2,y+radius*.34],"to":[x+radius*.2,y+radius*.34],"width":max(1,radius*.06),"color":design.colors["mouth"]})
    return {"character_id": design.character_id, "parts": parts}


def sample_animation_cycle(rig: CharacterRig, cycle: Mapping[str, Mapping[float, float]], samples: int = 16) -> list[dict[str, Any]]:
    """Sample a periodic angle cycle, returning FK poses without mutating the rig."""
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
        raise RigError("samples must be a positive integer")
    base = dict(rig.angles)
    tracks: dict[str, list[tuple[float, float]]] = {}
    for name, track in cycle.items():
        if name not in rig.joints: raise RigError(f"unknown cycle joint: {name}")
        if not isinstance(track, Mapping) or not track: raise RigError(f"cycle track {name} must be a non-empty mapping")
        keys = sorted((_finite(t, "cycle time"), _finite(a, "cycle angle")) for t, a in track.items())
        if any(t < 0 or t >= 1 for t, _ in keys): raise RigError("cycle times must be in [0, 1)")
        if len({t for t, _ in keys}) != len(keys): raise RigError(f"cycle track {name} has duplicate times")
        tracks[name] = keys
    result = []
    try:
        for i in range(samples):
            phase = i / samples
            for name, keys in tracks.items():
                before = [(t, a) for t, a in keys if t <= phase]
                after = [(t, a) for t, a in keys if t > phase]
                t0, a0 = before[-1] if before else (keys[-1][0] - 1, keys[-1][1])
                t1, a1 = after[0] if after else (keys[0][0] + 1, keys[0][1])
                rig.set_angle(name, a0 + (a1 - a0) * (phase - t0) / (t1 - t0))
            result.append({"phase": phase, "geometry_pose": rig.fk()})
    finally:
        rig.angles.clear()
        rig.angles.update(base)
    return result
