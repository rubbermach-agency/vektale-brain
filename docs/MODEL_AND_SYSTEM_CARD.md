# VEKTALE Brain 1.0 — Model and System Card

**Organization:** Rubbermach Research<br>
**Release:** VEKTALE I Public Research Preview<br>
**Date:** 29 November 2026
**Status:** Locally staged for owner-approved Public Research Preview scope; publication has not been authorized or uploaded.

## System overview
VEKTALE Brain is a local-first software system for planning, structuring, and rendering short explanatory videos. Its first-party identity is VEKTALE Brain 1.0, generation VEKTALE I, developed by Rubbermach Research. It exposes a Python CLI, SDK, and loopback API. Its execution combines the Feather language foundation with Rubbermach's structured planning, validation, deterministic animation/composition, audio orchestration, and local rendering software. Platform implementations are not feature-equivalent.

## Model provenance

| Role | Model/source | Format | Provenance and boundary |
|---|---|---|---|
| Feather planner | `Qwen/Qwen2.5-0.5B-Instruct-GGUF` | GGUF Q4_K_M | Unchanged upstream Qwen weights; 491,400,032 bytes; SHA-256 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`; Apache-2.0 per upstream manifest. Not newly trained by Rubbermach and not bundled in the Brain wheel. |
| 1.5B alternative | `Qwen/Qwen2.5-Coder-1.5B-Instruct` | Local Ollama alternative | Retained alternative, not the Feather model. No matched comparative benchmark was completed. |
| Browser planner option | ONNX conversion of Qwen2.5-0.5B-Instruct via Transformers.js | ONNX, browser runtime | Separate browser download/inference path; not the GGUF binary. Staged browser smoke currently verifies deterministic template planning rather than full model inference. |
| Pocket TTS | Kyutai Pocket TTS upstream materials, optional | External runtime/model/preset files | Four configured aliases are Atlas/javert, Nova/alba, Mira/fantine, Vale/marius. Sample synthesis/ASR checks are retained, but complete-video coverage, Android integration, and all redistribution rights are not established. No weights bundled. |

“Feather” is a product integration name. It does not imply model training, fine-tuning, or ownership of upstream Qwen weights. Rubbermach contributions are primarily software and deterministic specialist intelligence around inference.

## Data, privacy, and network behavior
Local inference can run without mandatory cloud inference when the needed model and runtime are installed. The Brain's optional connected research and image/meme/audio discovery can contact third-party services. Initial model/runtime installation and browser dependency/model downloads also require network. Prompts and generated artifacts are processed locally on the configured machine for local runs, but connected queries/media requests disclose request data to their providers. Persistent experience and output files remain under the configured local root.

## Intended use and limitations
Research and prototyping of structured, local-first video generation. Not a substitute for fact-checking, professional editing, legal advice, or authoritative educational content. Small-model plans can be generic, inaccurate, repetitive, incomplete, or malformed. Procedural diagrams are not cinematic text-to-video. Semantic composition and asset choice vary by topic. Android evidence is emulator-only; iOS/Safari generation is not verified. The browser model path, GIF animation, Android Pocket TTS, 15-second Android acceptance, comprehensive recorded audio, network-restricted offline use, and controlled experience-memory benefit are unverified.

## Safety and security boundary
The Brain API is intended for trusted local use and binds to loopback with bearer-token access. It is not a hardened multi-user or Internet-facing service. Do not expose its port. Validate content, assets, and facts before publication. External metadata and model outputs are untrusted data. A comprehensive penetration test, vulnerability audit, and full transitive dependency SBOM are not claimed.

## Licensing
The owner approves Apache-2.0 only for the original Brain SDK source components and INKScript implementation explicitly enumerated in the release scope. The consumer application remains proprietary and is excluded from this Brain/research-only publication candidate. Upstream model/runtime, asset, audio, and voice terms remain distinct and must be preserved. No model weights or native inference runtime are bundled in the wheel. The release candidate excludes APKs, videos, screenshots, and media whose redistribution rights are not cleared.
