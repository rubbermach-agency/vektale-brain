# VEKTALE I Public Research Preview — Installation and privacy

This locally staged preview has several distinct applications, each with different prerequisites. See `brain/README.md`, `android/README.md`, and `web/README.md` for current commands and feature boundaries. Do not assume feature parity.

## Browser preview

Serve `web/` from localhost or HTTPS, then open `web/index.html` in a supported desktop browser. The included smoke evidence is desktop Chromium and covers deterministic template planning, browser recording, app-shell offline reload and history persistence. Optional model downloads and their offline reuse are not verified by the staged smoke. No iOS/Safari generation claim is made.

## Android preview

The APK in `android/` is debug-signed. Install using the command in `android/README.md`. Evidence is Android 13 x86_64 emulator only. Model weights and system TTS voices are not included. Do not redistribute as a production-signed app.

## Standalone Brain

Create a Python 3.10+ virtual environment and install the local wheel from `brain/`. Local inference requires separately installed/configured Ollama with Feather or the explicitly documented experimental llama-server option. Rendering uses user-managed external FFmpeg. Do not bundle the developer's GPL-enabled binary. SDK, CLI, API and clean-install evidence are documented in the Brain acceptance note.

## Privacy and network

Local inference can run without mandatory cloud inference once model/runtime assets are installed. Connected research and asset discovery contact third-party providers. First-time setup can download model and runtime files. Browser optional model/runtime paths use external publishers/CDNs. Review provider privacy notices before enabling connected operations. Generated content and experience data are stored under the configured local output/profile location. The loopback API is for a trusted local user only, not Internet exposure.
