"""Re-compile a generation's plan.json with its prompt and render a contact sheet."""
import json, sys, subprocess, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import resvg_py
from vektale.prompt_pipeline import compile_scene
from vektale_renderer.renderer import render_frame

gen = Path(sys.argv[1]); out = Path(sys.argv[2])
rec = json.loads((gen / "plan.json").read_text(encoding="utf-8"))
old = json.loads((gen / "scene-ir.json").read_text(encoding="utf-8"))
scene = compile_scene(rec["plan"], duration=old["canvas"]["duration"], seed=old["metadata"]["seed"], prompt=rec["prompt"])
out.parent.mkdir(parents=True, exist_ok=True)
(out.with_suffix(".scene-ir.json")).write_text(json.dumps(scene), encoding="utf-8")
d = scene["canvas"]["duration"]
times = [d * k / 7 for k in range(1, 7)]
with tempfile.TemporaryDirectory() as tmp:
    for i, t in enumerate(times):
        png = bytes(resvg_py.svg_to_bytes(svg_string=render_frame(scene, t)))
        (Path(tmp) / f"{i:02d}.png").write_bytes(png)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-threads", "1", "-y", "-i", str(Path(tmp) / "%02d.png"),
                    "-vf", "scale=320:180,tile=3x2", "-frames:v", "1", "-threads", "1", str(out)], check=True)
print(json.dumps({k: scene["metadata"].get(k) for k in ("libraryAssets", "unsupportedObjects", "libraryPlacements")}, indent=0)[:1500])
