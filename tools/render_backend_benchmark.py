"""Controlled cached/uncached Scene IR rendering and rasterization benchmark.

This is a local microbenchmark, not an end-to-end AI generation benchmark. It uses
identical Scene IR, frame times and resvg_py for both runs, and fails if SVG or PNG
bytes differ. No frames are retained after each frame comparison.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import sys
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.sleep_lab import make_workload
from tools.validate_scene import validate_scene
from vektale_renderer.renderer import clear_render_cache, render_cache_info, render_frame


def _run(scene: dict[str, Any], frames: int, cached: bool, rasterizer: Any) -> dict[str, Any]:
    fps = float(scene["canvas"]["fps"])
    duration = float(scene["canvas"]["duration"])
    render_times: list[int] = []
    raster_times: list[int] = []
    svg_digests: list[str] = []
    png_digests: list[str] = []
    svg_total = 0
    png_total = 0
    total_start = time.perf_counter_ns()
    for index in range(frames):
        frame_time = (index / fps) % duration if duration > 0 else 0
        started = time.perf_counter_ns()
        svg = render_frame(scene, frame_time, use_cache=cached).encode("utf-8")
        render_times.append(time.perf_counter_ns() - started)
        started = time.perf_counter_ns()
        png = rasterizer.svg_to_bytes(svg_string=svg.decode("utf-8"))
        raster_times.append(time.perf_counter_ns() - started)
        svg_digests.append(hashlib.sha256(svg).hexdigest())
        png_digests.append(hashlib.sha256(png).hexdigest())
        svg_total += len(svg)
        png_total += len(png)
    return {
        "cache_enabled": cached,
        "total_ns": time.perf_counter_ns() - total_start,
        "svg_render_ns": render_times,
        "rasterize_ns": raster_times,
        "svg_render_mean_ns": statistics.fmean(render_times),
        "rasterize_mean_ns": statistics.fmean(raster_times),
        "svg_bytes": svg_total,
        "png_bytes": png_total,
        "svg_sha256": svg_digests,
        "png_sha256": png_digests,
        "cache": render_cache_info(),
    }


def benchmark(scene: dict[str, Any], frames: int) -> dict[str, Any]:
    if isinstance(frames, bool) or not isinstance(frames, int) or not 1 <= frames <= 120:
        raise ValueError("frames must be an integer between 1 and 120")
    validate_scene(scene)
    try:
        import resvg_py
    except ImportError as exc:
        raise RuntimeError("controlled raster benchmark requires installed resvg_py") from exc
    clear_render_cache()
    uncached = _run(scene, frames, False, resvg_py)
    clear_render_cache()
    cached = _run(scene, frames, True, resvg_py)
    svg_equal = uncached["svg_sha256"] == cached["svg_sha256"]
    png_equal = uncached["png_sha256"] == cached["png_sha256"]
    if not svg_equal or not png_equal:
        raise AssertionError("cached and uncached rendering differ at one or more frames")
    return {
        "benchmark": "vektale-render-and-raster-cache-equivalence",
        "scope": "Scene IR validation, Python SVG construction and resvg_py rasterization; excludes inference, audio and encoding",
        "machine": {"platform": platform.platform(), "python": sys.version.split()[0],
                    "logical_cpu_count": __import__("os").cpu_count()},
        "scene": {"id": scene.get("id"), "canvas": scene["canvas"],
                  "object_count": sum(len(layer.get("objects", [])) for layer in scene["layers"])},
        "frames": frames,
        "exact_svg_equivalence": svg_equal,
        "exact_png_equivalence": png_equal,
        "uncached": uncached,
        "cached": cached,
        "speedup_svg_only": uncached["svg_render_mean_ns"] / cached["svg_render_mean_ns"] if cached["svg_render_mean_ns"] else None,
        "speedup_total_render_and_raster": uncached["total_ns"] / cached["total_ns"] if cached["total_ns"] else None,
        "note": "Single short local run; timing is sensitive to system load and order, not a release performance guarantee.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", nargs="?", type=Path, help="Scene IR JSON, otherwise use the deterministic 100-object workload")
    parser.add_argument("--frames", type=int, default=12)
    parser.add_argument("--json", type=Path, help="optional JSON report destination")
    args = parser.parse_args(argv)
    try:
        scene = json.loads(args.scene.read_text(encoding="utf-8")) if args.scene else make_workload(100)
        result = benchmark(scene, args.frames)
    except (OSError, json.JSONDecodeError, ValueError, RuntimeError, AssertionError) as exc:
        parser.error(str(exc))
    output = json.dumps(result, indent=2, sort_keys=True)
    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(output + "\n", encoding="utf-8")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
