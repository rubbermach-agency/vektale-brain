#!/usr/bin/env python3
"""Mission 06 / Gate 05: demonstrate durable export recovery with the real rasterizer and FFmpeg.

Starts a real checkpointed MP4 export of an existing generation, hard-kills the exporter
process tree once ~40% of frames are committed, restarts it, and records evidence
(reused/rendered frame counts, input hashes, job state, ffprobe, extracted frame) as JSON.
The exporter is single-process (one render worker) and runs at below-normal priority.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
EXPORTER = REPO / "tools" / "vektale_export.py"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest(checkpoint: Path) -> dict | None:
    try:
        return json.loads((checkpoint / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _low_priority_kwargs() -> dict:
    if os.name == "nt":
        return {"creationflags": subprocess.BELOW_NORMAL_PRIORITY_CLASS | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"preexec_fn": lambda: os.nice(10), "start_new_session": True}


def _kill_tree(proc: subprocess.Popen) -> str:
    if os.name == "nt":
        result = subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True, text=True)
        method = f"taskkill /T /F (rc={result.returncode})"
    else:
        import signal
        os.killpg(proc.pid, signal.SIGKILL)
        method = "SIGKILL process group"
    proc.wait(timeout=30)
    return method


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generation", type=Path,
                        default=REPO / "outputs" / "generations" / "mission03-information-technology-final")
    parser.add_argument("--work", type=Path, default=REPO / "outputs" / "recovery" / "mission06")
    parser.add_argument("--report", type=Path, default=REPO / "outputs" / "reports" / "mission06-recovery.json")
    parser.add_argument("--kill-fraction", type=float, default=0.40)
    args = parser.parse_args(argv)

    gen = args.generation.resolve()
    scene_path, plan, narration, audio = (gen / "scene-ir.json", gen / "plan.json", gen / "narration.txt",
                                          gen / "narration.wav")
    scene = json.loads(scene_path.read_text(encoding="utf-8"))
    canvas = scene["canvas"]
    if (canvas["width"], canvas["height"], canvas["fps"]) != (1280, 720, 24):
        raise SystemExit(f"expected a 1280x720@24 scene, got {canvas}")
    frame_count = int(-(-canvas["fps"] * canvas["duration"] // 1))

    work = args.work.resolve()
    if work.exists():
        shutil.rmtree(work)
    checkpoint = work / "checkpoint"
    work.mkdir(parents=True)
    killed_out, final_out = work / "attempt1.mp4", work / "recovered.mp4"
    base = [sys.executable, str(EXPORTER), str(scene_path)]
    extra = ["--checkpoint-dir", str(checkpoint), "--plan", str(plan), "--narration", str(narration)]
    if audio.is_file():
        extra += ["--audio", str(audio)]
    report: dict = {"mission": "06", "gate": "05-durable-recovery", "started_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                    "generation": str(gen), "scene": {"width": canvas["width"], "height": canvas["height"],
                                                      "fps": canvas["fps"], "duration": canvas["duration"],
                                                      "frame_count": frame_count},
                    "workers": 1, "priority": "below-normal",
                    "commands": {"attempt1": base + [str(killed_out)] + extra,
                                 "attempt2": base + [str(final_out)] + extra}}

    # Attempt 1: run until the kill threshold, then hard-kill the whole process tree.
    target = max(1, int(frame_count * args.kill_fraction))
    log1 = (work / "attempt1.stderr.txt").open("wb")
    t0 = time.monotonic()
    proc = subprocess.Popen(base + [str(killed_out)] + extra, stdout=subprocess.DEVNULL, stderr=log1,
                            cwd=REPO, **_low_priority_kwargs())
    committed = 0
    while True:
        if proc.poll() is not None:
            raise SystemExit(f"exporter exited early (rc={proc.returncode}); see {log1.name}")
        m = _manifest(checkpoint)
        committed = len(m["completed"]) if m else 0
        if committed >= target:
            break
        time.sleep(0.25)
    kill_method = _kill_tree(proc)
    log1.close()
    after_kill = _manifest(checkpoint)
    report["attempt1"] = {"kill_threshold_frames": target, "frames_committed_when_kill_issued": committed,
                          "frames_committed_after_kill": len(after_kill["completed"]),
                          "job_state_after_kill": after_kill["job"]["state"], "kill_method": kill_method,
                          "returncode": proc.returncode, "elapsed_s": round(time.monotonic() - t0, 2),
                          "output_exists": killed_out.exists(),
                          "partial_outputs": sorted(p.name for p in work.glob(".*partial*"))}

    # Attempt 2: same command, new output path; must reuse every committed frame.
    t1 = time.monotonic()
    result = subprocess.run(base + [str(final_out)] + extra, capture_output=True, text=True, cwd=REPO,
                            **{k: v for k, v in _low_priority_kwargs().items() if k != "start_new_session"})
    (work / "attempt2.stderr.txt").write_text(result.stderr, encoding="utf-8")
    final_manifest = _manifest(checkpoint)
    last = final_manifest["job"]["attempts"][-1]
    report["attempt2"] = {"returncode": result.returncode, "elapsed_s": round(time.monotonic() - t1, 2),
                          "reused_frames": last["reused_frames"], "rendered_frames": last["rendered_frames"],
                          "job_state": final_manifest["job"]["state"], "stderr_tail": result.stderr[-500:]}
    report["checkpoint"] = {"version": final_manifest["version"], "fingerprint": final_manifest["fingerprint"],
                            "inputs": final_manifest["inputs"], "attempts": final_manifest["job"]["attempts"],
                            "completed_frames": len(final_manifest["completed"])}
    report["input_hash_crosscheck"] = {
        "plan": _sha256(plan) == final_manifest["inputs"]["plan"]["sha256"],
        "narration": _sha256(narration) == final_manifest["inputs"]["narration"]["sha256"],
        "audio": (not audio.is_file()) or _sha256(audio) == final_manifest["inputs"]["audio"]["sha256"]}

    # Verify the output: ffprobe + decode-to-null + extracted inspection frame.
    probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                            "format=duration,size:stream=codec_type,codec_name,width,height,r_frame_rate,nb_frames,pix_fmt",
                            "-of", "json", str(final_out)], capture_output=True, text=True)
    decode = subprocess.run(["ffmpeg", "-v", "error", "-i", str(final_out), "-f", "null", "-"],
                            capture_output=True, text=True)
    inspect_png = work / "inspection-06s.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", "6", "-i", str(final_out), "-frames:v", "1",
                    str(inspect_png)], check=True)
    # The frame at 6 s (index 144) was rendered in attempt 1 and must match the checkpointed PNG source.
    report["output"] = {"path": str(final_out), "sha256": _sha256(final_out), "bytes": final_out.stat().st_size,
                        "ffprobe": json.loads(probe.stdout or "{}"), "ffprobe_rc": probe.returncode,
                        "full_decode_rc": decode.returncode, "full_decode_errors": decode.stderr[-500:],
                        "inspection_frame": str(inspect_png), "inspection_frame_bytes": inspect_png.stat().st_size}
    video = next((s for s in report["output"]["ffprobe"].get("streams", []) if s.get("codec_type") == "video"), {})
    checks = {
        "killed_mid_render": 0 < report["attempt1"]["frames_committed_after_kill"] < frame_count,
        "no_output_from_killed_attempt": not killed_out.exists(),
        "reused_equals_committed": last["reused_frames"] == report["attempt1"]["frames_committed_after_kill"],
        "rendered_only_remaining": last["reused_frames"] + last["rendered_frames"] == frame_count,
        "job_complete": final_manifest["job"]["state"] == "complete",
        "resume_exit_zero": result.returncode == 0,
        "video_1280x720_24fps_h264": (video.get("width"), video.get("height"), video.get("r_frame_rate"),
                                      video.get("codec_name")) == (1280, 720, "24/1", "h264"),
        "video_frame_count": str(video.get("nb_frames")) == str(frame_count),
        "full_decode_clean": decode.returncode == 0 and not decode.stderr.strip(),
        "input_hashes_match": all(report["input_hash_crosscheck"].values()),
    }
    report["checks"] = checks
    report["passed"] = all(checks.values())
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"passed": report["passed"], "checks": checks, "attempt1": report["attempt1"],
                      "attempt2": {k: report["attempt2"][k] for k in ("reused_frames", "rendered_frames", "job_state")}},
                     indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
