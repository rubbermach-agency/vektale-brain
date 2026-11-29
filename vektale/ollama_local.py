"""Dependency-free, offline Ollama adapter for local substitute models.

This is an integration seam, not Feather-original inference. The caller chooses a
locally installed model (for example qwen3.5:2b); this module never pulls models,
contacts remote services, or sends secrets. Ollama's local daemon must already run.
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from typing import Any, Callable, Mapping
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

DEFAULT_URL = "http://127.0.0.1:11434/api/chat"
MAX_INPUT_CHARS = 32_000
MAX_OUTPUT_BYTES = 1_000_000
MAX_SCHEMA_BYTES = 64_000


class OllamaError(RuntimeError):
    """Local endpoint, protocol, or response validation failure."""


@dataclass(frozen=True)
class ChatResult:
    value: Any
    prompt_tokens: int | None
    response_tokens: int | None
    latency_seconds: float
    model: str
    repair_attempts: int = 0
    repair_history: tuple[str, ...] = ()


def _check_url(url: str) -> None:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("invalid Ollama URL") from exc
    if (parsed.scheme != "http" or host not in {"127.0.0.1", "::1", "localhost"}
            or parsed.username is not None or parsed.password is not None
            or parsed.query or parsed.fragment or parsed.path != "/api/chat"
            or (port is not None and not 1 <= port <= 65535)):
        raise ValueError("Ollama URL must be a loopback HTTP /api/chat endpoint")


def chat(model: str, prompt: str, schema: Mapping[str, Any], *,
         url: str = DEFAULT_URL, timeout: float = 60.0,
         options: Mapping[str, Any] | None = None,
         validator: Callable[[Any], Any] | None = None) -> ChatResult:
    """Call a loopback Ollama server in non-streaming JSON-schema mode.

    `validator`, if supplied, receives the parsed JSON value and may raise on
    invalid output. Network errors fail closed; there is no remote fallback.
    """
    portable_url = os.environ.get("VEKTALE_LLAMA_SERVER_URL")
    if portable_url:
        from vektale_brain.portable_runtime import chat as portable_chat
        return portable_chat(model, prompt, schema, url=portable_url, timeout=timeout,
                             options=options, validator=validator)
    _check_url(url)
    if not isinstance(model, str) or not model.strip() or len(model) > 256:
        raise ValueError("model must be a non-empty local model name")
    if not isinstance(prompt, str) or len(prompt) > MAX_INPUT_CHARS:
        raise ValueError(f"prompt must be text of at most {MAX_INPUT_CHARS} characters")
    if not isinstance(schema, Mapping):
        raise ValueError("schema must be a JSON object")
    try:
        schema_bytes = json.dumps(schema, ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ValueError("schema must be JSON serializable") from exc
    if len(schema_bytes) > MAX_SCHEMA_BYTES:
        raise ValueError("schema exceeds size limit")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 300:
        raise ValueError("timeout must be in (0, 300] seconds")

    safe_options: dict[str, Any] = {"num_ctx": 4096, "num_predict": 512, "num_thread": 4, "temperature": 0.2}
    if options is not None:
        if not isinstance(options, Mapping):
            raise ValueError("options must be an object")
        unknown = set(options) - set(safe_options)
        if unknown:
            raise ValueError(f"unsupported inference options: {', '.join(sorted(unknown))}")
        safe_options.update(options)
    for name in ("num_ctx", "num_predict", "num_thread"):
        value = safe_options[name]
        maximum = {"num_ctx": 4096, "num_predict": 512, "num_thread": 4}[name]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
            raise ValueError(f"{name} must be an integer in [1, {maximum}]")
    temperature = safe_options["temperature"]
    if isinstance(temperature, bool) or not isinstance(temperature, (int, float)) or not 0 <= temperature <= 1:
        raise ValueError("temperature must be in [0, 1]")
    safe_options["temperature"] = float(temperature)

    body = json.dumps({
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "stream": False,
        "format": schema,
        "options": safe_options,
    }, ensure_ascii=False, allow_nan=False).encode("utf-8")
    req = Request(url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    started = time.monotonic()
    try:
        with urlopen(req, timeout=float(timeout)) as response:
            raw = response.read(MAX_OUTPUT_BYTES + 1)
    except (URLError, TimeoutError, OSError) as exc:
        raise OllamaError("local Ollama request failed; no remote fallback attempted") from exc
    latency = time.monotonic() - started
    if len(raw) > MAX_OUTPUT_BYTES:
        raise OllamaError("Ollama response exceeds output size limit")
    try:
        envelope = json.loads(raw)
        content = envelope["message"]["content"]
        value = json.loads(content)
    except (UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        excerpt = raw.decode("utf-8", errors="replace")[:800]
        raise OllamaError(f"Ollama returned malformed chat/JSON content ({type(exc).__name__}); response prefix={excerpt!r}") from exc
    if validator is not None:
        try:
            validator(value)
        except Exception as exc:
            raise OllamaError(f"generated JSON failed caller validation: {str(exc)[:240]}") from exc
    return ChatResult(value, _nonnegative_int(envelope.get("prompt_eval_count")),
                      _nonnegative_int(envelope.get("eval_count")), latency, model)


def unload_model(model: str, *, url: str = DEFAULT_URL, timeout: float = 30.0) -> dict[str, Any]:
    """Request release of only this job's model through Ollama's supported API.

    Does not stop Ollama itself or touch unrelated models/processes.
    """
    _check_url(url)
    if not isinstance(model, str) or not model.strip() or len(model) > 256:
        raise ValueError("model must be a non-empty local model name")
    req = Request(url, data=json.dumps({"model": model, "messages": [], "keep_alive": 0,
                                       "stream": False}).encode("utf-8"),
                  headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urlopen(req, timeout=timeout) as response:
            value = json.loads(response.read(MAX_OUTPUT_BYTES))
    except (URLError, TimeoutError, OSError, ValueError) as exc:
        raise OllamaError("local model unload request failed") from exc
    return {"requested_model": model, "done": value.get("done"),
            "done_reason": value.get("done_reason"), "method": "empty chat keep_alive=0"}


def _nonnegative_int(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None
