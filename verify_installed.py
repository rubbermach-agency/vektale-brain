"""Acceptance harness. Run with the fresh venv's Python from outside the checkout."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import time
from urllib.request import Request, urlopen

from vektale_brain import Brain, GenerationRequest


def video_evidence(root):
    videos = list(Path(root).rglob("final.mp4"))
    if not videos:
        raise AssertionError(f"no video in {root}")
    results = []
    for video in videos:
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(video)],
                               check=True, capture_output=True, text=True)
        metadata = json.loads(probe.stdout)
        assert any(stream["codec_type"] == "video" for stream in metadata["streams"])
        assert float(metadata["format"]["duration"]) >= 1.9
        results.append({"path": video.relative_to(Path(root).resolve()).as_posix(), "bytes": video.stat().st_size,
                        "sha256": hashlib.sha256(video.read_bytes()).hexdigest(), "probe": metadata})
    return results


def main():
    root = Path(sys.argv[1]).resolve()
    root.mkdir(parents=True, exist_ok=True)
    import vektale_brain
    report = {"python": sys.executable, "sdk_module": vektale_brain.__file__, "cwd": str(Path.cwd())}
    identity = subprocess.run([sys.executable, "-m", "vektale_brain", "identity"],
                              capture_output=True, text=True, timeout=30, check=True)
    report["identity_cli"] = json.loads(identity.stdout)
    assert report["identity_cli"]["name"] == "VEKTALE Brain"
    assert report["identity_cli"]["language_foundation"] == "Feather"
    caps = subprocess.run([sys.executable, "-m", "vektale_brain", "capabilities"],
                          capture_output=True, text=True, timeout=30, check=True)
    report["identity_capabilities"] = json.loads(caps.stdout)["identity"]
    assert report["identity_capabilities"] == report["identity_cli"]
    prompt = "Explain how rainbows form"
    cli = subprocess.run([sys.executable, "-m", "vektale_brain", "generate", prompt,
                          "--model", "feather-0.5b", "--duration", "4", "--render", "--root", str(root / "cli")],
                         capture_output=True, text=True, timeout=900)
    (root / "cli.log").write_text(cli.stdout + cli.stderr, encoding="utf-8")
    cli.check_returncode()
    report["cli"] = video_evidence(root / "cli")
    result = Brain(root / "sdk").generate(GenerationRequest(prompt, duration=4, render=True))
    report["sdk_return"] = str(result)
    report["sdk"] = video_evidence(root / "sdk")
    report["sdk_status"] = "fresh installed-wheel SDK generation rendered and ffprobe-verified"
    api_root = root / "api"
    with (root / "api-server.log").open("w", encoding="utf-8") as output:
        process = subprocess.Popen([sys.executable, "-u", "-m", "vektale_brain", "serve", "--port", "18765", "--root", str(api_root)],
                                   stdout=output, stderr=subprocess.STDOUT)
        try:
            token = None
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                lines = (root / "api-server.log").read_text(encoding="utf-8").splitlines()
                token = next((line.split(": ", 1)[1] for line in lines if line.startswith("Bearer token: ")), None)
                if token:
                    break
                time.sleep(0.2)
            assert token, "API did not start"
            headers = {"Authorization": "Bearer " + token, "Content-Type": "application/json"}
            with urlopen(Request("http://127.0.0.1:18765/v1/identity", headers=headers), timeout=30) as response:
                api_identity = json.load(response)
                assert response.status == 200
            assert api_identity == report["identity_cli"]
            report["identity_authenticated_api"] = api_identity
            data = json.dumps({"prompt": prompt, "duration": 4, "render": True}).encode()
            with urlopen(Request("http://127.0.0.1:18765/v1/jobs", data=data, headers=headers), timeout=30) as response:
                job = json.load(response)
                assert response.status == 202
            deadline = time.monotonic() + 900
            while time.monotonic() < deadline:
                with urlopen(Request("http://127.0.0.1:18765/v1/jobs/" + job["id"], headers=headers), timeout=30) as response:
                    status = json.load(response)
                if status["status"] in {"succeeded", "failed"}:
                    break
                time.sleep(1)
            assert status["status"] == "succeeded", status
            report["api_job"] = status
            report["api"] = video_evidence(api_root)
            report["api_status"] = "authenticated local API generation rendered and ffprobe-verified"
        finally:
            process.terminate()
            process.wait(timeout=20)
    # The server log contains an ephemeral token. Do not publish it.
    (root / "api-server.log").write_text("Loopback server started, authenticated request succeeded, process stopped. Token redacted.\n", encoding="utf-8")
    (root / "evidence.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
