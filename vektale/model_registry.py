"""Fail-closed local model identity and capability policy. No downloads or inference.

Feather is a Rubbermach deployment alias, not a distinct trained architecture.
Primary evidence checked 2026-11-27:
https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/blob/main/qwen2.5-0.5b-instruct-q4_k_m.gguf
https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct/blob/main/config.json
https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/blob/main/LICENSE
Apache-2.0 redistribution requires the license, retained notices and change notices.
This module does not grant rights to Rubbermach's unrelated code or branding.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re
import struct
from typing import Iterable, Mapping

FEATHER_SHA256 = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"
SOURCE = "https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF"


@dataclass(frozen=True)
class ModelManifest:
    model_id: str
    sha256: str
    architecture: str
    license: str
    source: str
    capabilities: frozenset[str] = field(default_factory=frozenset)
    size_bytes: int | None = None
    metadata: Mapping[str, object] = field(default_factory=dict)


FEATHER = ModelManifest(
    "rubber-feather-qwen2.5-0.5b-q4_k_m", FEATHER_SHA256, "qwen2", "Apache-2.0", SOURCE,
    frozenset({"text", "planning", "json"}),
    metadata={"qwen2.block_count": 24, "qwen2.embedding_length": 896,
              "general.file_type": 15},
)


@dataclass(frozen=True)
class VerifiedModel:
    manifest: ModelManifest
    path: Path
    sha256: str
    size_bytes: int
    metadata: Mapping[str, object]


class ModelVerificationError(ValueError):
    pass


def read_gguf_metadata(path: str | Path) -> dict[str, object]:
    """Read bounded GGUF v2/v3 metadata only, never tensor payloads or code."""
    with Path(path).open("rb") as stream:
        consumed = 0

        def read(n: int) -> bytes:
            nonlocal consumed
            consumed += n
            if n < 0 or consumed > 32 * 1024 * 1024:
                raise ModelVerificationError("GGUF metadata exceeds 32 MiB bound")
            value = stream.read(n)
            if len(value) != n:
                raise ModelVerificationError("truncated GGUF metadata")
            return value

        def number(fmt: str):
            return struct.unpack("<" + fmt, read(struct.calcsize("<" + fmt)))[0]

        def string():
            n = number("Q")
            if n > 1024 * 1024:
                raise ModelVerificationError("oversized GGUF string")
            return read(n).decode("utf-8")

        def value(kind: int, depth: int = 0):
            formats = {0: "B", 1: "b", 2: "H", 3: "h", 4: "I", 5: "i",
                       6: "f", 7: "?", 10: "Q", 11: "q", 12: "d"}
            if kind in formats:
                return number(formats[kind])
            if kind == 8:
                return string()
            if kind == 9 and depth == 0:
                subtype, count = number("I"), number("Q")
                if count > 1000000:
                    raise ModelVerificationError("oversized GGUF array")
                # Tokenizer arrays need inspection for framing, not retention.
                for _ in range(count):
                    value(subtype, depth + 1)
                return {"array_length": count, "element_type": subtype}
            raise ModelVerificationError("unsupported GGUF metadata type")

        if read(4) != b"GGUF" or number("I") not in (2, 3):
            raise ModelVerificationError("expected GGUF v2/v3")
        tensors, count = number("Q"), number("Q")
        if count > 10000 or tensors > 100000:
            raise ModelVerificationError("excessive GGUF header counts")
        result = {}
        for _ in range(count):
            key = string()
            if key in result:
                raise ModelVerificationError("duplicate GGUF metadata key")
            result[key] = value(number("I"))
        return result


def verify_model(path: str | Path, manifest: ModelManifest = FEATHER,
                 *, allowed_licenses: Iterable[str] = ("Apache-2.0",)) -> VerifiedModel:
    """Require an independently pinned digest plus matching embedded identity."""
    if not re.fullmatch(r"[0-9a-f]{64}", manifest.sha256):
        raise ModelVerificationError("manifest requires pinned lowercase SHA256")
    if manifest.license not in set(allowed_licenses) or not manifest.source.startswith("https://"):
        raise ModelVerificationError("license or provenance not approved")
    path = Path(path).resolve(strict=True)
    if not path.is_file():
        raise ModelVerificationError("model must be a regular file")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        before = path.stat()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    after = path.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise ModelVerificationError("artifact changed during verification")
    if digest.hexdigest() != manifest.sha256:
        raise ModelVerificationError("SHA256 mismatch, identity unverified")
    if manifest.size_bytes is not None and after.st_size != manifest.size_bytes:
        raise ModelVerificationError("artifact size mismatch")
    metadata = read_gguf_metadata(path)
    expected = {"general.architecture": manifest.architecture, **manifest.metadata}
    if any(metadata.get(key) != expected_value for key, expected_value in expected.items()):
        raise ModelVerificationError("embedded architecture/identity mismatch")
    return VerifiedModel(manifest, path, digest.hexdigest(), after.st_size, metadata)


@dataclass(frozen=True)
class ModelSelection:
    model_id: str | None
    runtime: str | None
    reason: str
    fallback: bool


def select_model(*, required_capabilities: Iterable[str] = ("planning", "json"),
                 verified: Iterable[VerifiedModel] = (), available_runtimes: Iterable[str] = (),
                 installed_ollama: Iterable[str] = (), allow_fallback: bool = True,
                 memory_budget_bytes: int | None = None) -> ModelSelection:
    """Prefer verified Feather only with native runtime and sufficient memory.

    Fallback is explicit, never called Feather, never fetched remotely. Capabilities
    are declared suitability, not a guarantee that generated plans validate.
    """
    required = frozenset(required_capabilities)
    runtimes = set(available_runtimes)
    for item in verified:
        if required <= item.manifest.capabilities and "llama.cpp" in runtimes:
            if memory_budget_bytes is None or memory_budget_bytes >= item.size_bytes + 512 * 1024 * 1024:
                return ModelSelection(item.manifest.model_id, "llama.cpp", "verified local artifact meets capabilities", False)
    fallback_caps = {"text", "planning", "json", "code"}
    if (allow_fallback and required <= fallback_caps and "ollama" in runtimes
            and "qwen2.5-coder:1.5b" in set(installed_ollama)
            and (memory_budget_bytes is None or memory_budget_bytes >= 2 * 1024**3)):
        return ModelSelection("qwen2.5-coder:1.5b", "ollama", "explicit installed engineering substitute, not Feather", True)
    return ModelSelection(None, None, "no verified capable local model/runtime within budget; no download or remote fallback", False)
