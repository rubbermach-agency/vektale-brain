"""Fetch the curated SVG asset library (one-off, network, sequential, bounded).

Source: Microsoft Fluent UI Emoji, MIT License,
https://github.com/microsoft/fluentui-emoji (Flat style).
Only individually listed files are fetched; no archives. Writes
assets/library/<category>/<id>.svg and assets/library/catalog.json.
Usage: python tools/fetch_asset_library.py [--offline-catalog]
"""
from __future__ import annotations

import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = ROOT / "assets" / "library"
BASE = "https://raw.githubusercontent.com/microsoft/fluentui-emoji/main/assets/"
PAGE = "https://github.com/microsoft/fluentui-emoji/tree/main/assets/"
LICENSE = "MIT"
ATTRIBUTION = "Fluent Emoji by Microsoft Corporation, MIT License (Copyright (c) Microsoft Corporation)"

# (id, Fluent folder name, category, synonyms, anchor, skin_tone_variant)
ASSETS: list[tuple[str, str, str, tuple[str, ...], str, bool]] = [
    # people
    ("person", "Person", "people", ("human", "individual", "someone", "adult"), "bottom", True),
    ("man", "Man", "people", ("male", "gentleman", "father"), "bottom", True),
    ("woman", "Woman", "people", ("female", "lady", "mother"), "bottom", True),
    ("child", "Child", "people", ("kid", "children", "youngster"), "bottom", True),
    ("baby", "Baby", "people", ("infant", "newborn", "toddler"), "bottom", True),
    ("older_person", "Older person", "people", ("elder", "elderly", "grandparent", "senior"), "bottom", True),
    ("student", "Student", "people", ("pupil", "learner", "graduate"), "bottom", True),
    ("teacher", "Teacher", "people", ("professor", "educator", "instructor"), "bottom", True),
    ("scientist", "Scientist", "people", ("researcher", "chemist", "lab worker"), "bottom", True),
    ("health_worker", "Health worker", "people", ("doctor", "nurse", "physician", "medic"), "bottom", True),
    ("farmer", "Farmer", "people", ("gardener", "agriculture worker"), "bottom", True),
    ("technologist", "Technologist", "people", ("programmer", "developer", "coder", "engineer"), "bottom", True),
    ("astronaut", "Astronaut", "people", ("cosmonaut", "spaceman", "space traveler"), "bottom", True),
    ("cook", "Cook", "people", ("chef",), "bottom", True),
    ("person_walking", "Person walking", "people", ("walker", "pedestrian", "traveler", "hiker"), "bottom", True),
    ("person_running", "Person running", "people", ("runner", "jogger", "athlete"), "bottom", True),
    # nature / plants
    ("deciduous_tree", "Deciduous tree", "plants", ("tree", "trees", "oak", "forest"), "bottom", False),
    ("evergreen_tree", "Evergreen tree", "plants", ("pine", "pine tree", "fir", "conifer", "christmas tree"), "bottom", False),
    ("palm_tree", "Palm tree", "plants", ("palm", "tropical tree", "coconut tree", "palm tree"), "bottom", False),
    ("cactus", "Cactus", "plants", ("succulent", "desert plant"), "bottom", False),
    ("seedling", "Seedling", "plants", ("sprout", "plant", "plants", "sapling", "young plant"), "bottom", False),
    ("herb", "Herb", "plants", ("herbs", "greenery"), "bottom", False),
    ("leaf_fluttering", "Leaf fluttering in wind", "plants", ("leaf", "leaves", "foliage"), "center", False),
    ("fallen_leaf", "Fallen leaf", "plants", ("autumn leaf", "dry leaf"), "center", False),
    ("sunflower", "Sunflower", "plants", ("flower", "flowers", "bloom"), "bottom", False),
    ("tulip", "Tulip", "plants", ("blossom",), "bottom", False),
    ("rose", "Rose", "plants", ("roses",), "bottom", False),
    ("mushroom", "Mushroom", "plants", ("fungus", "fungi", "toadstool"), "bottom", False),
    ("potted_plant", "Potted plant", "plants", ("houseplant", "pot plant"), "bottom", False),
    ("mountain", "Mountain", "nature", ("mountains", "peak", "hill", "hills"), "bottom", False),
    ("volcano", "Volcano", "nature", ("eruption", "lava"), "bottom", False),
    ("rock", "Rock", "nature", ("stone", "boulder", "rocks"), "bottom", False),
    ("desert", "Desert", "nature", ("dunes", "sand dunes"), "bottom", False),
    ("globe", "Globe showing americas", "nature", ("earth", "world", "planet earth", "globe"), "center", False),
    # animals
    ("dog", "Dog", "animals", ("puppy", "dogs", "hound"), "bottom", False),
    ("cat", "Cat", "animals", ("kitten", "cats", "kitty"), "bottom", False),
    ("bird", "Bird", "animals", ("birds",), "center", False),
    ("fish", "Fish", "animals", ("fishes",), "center", False),
    ("horse", "Horse", "animals", ("pony", "stallion"), "bottom", False),
    ("cow", "Cow", "animals", ("cattle", "cows"), "bottom", False),
    ("elephant", "Elephant", "animals", ("elephants",), "bottom", False),
    ("butterfly", "Butterfly", "animals", ("butterflies", "insect"), "center", False),
    ("honeybee", "Honeybee", "animals", ("bee", "bees", "pollinator"), "center", False),
    ("turtle", "Turtle", "animals", ("tortoise",), "bottom", False),
    ("whale", "Spouting whale", "animals", ("whale", "whales"), "center", False),
    ("owl", "Owl", "animals", ("owls",), "bottom", False),
    ("lion", "Lion", "animals", ("lions",), "center", False),
    ("frog", "Frog", "animals", ("toad", "frogs"), "center", False),
    ("ant", "Ant", "animals", ("ants",), "center", False),
    ("rabbit", "Rabbit face", "animals", ("bunny", "hare"), "center", False),
    ("penguin", "Penguin", "animals", ("penguins",), "bottom", False),
    ("snail", "Snail", "animals", ("slug",), "bottom", False),
    ("microbe", "Microbe", "animals", ("bacteria", "germ", "virus", "microorganism", "cell"), "center", False),
    # water / weather
    ("droplet", "Droplet", "water", ("water", "drop", "droplet", "droplets", "raindrop", "water drop", "evaporation", "evaporate", "evaporates", "evaporating"), "center", False),
    ("water_wave", "Water wave", "water", ("wave", "waves", "ocean", "sea", "surf", "tide", "lake", "lakes", "pond", "river"), "center", False),
    ("sun", "Sun", "weather", ("sunlight", "sunshine", "daylight", "solar"), "center", False),
    ("cloud", "Cloud", "weather", ("clouds", "overcast", "condensation", "condense", "condenses", "condensing", "vapor", "vapour", "water vapor", "water vapour"), "center", False),
    ("rain_cloud", "Cloud with rain", "weather", ("rain", "rains", "rainfall", "raining", "precipitation", "shower", "rain falls"), "center", False),
    ("snow_cloud", "Cloud with snow", "weather", ("snowfall", "snowing"), "center", False),
    ("lightning_cloud", "Cloud with lightning", "weather", ("thunderstorm", "storm", "thunder"), "center", False),
    ("high_voltage", "High voltage", "weather", ("lightning", "electricity", "lightning bolt", "voltage"), "center", False),
    ("snowflake", "Snowflake", "weather", ("snow", "ice crystal", "frost"), "center", False),
    ("tornado", "Tornado", "weather", ("twister", "cyclone"), "center", False),
    ("rainbow", "Rainbow", "weather", ("rainbows",), "center", False),
    ("umbrella", "Umbrella", "weather", ("parasol",), "center", False),
    ("fire", "Fire", "weather", ("flame", "flames", "blaze", "heat"), "bottom", False),
    ("thermometer", "Thermometer", "science", ("temperature",), "center", False),
    # buildings
    ("house", "House", "buildings", ("home", "dwelling", "cottage"), "bottom", False),
    ("office_building", "Office building", "buildings", ("office", "skyscraper", "tower block"), "bottom", False),
    ("factory", "Factory", "buildings", ("plant building", "industry", "manufacturing"), "bottom", False),
    ("school", "School", "buildings", ("schoolhouse",), "bottom", False),
    ("hospital", "Hospital", "buildings", ("clinic",), "bottom", False),
    ("classical_building", "Classical building", "buildings", ("museum", "bank", "government building"), "bottom", False),
    ("castle", "Castle", "buildings", ("fortress",), "bottom", False),
    ("tent", "Tent", "buildings", ("camping",), "bottom", False),
    # furniture
    ("chair", "Chair", "furniture", ("seat", "stool"), "bottom", False),
    ("bed", "Bed", "furniture", ("beds",), "bottom", False),
    ("couch", "Couch and lamp", "furniture", ("sofa", "couch", "lamp"), "bottom", False),
    ("door", "Door", "furniture", ("doorway",), "bottom", False),
    ("window", "Window", "furniture", ("windows",), "center", False),
    # vehicles
    ("car", "Automobile", "vehicles", ("automobile", "cars", "vehicle"), "bottom", False),
    ("bus", "Bus", "vehicles", ("coach",), "bottom", False),
    ("bicycle", "Bicycle", "vehicles", ("bike", "push bike"), "bottom", False),
    ("airplane", "Airplane", "vehicles", ("plane", "aircraft", "jet"), "center", False),
    ("rocket", "Rocket", "space", ("spaceship", "spacecraft", "launch"), "center", False),
    ("train", "Locomotive", "vehicles", ("locomotive", "railway", "steam train"), "bottom", False),
    ("sailboat", "Sailboat", "vehicles", ("boat", "ship", "yacht"), "bottom", False),
    ("tractor", "Tractor", "vehicles", ("farm vehicle",), "bottom", False),
    # science
    ("microscope", "Microscope", "science", ("magnifier",), "bottom", False),
    ("telescope", "Telescope", "science", ("observatory",), "bottom", False),
    ("test_tube", "Test tube", "science", ("vial", "sample"), "center", False),
    ("petri_dish", "Petri dish", "science", ("culture dish",), "center", False),
    ("dna", "Dna", "science", ("gene", "genes", "genetics", "double helix", "chromosome"), "center", False),
    ("magnet", "Magnet", "science", ("magnetism", "magnetic"), "center", False),
    ("alembic", "Alembic", "science", ("flask", "beaker", "chemistry", "distillation"), "center", False),
    ("atom", "Atom symbol", "science", ("atoms", "nucleus", "electron", "physics"), "center", False),
    ("balance_scale", "Balance scale", "science", ("scale", "scales", "weighing"), "center", False),
    # tech
    ("laptop", "Laptop", "tech", ("notebook computer", "computer", "computers"), "bottom", False),
    ("desktop_computer", "Desktop computer", "tech", ("pc", "monitor", "workstation"), "bottom", False),
    ("mobile_phone", "Mobile phone", "tech", ("phone", "smartphone", "cellphone"), "center", False),
    ("robot", "Robot", "tech", ("robots", "android", "ai"), "center", False),
    ("battery", "Battery", "tech", ("batteries", "power cell"), "center", False),
    ("light_bulb", "Light bulb", "tech", ("bulb", "lamp bulb", "idea"), "center", False),
    ("satellite_antenna", "Satellite antenna", "tech", ("antenna", "dish", "radio"), "bottom", False),
    ("gear", "Gear", "tech", ("gears", "cog", "machine", "mechanism"), "center", False),
    # space
    ("ringed_planet", "Ringed planet", "space", ("planet", "planets", "saturn"), "center", False),
    ("satellite", "Satellite", "space", ("spacecraft satellite", "orbiter"), "center", False),
    ("full_moon", "Full moon", "space", ("moon", "lunar"), "center", False),
    ("crescent_moon", "Crescent moon", "space", ("crescent", "night"), "center", False),
    ("star", "Star", "space", ("stars",), "center", False),
    ("comet", "Comet", "space", ("meteor", "asteroid"), "center", False),
    ("milky_way", "Milky way", "space", ("galaxy", "night sky"), "center", False),
    # everyday objects
    ("book", "Green book", "objects", ("books", "textbook"), "center", False),
    ("pencil", "Pencil", "objects", ("pencils",), "center", False),
    ("clock", "Alarm clock", "objects", ("clock", "time", "alarm"), "center", False),
    ("key", "Key", "objects", ("keys",), "center", False),
    ("backpack", "Backpack", "objects", ("bag", "rucksack", "schoolbag"), "bottom", False),
    ("package", "Package", "objects", ("box", "parcel", "container"), "center", False),
    ("apple", "Red apple", "objects", ("apple", "fruit"), "center", False),
    ("bread", "Bread", "objects", ("loaf",), "center", False),
    ("cup", "Hot beverage", "objects", ("coffee", "tea", "mug", "cup"), "center", False),
    ("money_bag", "Money bag", "objects", ("money", "cash", "coins"), "center", False),
    ("hammer", "Hammer", "objects", ("tool", "tools"), "center", False),
    ("scissors", "Scissors", "objects", ("shears",), "center", False),
    ("magnifying_glass", "Magnifying glass tilted left", "objects", ("magnifying glass", "search", "lens"), "center", False),
    ("map", "World map", "objects", ("map", "atlas"), "center", False),
    ("compass", "Compass", "objects", ("navigation",), "center", False),
    ("lantern", "Diya lamp", "objects", ("oil lamp", "lantern"), "center", False),
]


