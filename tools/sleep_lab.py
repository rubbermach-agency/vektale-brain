"""SLEEP pipeline profiler for measured Scene IR validation and SVG rendering."""
from __future__ import annotations

import argparse
import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.validate_scene import validate_scene
from tools.vektale_export import render_svg
from vektale_renderer.renderer import clear_render_cache, render_frame, render_cache_info


def make_workload(items: int = 100) -> dict[str, Any]:
    """Build a deterministic, valid Scene IR scene with ``items`` rectangles."""
    if items < 0:
        raise ValueError("items must be non-negative")
    return {
        "format": "vektale-scene", "version": 1, "id": "sleep-workload", "name": "SLEEP workload",
        "canvas": {"width": 640, "height": 360, "fps": 30, "duration": 1},
        "layers": [{"id": "layer-0", "name": "Workload", "visible": True, "locked": False,
                    "objects": [{"id": f"rect-{i}", "type": "rect", "width": 12, "height": 12,
                                 "transform": {"x": i % 640, "y": (i * 7) % 360}, "fill": "#336699",
                                 "keyframes": []} for i in range(items)]}],
    }


def _resources() -> dict[str, Any]:
    """Read available OS counters. Missing facilities are omitted, never fabricated."""
    result: dict[str, Any] = {}
    try:
        import resource
        usage = resource.getrusage(resource.RUSAGE_SELF)
        result["user_cpu_seconds"] = usage.ru_utime
        result["system_cpu_seconds"] = usage.ru_stime
        result["max_rss_raw"] = usage.ru_maxrss
        result["max_rss_unit"] = "bytes" if sys.platform == "darwin" else "KiB"
    except (ImportError, AttributeError):
        pass
    try:
        import psutil
        result["rss_bytes_at_report"] = psutil.Process(os.getpid()).memory_info().rss
        result["rss_source"] = "psutil sample at report time"
    except ImportError:
        pass
    return result


def benchmark(iterations: int, items: int = 100) -> dict[str, Any]:
    if iterations <= 0:
        raise ValueError("iterations must be positive")
    scene = make_workload(items)
    started = time.perf_counter_ns()
    validate_scene(scene)
    validation_ns = time.perf_counter_ns() - started
    render_times: list[int] = []
    render_bytes = 0
    for index in range(iterations):
        t0 = time.perf_counter_ns()
        svg = render_svg(scene, index / scene["canvas"]["fps"])
        render_times.append(time.perf_counter_ns() - t0)
        render_bytes += len(svg)
    return {
        "benchmark": "sleep-scene-pipeline", "python": sys.version.split()[0], "platform": platform.platform(),
        "items": items, "iterations": iterations, "rendered_frames": iterations,
        "validation_ns": validation_ns, "render_total_ns": sum(render_times),
        "render_frame_ns": render_times,
        "render_frame_mean_ns": sum(render_times) / iterations,
        "rendered_svg_bytes": render_bytes,
        "resource_metrics": _resources(),
        "limitation": "Measures Scene IR validation and SVG rendering only; rasterization and encoding are not included.",
    }


def benchmark_cache_equivalence(iterations: int, items: int = 100) -> dict[str, Any]:
    """Compare cached and uncached SVG rendering, requiring exact byte equivalence."""
    if iterations <= 0:
        raise ValueError("iterations must be positive")
    scene = make_workload(items)
    uncached_ns: list[int] = []
    cached_ns: list[int] = []
    output_bytes = 0
    clear_render_cache()
    for index in range(iterations):
        frame_time = index / scene["canvas"]["fps"]
        started = time.perf_counter_ns()
        baseline = render_frame(scene, frame_time, use_cache=False).encode("utf-8")
        uncached_ns.append(time.perf_counter_ns() - started)
        started = time.perf_counter_ns()
        cached = render_frame(scene, frame_time, use_cache=True).encode("utf-8")
        cached_ns.append(time.perf_counter_ns() - started)
        if cached != baseline:
            raise AssertionError(f"cached SVG differs from uncached output at frame {index}")
        output_bytes += len(cached)
    return {
        "benchmark": "sleep-static-cache-equivalence", "items": items, "iterations": iterations,
        "equivalent": True, "rendered_svg_bytes": output_bytes,
        "uncached_frame_ns": uncached_ns, "cached_frame_ns": cached_ns,
        "uncached_mean_ns": sum(uncached_ns) / iterations,
        "cached_mean_ns": sum(cached_ns) / iterations,
        "cache": render_cache_info(),
    }

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=30, help="number of frames to render")
    parser.add_argument("--items", type=int, default=100)
    parser.add_argument("--cache-equivalence", action="store_true", help="benchmark cached/uncached SVG equivalence")
    args = parser.parse_args(argv)
    try:
        result = benchmark_cache_equivalence(args.iterations, args.items) if args.cache_equivalence else benchmark(args.iterations, args.items)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
