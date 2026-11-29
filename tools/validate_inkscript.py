"""Validate an INKScript scene file."""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from inkscript import InkScriptError, load


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", help="path to .ink scene")
    args = parser.parse_args()
    try:
        scene = load(args.scene)
    except (OSError, InkScriptError) as exc:
        parser.error(str(exc))
    print(f"valid INKScript Scene IR v{scene['version']}: {scene['name']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