def _file_name(folder: str, skin: bool) -> str:
    stem = folder.lower().replace(" ", "_").replace("-", "_")
    stem = re.sub(r"[^a-z0-9_]", "", stem)
    if skin:
        return f"{folder}/Default/Flat/{stem}_flat_default.svg"
    return f"{folder}/Flat/{stem}_flat.svg"


def _dims(svg: str) -> tuple[float, float]:
    m = re.search(r'viewBox="([-\d.]+)[ ,]+([-\d.]+)[ ,]+([\d.]+)[ ,]+([\d.]+)"', svg)
    return (float(m.group(3)), float(m.group(4))) if m else (32.0, 32.0)


def main(argv: list[str]) -> int:
    offline = "--offline-catalog" in argv
    catalog = []
    missing = []
    for ident, folder, category, synonyms, anchor, skin in ASSETS:
        rel = _file_name(folder, skin)
        url = BASE + urllib.parse.quote(rel)
        dest = LIB / category / f"{ident}.svg"
        if not dest.exists() and not offline:
            try:
                with urllib.request.urlopen(url, timeout=20) as resp:
                    data = resp.read(200_000)
                if not data.lstrip().startswith(b"<svg"):
                    raise ValueError("not svg")
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                time.sleep(0.05)
            except Exception as exc:  # report, never substitute
                missing.append(f"{ident}: {folder} ({exc})")
                continue
        if not dest.exists():
            missing.append(f"{ident}: not on disk")
            continue
        width, height = _dims(dest.read_text(encoding="utf-8"))
        catalog.append({
            "id": ident, "path": f"{category}/{ident}.svg", "name": folder,
            "categories": [category], "synonyms": list(synonyms),
            "source_url": PAGE + urllib.parse.quote(rel.rsplit("/", 1)[0]),
            "download_url": url, "license": LICENSE, "attribution": ATTRIBUTION,
            "dimensions": {"width": width, "height": height}, "anchor": anchor,
            "style": "fluent-flat",
            "transformations": ["none (byte-identical upstream file); flattened to polylines at load time"],
        })
    LIB.mkdir(parents=True, exist_ok=True)
    (LIB / "catalog.json").write_text(json.dumps({
        "version": 1, "source": "https://github.com/microsoft/fluentui-emoji",
        "license": LICENSE, "attribution": ATTRIBUTION, "assets": catalog}, indent=1) + "\n", encoding="utf-8")
    print(f"catalog: {len(catalog)} assets")
    for line in missing:
        print("MISSING", line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
