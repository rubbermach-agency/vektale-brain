# Release review: owner-approved Brain and research candidate

Review date: 29 November 2026. The owner approved VEKTALE I publication as a Public Research Preview subject to final exact-file review. This directory has not been uploaded. The public candidate is deliberately limited to the standalone Brain wheel, first-party scoped SDK/INKScript material, documentation, model/system card, and Technical Report 001.

## Exact release boundary

- The wheel is rebuilt from the final source and inventoried by `brain-wheel.spdx.json`; it contains no model weights, native runtime binaries, FFmpeg, OS speech binaries, screenshots, generated videos, or recorded audio adaptation.
- The recorded CC-BY-SA audio adaptation with uncertain author metadata is excluded by package allowlist. Third-party SVG assets retain their original license files and attribution.
- Optional pip extras are not bundled. External inference, rendering, and model prerequisites are separately documented. The SBOM covers the exact wheel payload and direct wheel metadata, not a resolved transitive dependency installation.
- The consumer application is proprietary and excluded. Android debug APK, browser application, Windows application binaries/source, screenshots, and example media remain outside the publication candidate.
- The Python API is a trusted localhost interface only. No credentials, private infrastructure, or private source is intended in the candidate.
- Final-wheel smoke evidence is bounded: CLI video generation passed; SDK video generation exceeded the 2,400-second harness timeout; authenticated API identity passed independently, but API video generation was not reached. See `brain/ACCEPTANCE.md` and the sanitized evidence record.

## Security and provenance review

- The wheel SBOM rejects native/model binary suffixes and enumerates each exact archived file hash.
- The final candidate is scanned for embedded credentials and prohibited payload extensions before its inventory is emitted.
- Model/runtime URLs and hashes are documented, but model and native runtime files are not bundled or claimed as newly trained Rubbermach weights.
- No comprehensive penetration test, vulnerability audit, or transitive optional-dependency clearance is claimed.

## Remaining release gates

1. Owner reviews and confirms the exact `PUBLICATION-CANDIDATE/release-inventory.json` and `SHA256SUMS.txt`.
2. Owner confirms the proposed GitHub/Hugging Face account and repository names.
3. Owner gives explicit final upload authorization. No public upload may occur before that confirmation.

Application binaries, unresolved consumer-app terms, physical-device acceptance, iOS/Safari evidence, and per-item example-media rights do not block this narrower Brain/research publication.
