#!/usr/bin/env python3
"""Export VEKTALE Scene IR v1 to SVG/PNG frames and optionally MP4.

SVG generation uses only the Python standard library. PNG and MP4 encoding use a
local FFmpeg executable (no network, API, or Python media package required).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.validate_scene import validate_scene
from vektale.process_monitor import ProcessTreeSampler

MAX_DIMENSION = 4096
MAX_FRAMES = 3600
MAX_TOTAL_PIXELS = 1_000_000_000
MAX_OBJECTS = 1000
CHECKPOINT_VERSION = 2
JOB_STATES = ("rendering", "encoding", "complete", "failed")


def _atomic_write(path: Path, data: bytes) -> None:
    """Durably replace a file in the same directory so a crash leaves old or new data."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(50):
            try:
                os.replace(temp, path)
                break
            except PermissionError:
                # Windows refuses to replace a file another process has open (e.g. a monitor reading it).
                if attempt == 49:
                    raise
                time.sleep(0.02)
        try:
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            pass  # Directory fsync is not available on every platform (notably Windows).
    finally:
        temp.unlink(missing_ok=True)


def _file_identity(path: Path | None) -> dict[str, Any] | None:
    if path is None:
        return None
    path = Path(path).resolve()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"sha256": digest.hexdigest(), "size": path.stat().st_size, "name": path.name}


def _scene_sha256(scene: dict[str, Any]) -> str:
    encoded = json.dumps(scene, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _checkpoint_inputs(scene: dict[str, Any], audio: Path | None, plan: Path | None,
                       narration: Path | None) -> dict[str, Any]:
    """Hashes of every generation artifact the frames/encode depend on."""
    return {"scene_ir_sha256": _scene_sha256(scene), "audio": _file_identity(audio),
            "plan": _file_identity(plan), "narration": _file_identity(narration)}


def _checkpoint_fingerprint(scene: dict[str, Any], fps: int, duration: float, style: str | None,
                            audio: Path | None, frame_count: int,
                            inputs: dict[str, Any] | None = None) -> str:
    inputs = inputs or _checkpoint_inputs(scene, audio, None, None)
    audio_identity = inputs["audio"]
    if audio_identity is not None:
        audio_identity = {"sha256": audio_identity["sha256"], "size": audio_identity["size"]}
    payload = {"plan": (inputs.get("plan") or {}).get("sha256"),
               "narration": (inputs.get("narration") or {}).get("sha256"),
               "checkpoint_version": CHECKPOINT_VERSION, "renderer_version": 1,
               "scene": scene, "fps": fps, "duration": duration, "style": style,
               "frame_count": frame_count, "raster_format": "png",
               "video_codec": "libx264", "pixel_format": "yuv420p",
               "audio_codec": "aac" if audio is not None else None,
               "audio_bitrate": "128k" if audio is not None else None,
               "audio": audio_identity}
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                         allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _png_is_valid(path: Path) -> bool:
    try:
        with path.open("rb") as stream:
            header = stream.read(24)
        return (len(header) == 24 and header[:8] == b"\x89PNG\r\n\x1a\n" and
                header[12:16] == b"IHDR" and int.from_bytes(header[16:20], "big") > 0 and
                int.from_bytes(header[20:24], "big") > 0 and path.stat().st_size >= 33)
    except OSError:
        return False


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _write_manifest(checkpoint: Path, manifest: dict[str, Any]) -> None:
    manifest["job"]["updated_at"] = _now()
    _atomic_write(checkpoint / "manifest.json",
                  (json.dumps(manifest, sort_keys=True, indent=2) + "\n").encode())


def _set_job_state(checkpoint: Path, manifest: dict[str, Any], state: str, **extra: Any) -> None:
    assert state in JOB_STATES
    manifest["job"]["state"] = state
    manifest["job"].update(extra)
    _write_manifest(checkpoint, manifest)


def _load_checkpoint(checkpoint: Path, fingerprint: str, frame_count: int,
                     inputs: dict[str, Any] | None = None) -> dict[str, Any]:
    manifest_path = checkpoint / "manifest.json"
    if not manifest_path.exists():
        if any(checkpoint.iterdir()):
            raise ValueError(f"checkpoint directory is non-empty but has no manifest: {checkpoint}")
        manifest = {"version": CHECKPOINT_VERSION, "fingerprint": fingerprint, "frame_count": frame_count,
                    "inputs": inputs or {}, "completed": {},
                    "job": {"state": "rendering", "created_at": _now(), "attempts": []}}
        _write_manifest(checkpoint, manifest)
        return manifest
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"invalid checkpoint manifest: {exc}") from exc
    if (not isinstance(manifest, dict) or manifest.get("version") != CHECKPOINT_VERSION or
            manifest.get("fingerprint") != fingerprint or manifest.get("frame_count") != frame_count or
            not isinstance(manifest.get("completed"), dict) or not isinstance(manifest.get("job"), dict)):
        raise ValueError("checkpoint does not match scene/export settings or has an unsupported version")
    if inputs and manifest.get("inputs") != inputs:
        raise ValueError("checkpoint input hashes (plan/scene-ir/narration/audio) do not match")
    completed = manifest["completed"]
    for key, entry in completed.items():
        if (not key.isdigit() or str(int(key)) != key or not 0 <= int(key) < frame_count or
                not isinstance(entry, dict)):
            raise ValueError("checkpoint manifest contains an invalid frame entry")
        frame = checkpoint / f"frame-{int(key):06d}.png"
        if not _png_is_valid(frame):
            raise ValueError(f"checkpoint frame {int(key)} is missing or corrupt")
        if entry.get("size") != frame.stat().st_size or entry.get("sha256") != hashlib.sha256(frame.read_bytes()).hexdigest():
            raise ValueError(f"checkpoint frame {int(key)} does not match its manifest")
    return manifest


