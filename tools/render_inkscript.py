#!/usr/bin/env python3
"""Render local INKScript source to a single SVG frame without external services."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys
from typing import Any

from inkscript import InkScriptError, parse
from vektale_renderer import RenderError, render_frame


def render_inkscript(source: str, time: float = 0, background: str | None = None) -> str:
    """Parse and render INKScript text to SVG at ``time`` seconds."""
    scene: dict[str, Any] = parse(source)
    return render_frame(scene, time=time, background=background)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Local .ink INKScript file")
    parser.add_argument("output", type=Path, help="Output SVG file, or '-' for stdout")
    parser.add_argument("--time", type=float, default=0, help="Frame time in seconds (default: 0)")
    parser.add_argument("--background", help="Optional #RRGGBB or #RRGGBBAA canvas background")
    args = parser.parse_args(argv)
    try:
        svg = render_inkscript(args.source.read_text(encoding="utf-8"), args.time, args.background)
        if str(args.output) == "-":
            sys.stdout.write(svg + "\n")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(svg + "\n", encoding="utf-8")
    except (OSError, InkScriptError, RenderError, ValueError) as exc:
        print(f"INKScript render error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
