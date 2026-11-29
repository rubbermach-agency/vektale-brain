"""Opt-in loopback llama.cpp transport and integrity-checked portable launcher.

No network download or subprocess launch happens on import or generation.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

MODEL_SHA256 = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
MODEL_NAME = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
DEFAULT_URL = "http://127.0.0.1:8081/v1/chat/completions"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def chat(model, prompt, schema, *, url=DEFAULT_URL, timeout=60.0, options=None, validator=None):
    from vektale.ollama_local import (ChatResult, OllamaError, MAX_INPUT_CHARS,
                                     MAX_OUTPUT_BYTES, MAX_SCHEMA_BYTES)
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise ValueError("invalid portable runtime URL") from exc
    if (parsed.scheme != "http" or parsed.hostname not in {"localhost", "127.0.0.1", "::1"}
            or parsed.path != "/v1/chat/completions" or parsed.query or parsed.fragment
            or parsed.username or parsed.password or (port is not None and not 1 <= port <= 65535)):
        raise ValueError("portable runtime URL must be a loopback HTTP /v1/chat/completions endpoint")
    if not isinstance(model, str) or not model.strip() or len(model) > 256:
        raise ValueError("model must be a non-empty local model name")
    if not isinstance(prompt, str) or len(prompt) > MAX_INPUT_CHARS:
        raise ValueError("prompt exceeds input size limit")
    if not isinstance(schema, dict) or len(json.dumps(schema, allow_nan=False).encode()) > MAX_SCHEMA_BYTES:
        raise ValueError("schema must be a bounded JSON object")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 300:
        raise ValueError("timeout must be in (0, 300] seconds")
    opts = {"num_ctx": 4096, "num_predict": 512, "num_thread": 2, "temperature": 0.2}
    if options is not None:
        if not isinstance(options, dict) or set(options) - set(opts):
            raise ValueError("unsupported inference options")
        opts.update(options)
    for key, maximum in (("num_ctx", 4096), ("num_predict", 512), ("num_thread", 4)):
        value = opts[key]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
            raise ValueError(f"{key} outside supported limits")
    temp = opts["temperature"]
    if isinstance(temp, bool) or not isinstance(temp, (int, float)) or not 0 <= temp <= 1:
        raise ValueError("temperature must be in [0, 1]")
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "stream": False, "max_tokens": opts["num_predict"], "temperature": temp,
            "response_format": {"type": "json_schema", "json_schema": {"name": "brain", "schema": schema}}}
    request = Request(url, data=json.dumps(body, allow_nan=False).encode(),
                      headers={"Content-Type": "application/json"}, method="POST")
    started = time.monotonic()
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(MAX_OUTPUT_BYTES + 1)
    except (URLError, TimeoutError, OSError) as exc:
        raise OllamaError("local portable runtime request failed; no remote fallback attempted") from exc
    if len(raw) > MAX_OUTPUT_BYTES:
        raise OllamaError("portable runtime exceeds output size limit")
    try:
        envelope = json.loads(raw)
        value = json.loads(envelope["choices"][0]["message"]["content"])
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        raise OllamaError("portable runtime malformed chat/JSON response") from exc
    if validator is not None:
        try:
            validator(value)
        except Exception as exc:
            raise OllamaError(f"generated JSON failed caller validation: {str(exc)[:240]}") from exc
    usage = envelope.get("usage", {})
    def count(key):
        value = usage.get(key)
        return value if type(value) is int and value >= 0 else None
    return ChatResult(value, count("prompt_tokens"), count("completion_tokens"),
                      time.monotonic() - started, "feather-0.5b/llama.cpp")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    install = sub.add_parser("install", help="Explicit online download of pinned Windows x64 CPU runtime")
    install.add_argument("--directory", type=Path, required=True)
    serve = sub.add_parser("serve", help="Verify local Feather model, launch loopback CPU runtime")
    serve.add_argument("--server", type=Path, required=True)
    serve.add_argument("--model", type=Path, required=True)
    serve.add_argument("--port", type=int, default=8081)
    args = parser.parse_args(argv)
    if args.command == "install":
        import io
        import platform
        import zipfile
        if platform.system() != "Windows" or platform.machine().lower() not in {"amd64", "x86_64"}:
            parser.error("pinned binary manifest currently supports Windows x64 only; build llama.cpp for other targets")
        manifest = json.loads(Path(__file__).with_name("runtime-manifest.json").read_text())
        artifact = manifest["runtime"]
        with urlopen(artifact["url"], timeout=120) as response:
            data = response.read(100_000_001)
        if len(data) > 100_000_000 or hashlib.sha256(data).hexdigest() != artifact["sha256"]:
            raise ValueError("runtime archive integrity check failed")
        args.directory.mkdir(parents=True, exist_ok=True)
        root = args.directory.resolve()
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for item in archive.infolist():
                target = (root / item.filename).resolve()
                if not target.is_relative_to(root) or item.file_size > 200_000_000:
                    raise ValueError("unsafe runtime archive entry")
                if target.exists() and not item.is_dir():
                    raise FileExistsError(f"refusing to overwrite {target}")
            archive.extractall(root)
        print(f"Verified runtime extracted to {root}. Preserve included licenses.")
        return 0
    if not 1 <= args.port <= 65535:
        parser.error("port must be in [1, 65535]")
    if sha256(args.model) != MODEL_SHA256:
        raise ValueError("Feather GGUF integrity check failed")
    command = [str(args.server.resolve()), "-m", str(args.model.resolve()), "--host", "127.0.0.1",
               "--port", str(args.port), "-c", "4096", "-t", "2", "-tb", "2", "-ngl", "0",
               "--parallel", "1", "--alias", "feather-0.5b", "--no-webui"]
    print(f"Set VEKTALE_LLAMA_SERVER_URL=http://127.0.0.1:{args.port}/v1/chat/completions in Brain's environment", flush=True)
    return subprocess.call(command)


if __name__ == "__main__":
    raise SystemExit(main())