def _record_checkpoint_frame(checkpoint: Path, manifest: dict[str, Any], index: int, png_path: Path) -> None:
    final = checkpoint / f"frame-{index:06d}.png"
    data = png_path.read_bytes()
    if not _png_is_valid(png_path):
        raise RuntimeError(f"rasterizer produced an invalid PNG for frame {index}")
    _atomic_write(final, data)
    manifest["completed"][str(index)] = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    attempt = manifest["job"]["attempts"][-1]
    attempt["rendered_frames"] += 1
    _write_manifest(checkpoint, manifest)


def _validate_export_request(scene: dict[str, Any]) -> None:
    """Validate IR and cap frame work before allocating/rendering temporary output."""
    validate_scene(scene)
    canvas = scene["canvas"]
    width, height = canvas["width"], canvas["height"]
    if canvas["duration"] > MAX_FRAMES / canvas["fps"]:
        raise ValueError(f"animation exceeds {MAX_FRAMES} frames")
    frames = math.ceil(canvas["fps"] * canvas["duration"])
    objects = [obj for layer in scene["layers"] for obj in layer["objects"]]
    if width > MAX_DIMENSION or height > MAX_DIMENSION:
        raise ValueError(f"canvas dimensions exceed {MAX_DIMENSION} per side")
    if frames > MAX_FRAMES:
        raise ValueError(f"animation exceeds {MAX_FRAMES} frames")
    if width * height * frames > MAX_TOTAL_PIXELS:
        raise ValueError(f"render workload exceeds {MAX_TOTAL_PIXELS} total pixels")
    if len(objects) > MAX_OBJECTS:
        raise ValueError(f"scene exceeds {MAX_OBJECTS} objects")


def render_svg(scene: dict[str, Any], time_seconds: float, style: str | None = None) -> bytes:
    """Render through VEKTALE's renderer so SVG semantics stay canonical."""
    from vektale_renderer.renderer import render_frame
    return render_frame(scene, time_seconds, style=style).encode("utf-8")


def _ffmpeg(executable: str | None) -> str:
    found = executable or shutil.which("ffmpeg")
    if not found:
        raise RuntimeError("FFmpeg not found. Install it or use --format svg.")
    return found


