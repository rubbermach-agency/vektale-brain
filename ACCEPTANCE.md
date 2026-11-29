# Brain Public Research Preview acceptance

**Date:** 2026-11-29. Locally staged only. Nothing has been published.

## Exact wheel and clean installation

- Reviewed wheel: `vektale_brain-1.0.0-py3-none-any.whl`, 477,478 bytes.
- SHA-256: `ec77c33686c92c31431d89ac85168c814fd33ab51af463679be869109e667307`.
- Built from the reviewed source with `python -m pip wheel . --no-deps --no-build-isolation -w release\dist`, then copied byte-for-byte to this preview's `brain/` directory. Both copies have the hash above.
- Force-installed in fresh Python 3.14 / Windows x64 virtual environment `%TEMP%\vektale-brain-reviewed-20261129`, outside the repository. The external test script's `sys.path` resolved `vektale_brain` from that environment's `Lib\site-packages`, not the checkout.
- The wheel contains no model weights, native inference runtime, FFmpeg executable, or Windows speech binaries. The exact-wheel file-level SPDX inventory is supplied with the distribution.

## Verification results

- Focused source regressions: `41 passed, 22 subtests passed`; expanded identity prompt regression: `1 passed, 18 subtests passed`.
- Android local unit tests: `35 passed`, including the offline identity metadata test. This is not physical-device verification.
- Chromium offline-shell identity acceptance: `1 passed`. This does not establish full browser model inference.
- Clean installed-wheel CLI, SDK metadata, and authenticated loopback API identity returned the same VEKTALE Brain identity. Identity metadata is deterministic and available without a network connection. This check did not hardcode answers to natural-language Q&A.

## Actual final-wheel generation evidence

The fresh external installation ran the CLI with Feather 0.5B and produced a real rendered video, independently inspected using `ffprobe`:

- Local-only file: `%TEMP%\vektale-brain-generation-evidence-20261129\cli\f01383fc856a470b972f65dfbab39dff\final.mp4`.
- H.264 1280 x 720 at 24 FPS, AAC audio, 4.000 seconds, 514,030 bytes.
- SHA-256: `5d6a621a53ce1f0ffd5ebfff9f9e4a27dc809f874f2413b24b7f5ed4b169a315`.
- The generated media remains outside the repository and is excluded from the public candidate because redistribution rights have not been cleared.

## Incomplete generation acceptance

- The fresh installed-wheel Python SDK generation call did not finish before the harness's 2,400-second timeout. No SDK output artifact was produced. During the attempt, local Ollama reported the Feather process at 100% CPU. This does not prove a code defect or an external service fault, but it is a failed acceptance attempt, not a pass.
- The sequential harness stopped at that timeout before attempting authenticated API generation. Authenticated API identity was independently verified, but API video generation remains unverified.
- Therefore the release evidence claims a generated CLI video only. It does **not** claim successful clean-wheel SDK or API video generation. `research/installed-wheel-generation-evidence.json` preserves these distinct outcomes.

## Boundaries

- This 4-second result does not satisfy or imply the 15-second generation requirement.
- Prior Android/emulator, browser, and historical generation results are separately identified in Technical Report 001 and are not substituted for this final-wheel smoke test.
- Physical Android, iOS/Safari generation, matched 0.5B-vs-1.5B benchmarking, and production security remain unverified. The optional portable `llama-server` runtime path is not established here.
