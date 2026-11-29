# Third-party notices, Public Research Preview

**Inventory date: 2026-11-29.** This document supersedes historical Mission inventories for the Brain preview. It is an inventory, not legal clearance. The wheel contains original Python code and the selected assets below, but not Python itself, FFmpeg, SAPI binaries, model weights, Ollama, or llama-server executables. Optional pip dependencies are separately installed, not vendored in the wheel. Exact shipped file hashes and detected license hints are in `release/VEKTALE-I-PUBLIC-PREVIEW/licensing/brain-wheel.spdx.json`.

## Included assets

| Component | Shipped scope | Notice / provenance |
|---|---|---|
| Microsoft Fluent Emoji | 128 flat SVGs in `assets/library/` | MIT, Copyright (c) Microsoft Corporation. Full text `assets/library/LICENSE`, per-file provenance `assets/library/catalog.json`. Exact upstream revision is not pinned. |
| Tabler Icons 3.24.0 | 100 curated SVGs in `assets/svg_library/tabler/` | MIT, Copyright (c) 2020-2024 Pawel Kuna. Full text `assets/svg_library/tabler/LICENSE`, source artifact/per-file hashes `assets/svg_library/manifest.json`. |
| Cloud01 SVG | `assets/cloud01.svg`, if present in the exact wheel | CC0-1.0, Jon Phillips / Open Clip Art Library via Wikimedia Commons. See `assets/registry.json` and `assets/README.md` for source and adaptation. |
| Ride cymbal bell, adapted cue | **Excluded from the public wheel** (`assets/audio/recorded/tech_beep.wav`) | The source was inventoried as CC-BY-SA-3.0 with uncertain author metadata. Excluded pending individual adaptation, synchronization, attribution, and redistribution review. No audio sample or derivative is included in the public candidate. |

This preview's exact public wheel excludes the recorded adaptation. Procedural geometry, cue synthesis and music generation are first-party software, not evidence of recorded music or sound libraries. No external font binaries are intentionally packaged. Fonts selected from the host remain separately licensed. Downloaded/user assets and optional provider caches are not blanket licensed by this notice.

## Separately installed Python components

Direct declarations are in `pyproject.toml`. `render` requests numpy, pillow, and `resvg_py==0.5.0`. `voice` requests pocket-tts, torch and safetensors. `full` additionally requests psutil. Except resvg_py these declarations are unpinned, so exact resolved versions depend on installation time/platform. The recorded clean test environment's resolved inventory is supplied separately. No claim of a complete, legally cleared transitive dependency tree is made.

- resvg_py 0.5.0: MIT wrapper, copyright baseplate-admin. Repository `https://github.com/baseplate-admin/resvg-py`. Installed wheel reports native resvg 0.48.1, upstream Apache-2.0 OR MIT. Review exact native wheel licenses and Cargo transitives before bundling it.
- NumPy: BSD-3-Clause project license with wheel-specific bundled numerical-library notices. Pillow: HPND project license plus optional codec/native notices. Preserve exact installed artifact notices if redistributed.
- PyTorch/torch, safetensors, pocket-tts and voice models: optional and not included in the Brain wheel. Package/model licensing and all resolved transitive native libraries require separate exact-version review before inclusion in any offline bundle.

## Local inference and model

- Ollama: external loopback inference service, MIT upstream `https://github.com/ollama/ollama`. Not included here.
- Feather: local alias for unchanged `Qwen/Qwen2.5-0.5B-Instruct-GGUF`, Apache-2.0. File `qwen2.5-0.5b-instruct-q4_k_m.gguf`, SHA-256 `74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db`. Not newly trained VEKTALE weights and not included in the wheel. Upstream model card `https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF`.
- Optional Windows CPU llama.cpp b12843 runtime: MIT project, external opt-in archive identified in `vektale_brain/runtime-manifest.json`. The archive is not bundled. Its native dependencies and included notices must be preserved/reviewed separately. The optional new transport remains end-to-end unverified in this preview.
- Android's separately pinned llama.cpp source and packaged native library notices belong to the Android artifact inventory, not the Python wheel's file SBOM.

## FFmpeg and system speech

FFmpeg is external only. The workstation executable reports `9.0-full_build-www.gyan.dev`, `--enable-gpl --enable-version3` and libx264, so it is GPL-enabled, not an LGPL-only build. **Do not bundle it in the preview.** FFmpeg license is build-dependent. An LGPL-only alternative would require no GPL/nonfree components, exact configuration/source/notices review, and a separately verified encoder strategy. The current libx264 export path is not certified against that alternative. Codec/patent questions are separate. Upstream guidance `https://ffmpeg.org/legal.html`.

Windows `System.Speech` / SAPI and installed voices are host features. No Microsoft voice, SAPI executable, voice model, or Windows DLL is supplied. Exact voice/output usage rights remain owner review questions. Do not imply that VEKTALE grants them.

## Android and web inventory boundary

Android direct build/test dependencies include AGP 8.7.3, Kotlin plugin 2.0.21 (build-only, Apache-2.0), JSON-java 20240303 (public-domain notice, runtime), JUnit 4.13.2 (EPL-1.0, test-only), AndroidX Test Ext JUnit 1.2.1 / Runner 1.6.2 (Apache-2.0, test-only). Final APK/native transitive graph is not covered by the wheel SBOM. Browser/CDN-hosted Transformers.js, ONNX Runtime and browser model assets must be inventoried against the exact web package separately. Platform APIs are not separately redistributed runtimes.

## Original code licensing

The owner approves Apache-2.0 only for specifically scoped first-party Brain SDK/runtime source and the approved INKScript implementation; see `LICENSE_SCOPE.md` and the included license text. No repository-wide license is applied. The consumer application remains proprietary and is not included in this Brain/research-only candidate. Third-party content keeps its own terms. Private Rubbermach source is not an authorized public input and must not be included. Publication has not been authorized or uploaded.