def _rasterize(svg_path: Path, png_path: Path, ffmpeg: str) -> None:
    """Rasterize SVG using an optional native converter or the pinned resvg binding."""
    for name, args in (("rsvg-convert", ["-o", str(png_path), str(svg_path)]),
                       ("magick", [str(svg_path), str(png_path)])):
        tool = shutil.which(name)
        if tool:
            subprocess.run([tool, *args], check=True)
            return
    try:
        import resvg_py
        png_path.write_bytes(resvg_py.svg_to_bytes(svg_string=svg_path.read_text(encoding="utf-8")))
        return
    except ImportError:
        pass
    try:
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(svg_path), "-frames:v", "1", str(png_path)], check=True)
        return
    except subprocess.CalledProcessError as exc:
        raise RuntimeError("PNG/MP4 export requires resvg_py (recommended), rsvg-convert, ImageMagick, or FFmpeg built with SVG input support") from exc


def _export_scene_impl(scene: dict[str, Any], output: Path, fmt: str = "mp4", ffmpeg: str | None = None,
                       audio: Path | None = None, profile: dict[str, Any] | None = None,
                       sample_process_tree: bool = False, style: str | None = None,
                       checkpoint_dir: Path | None = None, plan: Path | None = None,
                       narration: Path | None = None) -> list[Path]:
    """Write output and optionally populate ``profile`` with measured pipeline metrics."""
    total_start = time.perf_counter_ns()
    metrics: dict[str, Any] = {"format": fmt, "stages": {}, "frames": []}
    metrics["process_tree_sampling"] = {"available": False, "reason": "not requested"}
    def mark(stage: str, started: int) -> None:
        metrics["stages"][stage] = time.perf_counter_ns() - started
    stage_start = time.perf_counter_ns()
    _validate_export_request(scene)
    mark("validation_ns", stage_start)
    canvas = scene["canvas"]
    fps, duration = int(canvas["fps"]), float(canvas["duration"])
    count = math.ceil(fps * duration)
    if fmt not in {"svg", "png", "mp4"}:
        raise ValueError("format must be svg, png, or mp4")
    if audio is not None and (fmt != "mp4" or not Path(audio).is_file()):
        raise ValueError("audio must be an existing local WAV file and format must be mp4")
    if checkpoint_dir is not None and fmt != "mp4":
        raise ValueError("--checkpoint-dir is supported only for MP4 frame rendering")

    if fmt == "mp4":
        exe = _ffmpeg(ffmpeg)
        output.parent.mkdir(parents=True, exist_ok=True)
        if checkpoint_dir is not None:
            checkpoint_dir = Path(checkpoint_dir).resolve()
            checkpoint_dir.mkdir(parents=True, exist_ok=True)
            inputs = _checkpoint_inputs(scene, audio, plan, narration)
            fingerprint = _checkpoint_fingerprint(scene, fps, duration, style, audio, count, inputs)
            manifest = _load_checkpoint(checkpoint_dir, fingerprint, count, inputs)
            reused = len(manifest["completed"])
            manifest["job"]["attempts"].append({"started_at": _now(), "pid": os.getpid(),
                                                "reused_frames": reused, "rendered_frames": 0})
            _set_job_state(checkpoint_dir, manifest, "rendering")
            metrics["checkpoint"] = {"directory": str(checkpoint_dir), "reused_frames": reused,
                                     "attempt": len(manifest["job"]["attempts"])}
            print(f"checkpoint: attempt {len(manifest['job']['attempts'])}, reusing {reused}/{count} frames",
                  file=sys.stderr, flush=True)
        else:
            manifest = None
        with tempfile.TemporaryDirectory(prefix="vektale-frames-") as tmp:
            # With a checkpoint every frame is durably stored there, so encode straight from it.
            pattern = (checkpoint_dir if manifest is not None else Path(tmp)) / "frame-%06d.png"
            try:
                return_value = _render_and_encode(scene, output, style, exe, audio, fps, duration, count, tmp,
                                                  pattern, checkpoint_dir, manifest, metrics, mark)
            except BaseException as exc:
                if manifest is not None:
                    # KeyboardInterrupt/kill -9 cannot always reach here; resume ignores stale states anyway.
                    _set_job_state(checkpoint_dir, manifest, "failed", error=f"{type(exc).__name__}: {exc}"[:500])
                raise
        metrics["output_bytes"] = output.stat().st_size
        metrics["output_count"] = 1
        metrics["elapsed_ns"] = time.perf_counter_ns() - total_start
        if profile is not None:
            profile.clear(); profile.update(metrics)
        return return_value
    return _export_frames(scene, output, fmt, ffmpeg, style, count, fps, metrics, total_start, profile)


