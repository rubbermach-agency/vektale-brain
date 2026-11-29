"""Articulated, clothed characters directed across prompt beats.

Builds a humanoid :class:`~vektale.character.CharacterRig`, a design seeded from
the character's name (stable identity across beats and runs), and joint-angle
keyframes for walk / turn / point / reach / hold poses. Output is a Scene IR
character definition plus one ``instance`` object, rendered by the existing
procedural-rig path in ``vektale_renderer``.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Any, Mapping, Sequence

from vektale.character import CharacterRig

ACTIONS = ("walk", "turn", "point", "reach", "hold")

SKIN = ("#F1C7A5", "#E0A97E", "#C68A5E", "#9C6644", "#7A4B2F", "#F5D5BC")
SHIRTS = ("#E4572E", "#2E86AB", "#7B9E47", "#9B5DE5", "#F2A541", "#17BEBB", "#D1495B")
PANTS = ("#2F3E46", "#3D405B", "#5C4033", "#264653", "#4A4E69")
HAIR = ("#2B1D14", "#4E342E", "#8D5524", "#D9A441", "#1C1C1C", "#A0522D")
HAIR_STYLES = ("short", "long", "bun", "short", "bald")

# Local joint angles (degrees, +Y down). Shoulder 90 = arm hanging down,
# 0 = pointing forward (+x). Positive knee bends the shin backward.
POSES: dict[str, dict[str, float]] = {
    "rest": {"left_shoulder": 95, "right_shoulder": 85, "left_elbow": -8, "right_elbow": -8,
             "left_hip": 92, "right_hip": 88, "left_knee": 0, "right_knee": 0, "neck": 0, "head": 0},
    "point": {"right_shoulder": -5, "right_elbow": -4, "left_shoulder": 100, "left_elbow": -15, "head": -4},
    "reach": {"right_shoulder": -55, "right_elbow": -12, "left_shoulder": -40, "left_elbow": -20, "head": -12,
              "left_knee": 4, "right_knee": 4},
    "hold": {"right_shoulder": 70, "right_elbow": -78, "left_shoulder": 75, "left_elbow": -72, "head": 6},
}
WALK = [  # one stride: (phase, overrides)
    (0.00, {"left_hip": 65, "right_hip": 115, "left_knee": 5, "right_knee": 30, "left_shoulder": 115, "right_shoulder": 65}),
    (0.25, {"left_hip": 90, "right_hip": 90, "left_knee": 0, "right_knee": 45, "left_shoulder": 90, "right_shoulder": 90}),
    (0.50, {"left_hip": 115, "right_hip": 65, "left_knee": 30, "right_knee": 5, "left_shoulder": 65, "right_shoulder": 115}),
    (0.75, {"left_hip": 90, "right_hip": 90, "left_knee": 45, "right_knee": 0, "left_shoulder": 90, "right_shoulder": 90}),
]
_VERBS = (("walk", r"walk|move|go|travel|journey|step|arriv|enter|run"), ("point", r"point|show|look|see|notice|observe|explain"),
          ("reach", r"reach|grab|pick|touch|climb|lift|raise"), ("hold", r"hold|carry|bring|give|offer|keep|use"),
          ("turn", r"turn|face|return|back"))
_EXPR = (("surprised", r"wow|amazing|surpris|sudden|discover|incredible"), ("thinking", r"\bwhy\b|\bhow\b|think|wonder|question|idea"),
         ("sad", r"sad|lost|loss|die|dying|drought"), ("happy", r"happy|fun|grow|enjoy|success|bright|help"))


def humanoid_rig() -> CharacterRig:
    j = lambda name, parent, x, y, length, angle, lo=-180, hi=180: {  # noqa: E731
        "name": name, "parent": parent, "x": x, "y": y, "length": length, "angle": angle, "min_angle": lo, "max_angle": hi}
    return CharacterRig.from_dict({"joints": [
        j("hip", None, 0, 0, 0, 0),
        j("neck", "hip", 0, -46, 0, 0, -30, 30),
        j("head", "neck", 0, -15, 0, 0, -30, 30),
        j("left_shoulder", "neck", -2, 3, 20, 95), j("left_elbow", "left_shoulder", 20, 0, 18, -8, -150, 10), j("left_wrist", "left_elbow", 18, 0, 0, 0),
        j("right_shoulder", "neck", 2, 3, 20, 85), j("right_elbow", "right_shoulder", 20, 0, 18, -8, -150, 10), j("right_wrist", "right_elbow", 18, 0, 0, 0),
        j("left_hip", "hip", -3, 0, 24, 92), j("left_knee", "left_hip", 24, 0, 24, 0, 0, 120), j("left_ankle", "left_knee", 24, 0, 0, -90, -180, 180),
        j("right_hip", "hip", 3, 0, 24, 88), j("right_knee", "right_hip", 24, 0, 24, 0, 0, 120), j("right_ankle", "right_knee", 24, 0, 0, -90, -180, 180),
    ]})


def design_for(name: str) -> dict[str, Any]:
    """Deterministic visual identity from a name (same name -> same character)."""
    h = hashlib.sha256(name.strip().lower().encode()).digest()
    pick = lambda seq, i: seq[h[i] % len(seq)]  # noqa: E731
    return {
        "colors": {"skin": pick(SKIN, 0), "clothing": pick(SHIRTS, 1), "accent": "#F4D35E", "hair": pick(HAIR, 3),
                   "eye": "#1E1E24", "mouth": "#8E3B46"},
        "widths": {"head": 18, "torso": 19 + h[5] % 5, "upper_arm": 6, "lower_arm": 4.5, "upper_leg": 8, "lower_leg": 7, "hand": 3.6, "foot": 5},
        "head_radius": 11 + h[6] % 2,
        "outfit": {"shirt": pick(SHIRTS, 1), "pants": pick(PANTS, 2), "shoes": "#2A2A2A", "belt": "#F4D35E"},
        "hair_style": pick(HAIR_STYLES, 4),
        "keepColors": True,
    }


def character_name(prompt: str | None) -> str | None:
    """Name explicitly given in the prompt ("named Ada", "called Kofi"), else None."""
    if not prompt:
        return None
    m = re.search(r"\b(?:named|called)\s+([A-Za-z][a-zA-Z'-]{1,20})", prompt, re.IGNORECASE)
    if not m:
        # A proper-name subject is explicit identity, not a random palette seed.
        m = re.search(r"\b([A-Z][a-zA-Z'-]{1,20})\s+(?:walks?|runs?|opens?|closes?|enters?|picks?|holds?|reaches?|turns?|explores?|finds?|touches?|carries|bumps?)\b", prompt)
    if not m:
        m = re.search(r"\b([A-Z][a-zA-Z'-]{1,20})\s+(?:is\s+)?(?:a|an),?\s+(?:(?:young|little|brave|curious)\s+)*(?:girl|boy|woman|man|child|person|explorer)\b", prompt)
    if m and m.group(1).casefold() not in {"she", "he", "they", "it", "the", "this", "that", "someone"}:
        return m.group(1)
    return None


def classify(text: str, table: Sequence[tuple[str, str]], default: str) -> str:
    low = text.lower()
    for label, pattern in table:
        if re.search(pattern, low):
            return label
    return default


def direct(beats: Sequence[Mapping[str, Any]], duration: float, *, name: str, x_range: tuple[float, float] = (420, 860),
           ground_y: float = 615, scale: float = 1.45,
           targets: Mapping[str, Mapping[str, Any]] | None = None) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Return ``(definition, instance, beat_actions)`` without inference.

    Optional ``targets`` maps reusable object IDs to world-space hand anchors
    ``{x, y}``. Beats can reference an ID using ``target`` or its literal name.
    Events live in each action's ``events`` and definition metadata. ``ground_y``
    remains the legacy hip baseline, the contact plane is 48 * scale below it.
    """
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        raise ValueError("duration must be finite and positive")
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("scale must be finite and positive")
    name = name.strip()
    if not name:
        raise ValueError("name must not be empty")
    targets = targets or {}
    rig = humanoid_rig()
    ident = "character-" + re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    tracks: dict[str, list[dict[str, Any]]] = {k: [] for k in rig.joints}
    inst_frames: list[dict[str, Any]] = []
    expressions: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    current = dict(rig.angles)
    x, facing = x_range[0], 1.0

    def key(t: float, pose: Mapping[str, float], easing: str = "easeInOut") -> None:
        for joint, angle in pose.items():
            tracks[joint].append({"time": round(min(duration, max(0.0, t)), 3), "property": "angle", "value": round(angle, 2), "easing": easing})
            current[joint] = angle

    def root(t: float, easing: str = "easeInOut", **values: float) -> None:
        for prop, value in values.items():
            inst_frames.append({"time": round(min(duration, max(0.0, t)), 3), "property": prop, "value": round(value, 2), "easing": easing})

    key(0.0, POSES["rest"]); root(0.0, x=x, y=ground_y, scaleX=scale * facing)
    n = max(1, len(beats))
    span = duration / n
    for i, beat in enumerate(beats):
        text = f"{beat.get('label', '')} {beat.get('narration', '')}"
        start, end = i * span, min(duration, (i + 1) * span)
        default = ("walk", "point", "hold", "reach")[i % 4]
        action = classify(text, _VERBS, default)
        interaction = classify(text, (("door", r"\b(?:open|opens|close|closes)\b.*\bdoor\b"),
                                     ("collision", r"\b(?:bump|bumps|collide|collides|hit|hits)\b"),
                                     ("contact", r"\b(?:touch|touches|pick|picks|grab|grabs|press|presses)\b")), "")
        if interaction:
            action = "reach"
        target_id = beat.get("target")
        if not target_id:
            target_id = next((k for k in targets if re.search(r"\b" + re.escape(k) + r"\b", text, re.I)), None)
        target_data = targets.get(target_id, {}) if target_id else {}
        events: list[dict[str, Any]] = []
        expression = classify(text, _EXPR, ("happy", "neutral", "thinking")[i % 3])
        expressions.append({"time": round(start, 3), "expression": expression})
        t = start
        # Only locomotion and explicit target approaches travel. A gesture never
        # causes an unrelated shuttle across the scene.
        target_x = float(target_data.get("x", x))
        approach_facing = 1.0 if target_x >= x else -1.0
        target = target_x - approach_facing * 28 * scale if target_data else (x_range[1] if x < (x_range[0] + x_range[1]) / 2 else x_range[0])
        moving = action == "walk" or bool(target_data and abs(target - x) > 2)
        walk_time = min(span * (0.7 if action == "walk" else 0.4), 2.4) if moving else 0.0
        if walk_time and (target - x) * facing < 0:  # turn to face the direction of travel
            facing = -facing
            turn_time = min(0.3, span * 0.1)
            root(t, scaleX=-scale * facing); root(t + turn_time, scaleX=scale * facing)
            t += turn_time
        steps = max(1, int(walk_time / 0.5))
        root(t, x=x)
        origin_x = x
        for s in range(steps * 4 + 1) if walk_time else ():
            phase_t = t + walk_time * s / (steps * 4)
            pose = {**POSES["rest"], **WALK[s % 4][1]}
            key(phase_t, pose, "linear")
            for joint, angle in pose.items():
                rig.set_angle(joint, angle)
            ankles = rig.fk()
            planted = max(("left_ankle", "right_ankle"), key=lambda joint: ankles[joint][1])
            hip_y = ground_y + scale * (48 - ankles[planted][1])
            root(phase_t, x=origin_x + (target - origin_x) * s / (steps * 4), y=hip_y, easing="linear")
            if s % 2 == 0 and s < steps * 4:
                px = origin_x + (target - origin_x) * s / (steps * 4)
                events.append({"time": round(phase_t, 3), "kind": "footstep", "character": ident,
                               "foot": planted.split("_")[0], "target": "ground", "material": beat.get("material", "ground"),
                               "position": [round(px + facing * scale * ankles[planted][0], 2), round(ground_y + 48 * scale, 2)]})
        if walk_time:
            x = target
        t += walk_time
        root(t, x=x, y=ground_y)
        settle = min(0.25, span * 0.05)
        key(t + settle, POSES["rest"])
        t += settle
        if action == "turn":
            facing = -facing
            turn_time = min(0.35, span * 0.1)
            root(t, scaleX=-scale * facing); root(t + turn_time, scaleX=scale * facing)
            t += turn_time
            gesture = "point"
        else:
            gesture = action if action in POSES else "point"
        gesture_pose = {**POSES["rest"], **POSES[gesture]}
        if target_data and gesture in ("reach", "point"):
            for joint, angle in gesture_pose.items():
                rig.set_angle(joint, angle)
            local_target = ((float(target_data["x"]) - x) / (scale * facing),
                            (float(target_data.get("y", ground_y - 40 * scale)) - ground_y) / scale)
            rig.solve_two_bone_ik("right_shoulder", "right_elbow", "right_wrist", local_target, bend=-1)
            gesture_pose.update({j: rig.angles[j] for j in ("right_shoulder", "right_elbow")})
        if t < end:
            arrive = min(end, t + min(0.45, (end - t) * 0.35))
            key(arrive, gesture_pose)
            hold_until = max(arrive, end - min(0.35, span * 0.1))
            key(hold_until, gesture_pose)
            if i < n - 1:
                key(min(end, hold_until + 0.3), POSES["rest"])
            pose_window = (round(arrive, 3), round(hold_until, 3))
            if interaction:
                events.append({"time": round(arrive, 3), "kind": interaction, "character": ident,
                               "target": target_id or ("door" if interaction == "door" else "object"),
                               "phase": "close" if re.search(r"\bcloses?\b", text, re.I) else "open" if interaction == "door" else "begin",
                               "position": [float(target_data.get("x", x + facing * 28 * scale)),
                                            float(target_data.get("y", ground_y - 40 * scale))]})
        else:
            pose_window = (round(t, 3), round(t, 3))
        actions.append({"beat": i, "action": action, "gesture": gesture, "expression": expression,
                        "start": round(start, 3), "end": round(end, 3), "pose": list(pose_window),
                        "target": target_id, "events": events})
    definition = rig.to_definition(ident, name=name, states={"actions": list(ACTIONS)})
    for joint in definition["root"]["joints"]:
        track = sorted(tracks[joint["name"]], key=lambda f: f["time"])
        if track:
            # One key per joint/time, latest pose wins at segment boundaries.
            joint["keyframes"] = list({f["time"]: f for f in track}.values())
    definition["metadata"]["events"] = sorted([event for action in actions for event in action["events"]], key=lambda e: e["time"])
    design = design_for(name)
    design["expressions"] = expressions
    design["holdWindows"] = [{"start": a["pose"][0], "end": a["pose"][1]} for a in actions if a["gesture"] == "hold" and a["pose"][1] > a["pose"][0]]
    definition["root"]["design"] = design
    inst_frames = sorted({(f["time"], f["property"]): f for f in inst_frames}.values(), key=lambda f: (f["time"], f["property"]))
    instance = {"id": f"{ident}-instance", "type": "instance", "ref": ident,
                "transform": {"x": x_range[0], "y": ground_y, "scaleX": scale, "scaleY": scale},
                "composeKeyframes": True, "keyframes": inst_frames}
    return definition, instance, actions
