"""Import a curated set of 100 Tabler Icons (MIT) into assets/svg_library.

Usage: python tools/import_tabler_svgs.py <extracted @tabler/icons package dir>
Source artifact: https://registry.npmjs.org/@tabler/icons/-/icons-3.24.0.tgz
SHA-256 3124d357391c3d3ccf2127a5d872957fe8e48a367d74942226db325f0b930f52
"""
from __future__ import annotations

import hashlib
import json
import shutil
import sys
from pathlib import Path

VERSION = "3.24.0"
TARBALL_SHA256 = "3124d357391c3d3ccf2127a5d872957fe8e48a367d74942226db325f0b930f52"
SELECTED = """
leaf plant plant-2 tree trees seeding flower cactus mushroom apple
sun moon cloud cloud-rain cloud-storm snowflake wind droplet flame temperature
mountain wave-sine ripple planet world globe rocket satellite telescope comet
atom dna microscope flask test-pipe virus heart brain lungs bone
eye ear hand-stop user users man woman baby-carriage school book
pencil calculator math chart-bar chart-line chart-pie clock calendar hourglass bulb
battery bolt plug magnet engine settings tool hammer car bus
plane ship bike train truck home building building-factory road map
map-pin compass flag key lock shield coin cash shopping-cart gift
fish bug butterfly paw feather music camera phone message mail
""".split()
EXTRA_TAGS = {
    "leaf": ["photosynthesis", "chlorophyll", "nature"],
    "sun": ["light", "energy", "day", "solar"],
    "droplet": ["water", "rain", "liquid"],
    "atom": ["physics", "chemistry", "particle", "electron"],
    "flask": ["chemistry", "experiment", "lab"],
    "bulb": ["idea", "electricity", "light"],
    "bolt": ["electricity", "energy", "lightning"],
    "heart": ["love", "cardio", "blood"],
    "brain": ["mind", "think", "neuroscience"],
    "planet": ["space", "astronomy", "orbit"],
    "globe": ["earth", "geography"],
    "world": ["earth", "planet", "global"],
    "tree": ["forest", "wood", "nature"],
    "trees": ["forest", "woods"],
    "wave-sine": ["wave", "frequency", "oscillation", "sound"],
    "ripple": ["water", "lake", "wave"],
    "mountain": ["hill", "landscape", "peak"],
    "fish": ["ocean", "sea", "lake", "aquatic"],
    "cloud-rain": ["rain", "weather", "precipitation"],
    "flame": ["fire", "heat", "combustion"],
    "school": ["education", "learning", "student"],
    "coin": ["money", "economy", "currency"],
    "cash": ["money", "finance"],
}


def main(src: Path, root: Path) -> None:
    meta = json.loads((src / "icons.json").read_text(encoding="utf8"))
    out_dir = root / "assets" / "svg_library" / "tabler"
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy(src / "LICENSE", out_dir / "LICENSE")
    assert len(SELECTED) == len(set(SELECTED)) == 100, len(SELECTED)
    entries = []
    for name in SELECTED:
        data = (src / "icons" / "outline" / f"{name}.svg").read_bytes()
        (out_dir / f"{name}.svg").write_bytes(data)
        m = meta[name]
        tags = sorted({*name.split("-"), *map(str.lower, m.get("tags", [])), *EXTRA_TAGS.get(name, [])})
        entries.append({
            "id": f"tabler:{name}",
            "path": f"assets/svg_library/tabler/{name}.svg",
            "category": m.get("category", ""),
            "tags": tags,
            "sha256": hashlib.sha256(data).hexdigest(),
        })
    manifest = {
        "source": "Tabler Icons", "package": "@tabler/icons", "version": VERSION,
        "upstream": "https://github.com/tabler/tabler-icons",
        "artifact": f"https://registry.npmjs.org/@tabler/icons/-/icons-{VERSION}.tgz",
        "artifact_sha256": TARBALL_SHA256, "license": "MIT",
        "attribution": "Copyright (c) 2020-2024 Pawel Kuna. See assets/svg_library/tabler/LICENSE.",
        "style": "outline, 24x24 viewBox, stroke=currentColor",
        "assets": entries,
    }
    (root / "assets" / "svg_library" / "manifest.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf8")
    print(f"imported {len(entries)} assets")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(__file__).resolve().parents[1])