def _render_and_encode(scene, output, style, exe, audio, fps, duration, count, tmp, pattern,
                       checkpoint_dir, manifest, metrics, mark) -> list[Path]:
    for i in range(count):
        frame_start = time.perf_counter_ns()
        svg_path = Path(tmp) / f"frame-{i:06d}.svg"
        png_path = Path(tmp) / f"frame-{i:06d}.png"
        saved_frame = checkpoint_dir / f"frame-{i:06d}.png" if checkpoint_dir is not None else None
        if manifest is not None and str(i) in manifest["completed"]:
            png_path = saved_frame
            svg_ns = 0
            raster_ns = 0
            svg_bytes = 0
        else:
            render_start = time.perf_counter_ns()
            svg_path.write_bytes(render_svg(scene, i / fps, style))
            svg_ns = time.perf_counter_ns() - render_start
            raster_start = time.perf_counter_ns()
            _rasterize(svg_path, png_path, exe)
            raster_ns = time.perf_counter_ns() - raster_start
            svg_bytes = svg_path.stat().st_size
            if manifest is not None:
                _record_checkpoint_frame(checkpoint_dir, manifest, i, png_path)
                png_path.unlink(missing_ok=True)
                png_path = saved_frame
            svg_path.unlink(missing_ok=True)
        metrics["frames"].append({"index": i, "svg_render_ns": svg_ns,
                                  "rasterize_ns": raster_ns,
                                  "svg_bytes": svg_bytes, "raster_bytes": png_path.stat().st_size,
                                  "elapsed_ns": time.perf_counter_ns() - frame_start})
    command = [exe, "-hide_banner", "-loglevel", "error", "-y", "-framerate", str(fps), "-start_number", "0", "-i", str(pattern)]
    if audio is not None:
        command.extend(["-i", str(Path(audio).resolve()), "-map", "0:v:0", "-map", "1:a:0"])
    command.extend(["-frames:v", str(count), "-t", str(duration), "-vf", "format=yuv420p", "-c:v", "libx264", "-movflags", "+faststart"])
    if audio is not None:
        command.extend(["-c:a", "aac", "-b:a", "128k"])
    command.append(str(output))
    if manifest is not None:
        metrics["checkpoint"]["rendered_frames"] = manifest["job"]["attempts"][-1]["rendered_frames"]
        _set_job_state(checkpoint_dir, manifest, "encoding")
    # Encode to a sibling temp file so a kill during encoding never leaves a truncated output.
    partial = output.with_name(f".{output.stem}.partial{output.suffix}")
    command[-1] = str(partial)
    encode_start = time.perf_counter_ns()
    try:
        subprocess.run(command, check=True)
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)
    mark("encode_ns", encode_start)
    if manifest is not None:
        _set_job_state(checkpoint_dir, manifest, "complete", output=str(Path(output).resolve()),
                       output_identity=_file_identity(output), error=None)
    return [output]


