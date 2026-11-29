# VEKTALE Brain 1.0 Public Research Preview

This is a locally staged research-preview wheel, not a published PyPI release. The owner approves Apache-2.0 only for the explicitly scoped original Brain SDK and INKScript source, with all upstream terms preserved. The consumer application remains proprietary and is not included in this Brain-only distribution. The exact mirror file inventory and SHA-256 list are `release-inventory.json` and `SHA256SUMS.txt` at this repository root.

## Install and generate

From this directory on Windows, using Python 3.10 or later:

```bat
python -m venv brain-env
brain-env\Scripts\python -m pip install "vektale_brain-1.0.0-py3-none-any.whl[render]"
brain-env\Scripts\vektale-brain capabilities
brain-env\Scripts\vektale-brain identity
brain-env\Scripts\vektale-brain generate "Explain how a seed grows" --model feather-0.5b --duration 4 --render --root output
```

Local inference requires separately configured Ollama with `feather-0.5b`, or the optional separately downloaded llama-server workflow below. Rendering needs FFmpeg on PATH. No FFmpeg, SAPI voice/runtime, Python interpreter, model weights, or other executable runtime is inside this wheel. The tested workstation FFmpeg is GPL-enabled and MUST NOT be copied into this preview. See `RELEASE_REVIEW.md`.

The Feather alias refers to unchanged Apache-2.0 Qwen2.5-0.5B-Instruct Q4_K_M weights, not newly trained VEKTALE weights. Exact GGUF SHA-256: `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`. GGUF weights are not bundled. This preview is not a professional-quality or production-reliability guarantee.

## Python SDK

```python
from vektale_brain import Brain, GenerationRequest
result = Brain("output").generate(GenerationRequest(
    "Explain how a seed grows", duration=4, render=True))
print(result)
print(Brain("output").identity())
```

## Loopback API

```bat
brain-env\Scripts\vektale-brain serve --root output --port 8765
```

The process prints a fresh bearer token. Keep it private. Submit JSON to `POST /v1/jobs` with `Authorization: Bearer <token>` and `Content-Type: application/json`, for example `{"prompt":"Explain how a seed grows","duration":4,"render":true}`. Poll `GET /v1/jobs/<id>`. The API binds 127.0.0.1, refuses browser Origin headers and non-loopback Host headers, bounds request size and queue capacity, and does not accept an output root or model filesystem path from clients. It is not a hardened multi-user service or Internet deployment. Generation writes artifacts beneath the operator-supplied root, not a downloadable API response.

Authenticated `GET /v1/identity` returns the same offline-safe identity metadata as the CLI and SDK. Identity is supplied as system instructions and structured runtime metadata, not hardcoded answers to individual questions.

## Optional portable runtime manifest, experimental

The wheel includes `vektale_brain/runtime-manifest.json` and the opt-in launcher module. The pinned Windows x64 CPU llama.cpp b12843 archive digest was checked, but full Brain inference through this new path has NOT been end-to-end verified. The previously verified inference path for this preview remains existing local Ollama. Do not claim the alternative is turnkey or tested across platforms.

```bat
brain-env\Scripts\python -m vektale_brain.portable_runtime install --directory runtime
brain-env\Scripts\python -m vektale_brain.portable_runtime serve --server runtime\llama-server.exe --model C:\models\qwen2.5-0.5b-instruct-q4_k_m.gguf
```

The install command explicitly downloads the pinned external archive and checks its SHA-256. Preserve its included notices and review native transitive composition before redistribution. Nothing downloads on import or normal generation. In a separate terminal, set `VEKTALE_LLAMA_SERVER_URL=http://127.0.0.1:8081/v1/chat/completions` before using Brain. Clear that variable to retain Ollama behavior. The launcher checks the GGUF SHA-256 and binds llama-server only to loopback. Windows x64 CPU is the only pinned binary target. The manifest is not permission to bundle an unaudited native runtime.

## Verification and scope

`verify_installed.py` exercises CLI generation, Python SDK generation, and the actual CLI API server with authenticated job submission from a clean installed wheel outside the checkout. It verifies rendered MP4s with external ffprobe. The pass/fail summary is in `ACCEPTANCE.md`; sanitized codec, duration, and hash evidence is in `research/installed-wheel-generation-evidence.json`. This does not certify narration, all prompts, Linux/macOS, accessibility, image-provider reliability, or untrusted multi-user operation.

Narration is optional. `voice` extras install substantially larger dependencies and may need model provisioning. Windows SAPI uses system-installed software, never bundled voices. Rights for the particular voice/output must be independently reviewed. `THIRD_PARTY_NOTICES.md` documents the excluded CC-BY-SA recorded cue; that audio file is not in this wheel.
