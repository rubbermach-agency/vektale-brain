"""Create an editable Mission 02 World Engine + articulated-rig scene."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from vektale.character import CharacterRig
from vektale.world import generate_environment


def build_scene(family: str = "urban", duration: float = 15.0) -> dict:
    env = generate_environment(family, seed=31, parameters={"density": 0.7})["scene"]
    env["version"] = 2
    env["id"] = f"mission02-{family}-character"
    env["name"] = f"Mission 02: articulated character in {family} world"
    env["canvas"]["duration"] = duration
    # Convert environmental layers into explicit v2 depth/parallax layers.
    for layer in env["layers"]:
        layer["locked"] = False

    rig = CharacterRig.from_dict({"joints": [
        {"name": "neck", "x": 0, "y": 0},
        {"name": "hip", "parent": "neck", "y": 48},
        {"name": "head", "parent": "neck", "y": -28},
        {"name": "left_shoulder", "parent": "neck", "x": -22, "y": 8},
        {"name": "left_elbow", "parent": "left_shoulder", "x": -25, "length": 25},
        {"name": "left_wrist", "parent": "left_elbow", "x": -23, "length": 23},
        {"name": "right_shoulder", "parent": "neck", "x": 22, "y": 8},
        {"name": "right_elbow", "parent": "right_shoulder", "x": 25, "length": 25},
        {"name": "right_wrist", "parent": "right_elbow", "x": 23, "length": 23},
        {"name": "left_hip", "parent": "hip", "x": -12},
        {"name": "left_knee", "parent": "left_hip", "y": 34, "length": 34},
        {"name": "left_ankle", "parent": "left_knee", "y": 34, "length": 34},
        {"name": "right_hip", "parent": "hip", "x": 12},
        {"name": "right_knee", "parent": "right_hip", "y": 34, "length": 34},
        {"name": "right_ankle", "parent": "right_knee", "y": 34, "length": 34},
    ]})
    hero = rig.to_definition("traveler", name="Traveler")
    hero["root"]["design"] = {
        "colors": {"skin": "#F1BD91", "clothing": "#D45C9F", "accent": "#F5BF4F",
                   "hair": "#302238", "eye": "#17152A", "mouth": "#883C55"},
        "widths": {"head": 18, "torso": 24, "upper_arm": 9, "lower_arm": 7,
                   "upper_leg": 10, "lower_leg": 8, "hand": 5, "foot": 8},
        "head_radius": 15,
    }
    # Walk-cycle keyframes are declarative data, independently sampled each frame.
    for joint in hero["root"]["joints"]:
        name = joint["name"]
        if name not in {"left_hip", "right_hip", "left_shoulder", "right_shoulder"}:
            continue
        phase = 0 if name in {"left_hip", "right_shoulder"} else 0.5
        amplitude = 23 if "hip" in name else 15
        center = 42 if name == "left_shoulder" else -42 if name == "right_shoulder" else 0
        joint["keyframes"] = [
            {"time": round(t, 4), "property": "angle",
             "value": round(center + amplitude * math.sin(2 * math.pi * (t / 2 + phase)), 4),
             "easing": "linear"}
            for t in [i * 0.5 for i in range(int(duration * 2) + 1)]
        ]
    env["definitions"] = {"characters": [hero], "environments": []}
    env["camera"] = {
        "transform": {"x": 640, "y": 500, "zoom": 1.0},
        "target": "traveler-instance",
        "offset": {"x": 0, "y": 0},
        "keyframes": [
            {"time": 0, "property": "zoom", "value": 1.0},
            {"time": duration, "property": "zoom", "value": 1.08, "easing": "easeInOut"},
        ],
    }
    env["layers"].append({
        "id": "character", "name": "Character", "visible": True, "locked": False,
        "depth": 3, "parallax": 1.0,
        "objects": [{
            "id": "traveler-instance", "type": "instance", "ref": "traveler",
            "transform": {"x": 260, "y": 500},
            "keyframes": [
                {"time": 0, "property": "x", "value": 260},
                {"time": duration, "property": "x", "value": 1020, "easing": "easeInOut"},
            ],
        }],
    })
    env["styles"] = []
    return env


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--family", choices=("urban", "interior", "nature", "science_tech", "abstract_cosmic"), default="urban")
    parser.add_argument("--duration", type=float, default=15.0)
    parser.add_argument("--output", type=Path, default=Path("examples/mission02-walk.json"))
    args = parser.parse_args()
    if not 0.25 <= args.duration <= 60:
        parser.error("duration must be in [0.25, 60]")
    scene = build_scene(args.family, args.duration)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(scene, indent=2) + "\n", encoding="utf-8")
    print(args.output.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
