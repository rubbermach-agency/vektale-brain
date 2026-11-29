#!/usr/bin/env python3
"""Experimental surface-cache benchmark, deliberately not enabled in production.

Uses the identical full rendered SVG, partitions only top-level layer groups,
caches byte-identical stationary groups as RGBA surfaces, and composites in painter
order. Moving parallax layers are never reused, even when their objects are static.
"""
from __future__ import annotations
import argparse
import hashlib
import io
import json
import math
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.vektale_export import render_svg


class SurfaceCache:
    """Conservative prototype for canonical renderer SVGs without filters/styles.

    Static status is established from exact SVG equality across every frame in the
    requested window, not endpoint sampling. This includes effective camera and
    parallax transforms, procedural instances, and object keyframes. Runs of
    dynamic groups stay together to minimize full-canvas rasterization overhead.
    """
    def __init__(self, svgs: list[str]):
        from PIL import Image
        import resvg_py
        self.Image = Image
        self.resvg = resvg_py
        parsed = [self.split(svg) for svg in svgs]
        self.head, self.prefix, _, self.suffix = parsed[0]
        if any((h, p, s) != (self.head, self.prefix, self.suffix) for h, p, _, s in parsed):
            raise ValueError("varying background/overlays are unsupported by this prototype")
        groups = [x[2] for x in parsed]
        if any(len(g) != len(groups[0]) for g in groups):
            raise ValueError("varying layer count")
        self.static = [all(g[i] == groups[0][i] for g in groups) for i in range(len(groups[0]))]
        self.runs = []
        for i, static in enumerate(self.static):
            if self.runs and self.runs[-1][0] == static:
                self.runs[-1][1].append(i)
            else:
                self.runs.append((static, [i]))
        self.surfaces = {}
        for r, (static, indices) in enumerate(self.runs):
            if static:
                self.surfaces[r] = self.raster(''.join(groups[0][i] for i in indices))
        # Background remains at the bottom, independent of intervening title layers.
        self.background = self.raster(self.prefix)
        self.frames = groups

    @staticmethod
    def split(svg):
        if '<filter' in svg or '<defs' in svg:
            raise ValueError("filter/style isolation is not proven safe")
        matches = list(re.finditer(r'\n<g [^\n]*>.*?\n</g>', svg, re.S))
        if not matches:
            raise ValueError("no canonical top-level layer groups")
        head_end = svg.index('>') + 1
        return (svg[:head_end], svg[head_end:matches[0].start()],
                [m.group() for m in matches], svg[matches[-1].end():svg.rindex('</svg>')])

    def raster(self, body):
        png = self.resvg.svg_to_bytes(svg_string=self.head + body + '</svg>')
        return self.Image.open(io.BytesIO(png)).convert('RGBA')

    def render(self, index):
        image = self.background.copy()
        for r, (static, indices) in enumerate(self.runs):
            surface = self.surfaces[r] if static else self.raster(''.join(self.frames[index][i] for i in indices))
            image.alpha_composite(surface)
        if self.suffix.strip():
            image.alpha_composite(self.raster(self.suffix))
        out = io.BytesIO()
        image.save(out, format='PNG')
        return out.getvalue()


def main():
    import numpy as np
    from PIL import Image
    import resvg_py
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scene', type=Path, default=ROOT / 'outputs/generations/mission03-information-technology-final/scene-ir.json')
    parser.add_argument('--report', type=Path, default=ROOT / 'outputs/reports/mission06-raster-cache.json')
    args = parser.parse_args()
    scene = json.loads(args.scene.read_text(encoding='utf-8'))
    indices = list(range(120, 168))
    svgs = [render_svg(scene, i / 24).decode('utf-8') for i in indices]
    baseline, cached = [], []
    started = time.perf_counter()
    for svg in svgs:
        baseline.append(resvg_py.svg_to_bytes(svg_string=svg))
    baseline_seconds = time.perf_counter() - started
    started = time.perf_counter()
    cache = SurfaceCache(svgs)
    setup_seconds = time.perf_counter() - started
    started = time.perf_counter()
    for i in range(len(indices)):
        cached.append(cache.render(i))
    render_seconds = time.perf_counter() - started
    max_diff, squared_error, samples = 0, 0.0, 0
    for a, b in zip(baseline, cached):
        x = np.asarray(Image.open(io.BytesIO(a)).convert('RGBA')).astype(np.int16)
        y = np.asarray(Image.open(io.BytesIO(b)).convert('RGBA')).astype(np.int16)
        delta = x - y
        max_diff = max(max_diff, int(np.abs(delta).max()))
        squared_error += float(np.square(delta.astype(np.float64)).sum())
        samples += delta.size
    mse = squared_error / samples
    psnr = 10 * math.log10(255 ** 2 / mse) if mse else None
    total_cached = setup_seconds + render_seconds
    speedup = baseline_seconds / total_cached
    keep = speedup > 1.1 and max_diff <= 2
    report = {'scene': str(args.scene), 'scene_file_sha256': hashlib.sha256(args.scene.read_bytes()).hexdigest(),
              'canvas': scene['canvas'], 'frame_window': {'first': 120, 'last': 167, 'count': 48},
              'workers': 1, 'rasterizer': 'resvg_py', 'compositor': 'Pillow alpha_composite RGBA',
              'baseline_seconds': baseline_seconds, 'cached_setup_seconds': setup_seconds,
              'cached_render_seconds': render_seconds, 'cached_total_seconds': total_cached,
              'speedup': speedup, 'max_channel_diff': max_diff, 'mse_rgba': mse, 'psnr_db': psnr,
              'static_layer_ids': [l['id'] for l, static in zip(scene['layers'], cache.static) if static],
              'layer_runs': [{'static': static, 'indices': ids} for static, ids in cache.runs],
              'kept_in_exporter': keep,
              'decision': 'Accept only if >10% faster and max channel diff <=2. Otherwise retain baseline exporter.',
              'notes': ['Every frame retains moving camera/parallax. No synthetic scene edits.',
                        'Setup, PNG decoding, RGBA compositing, and PNG encoding included in cached timing.',
                        'Both paths use identical full SVG source and resvg defaults.',
                        'Production exporter unchanged pending a measured win.']}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))

if __name__ == '__main__':
    main()
