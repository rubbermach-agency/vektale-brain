# License scope for the VEKTALE I Brain/research preview

**This file is the authoritative scope boundary.** No repository-wide license is granted.

## Apache-2.0 grant

The Apache License 2.0 text in `LICENSE-APACHE-2.0.txt` applies only to original, Rubbermach-authored Brain SDK/runtime source files and the approved INKScript implementation that are enumerated by the exact release wheel's `vektale-brain-1.0.0.spdx.json` file inventory and source-tree layout:

- `vektale_brain/` Python source, excluding separately identified third-party code.
- `vektale/`, `vektale_audio/`, `vektale_renderer/`, and `vektale_speech/` Python source authored by Rubbermach Research.
- `inkscript.py` and the first-party INKScript implementation/specification files listed in the release inventory.
- Runtime support modules from `tools/` that are physically included in the wheel and authored by Rubbermach Research.

The grant does not apply to any other repository content, the consumer applications, media, model weights, native runtimes, or any third-party work. Distribution of the wheel does not change the licenses of assets embedded in its archive. Per-asset and per-dependency notices remain applicable and are listed in `THIRD_PARTY_NOTICES.md`.

## Proprietary and excluded content

- Android, Windows, and browser consumer applications remain proprietary. Their binaries and sources are not part of this Brain/research-only public candidate.
- No Android APK, generated video, screenshot, voice binary, model weight, native runtime, FFmpeg binary, or uncleared media is included in the public mirrors.
- Qwen model weights remain identified and licensed by their upstream owner. Feather is the VEKTALE integration identity, not a claim of new model training or weight ownership.
- No credentials, private infrastructure, or private Rubbermach source is intentionally included.

## Scope review requirement

Before publishing, compare the extracted wheel file list against the SPDX file list and this scope, confirm the source authorship classification, verify every bundled third-party notice, and re-run the local security scan. Any file whose provenance or redistribution rights are unclear must be removed from the candidate, not covered by this grant.