def _export_frames(scene, output, fmt, ffmpeg, style, count, fps, metrics, total_start, profile) -> list[Path]:
    output.mkdir(parents=True, exist_ok=True)
    paths = []
    for i in range(count):
        frame_start = time.perf_counter_ns()
        suffix = "svg" if fmt == "svg" else "png"
        path = output / f"frame-{i:06d}.{suffix}"
        render_start = time.perf_counter_ns()
        svg = render_svg(scene, i / fps, style)
        svg_ns = time.perf_counter_ns() - render_start
        if fmt == "svg":
            path.write_bytes(svg)
            raster_ns = 0
        else:
            exe = _ffmpeg(ffmpeg)
            temp_svg = output / f".{path.stem}.svg"
            temp_svg.write_bytes(svg)
            try:
                raster_start = time.perf_counter_ns()
                _rasterize(temp_svg, path, exe)
                raster_ns = time.perf_counter_ns() - raster_start
            finally:
                temp_svg.unlink(missing_ok=True)
        paths.append(path)
        metrics["frames"].append({"index": i, "svg_render_ns": svg_ns, "rasterize_ns": raster_ns,
                                  "svg_bytes": len(svg), "output_bytes": path.stat().st_size,
                                  "elapsed_ns": time.perf_counter_ns() - frame_start})
    metrics["output_bytes"] = sum(path.stat().st_size for path in paths)
    metrics["output_count"] = len(paths)
    metrics["elapsed_ns"] = time.perf_counter_ns() - total_start
    if profile is not None:
        profile.clear(); profile.update(metrics)
    return paths

def export_scene(scene: dict[str, Any], output: Path, fmt: str = "mp4", ffmpeg: str | None = None,
                 audio: Path | None = None, profile: dict[str, Any] | None = None,
                 sample_process_tree: bool = False, style: str | None = None,
                 checkpoint_dir: Path | None = None, plan: Path | None = None,
                 narration: Path | None = None) -> list[Path]:
    """Export media, optionally sampling the whole exporter + child-process lifetime."""
    sampler = ProcessTreeSampler() if sample_process_tree and fmt == "mp4" else None
    if sampler is not None:
        sampler.start()
    try:
        return _export_scene_impl(scene, output, fmt, ffmpeg, audio, profile,
                                  sample_process_tree=False, style=style, checkpoint_dir=checkpoint_dir,
                                  plan=plan, narration=narration)
    finally:
        if sampler is not None:
            result = sampler.stop()
            if profile is not None:
                profile["process_tree_sampling"] = result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scene", type=Path, help="Scene IR v1 or v2 JSON")
    parser.add_argument("output", type=Path, help="MP4 path or frame output directory")
    parser.add_argument("--format", choices=("mp4", "png", "svg"), default="mp4")
    parser.add_argument("--ffmpeg", help="FFmpeg executable path (default: PATH lookup)")
    parser.add_argument("--audio", type=Path, help="Optional local WAV track to mux into MP4")
    parser.add_argument("--checkpoint-dir", type=Path,
                        help="Opt-in durable MP4 rendered-frame checkpoint directory for resuming interrupted exports")
    parser.add_argument("--plan", type=Path, help="plan.json whose hash is pinned in the checkpoint")
    parser.add_argument("--narration", type=Path, help="narration text whose hash is pinned in the checkpoint")
    parser.add_argument("--profile-json", type=Path, help="Write measured pipeline metrics as JSON")
    parser.add_argument("--sample-process-tree", action="store_true",
                        help="Sample exporter and descendant CPU/RSS (requires optional psutil)")
    parser.add_argument("--style", choices=("cinematic-comic", "clean-educational", "atmospheric-cinematic"),
                        help="apply a built-in VEKTALE style profile")
    args = parser.parse_args(argv)
    try:
        scene = json.loads(args.scene.read_text(encoding="utf-8"))
        if scene.get("format") != "vektale-scene" or scene.get("version") not in (1, 2):
            raise ValueError("expected vektale-scene version 1 or 2")
        profile: dict[str, Any] = {}
        paths = export_scene(scene, args.output, args.format, args.ffmpeg, args.audio,
                             profile if args.profile_json else None, args.sample_process_tree, args.style,
                             args.checkpoint_dir, args.plan, args.narration)
        if args.profile_json:
            args.profile_json.write_text(json.dumps(profile, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            print(json.dumps(profile, sort_keys=True))
        else:
            print(f"Exported {len(paths)} {args.format.upper()} output(s): {args.output}")
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError, RuntimeError) as exc:
        print(f"export failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
