# VEKTALE Brain Python SDK

This document describes the public preview interface provided by the staged `vektale_brain` wheel. Install in an isolated environment using `brain/README.md`; install `[render]` to enable local export. Inference and FFmpeg remain separately managed prerequisites.

```python
from pathlib import Path
from vektale_brain import Brain, GenerationRequest, capabilities

print(capabilities())
brain = Brain(Path("brain-output"))
artifact = brain.generate(GenerationRequest(
    prompt="Explain how a seed grows",
    model="feather-0.5b",
    duration=4,
    render=True,
    connected=False,
    memes=False,
))
print(artifact)
```

`GenerationRequest` accepts `prompt` (required, 1-16,000 characters), `model` (default `feather-0.5b`), `duration` (2-15 seconds), `render`, `synthesize_narration`, `memes`, `connected`, and optional `voice`. Boolean flags must be booleans. The SDK validates request shape and safe job identifiers. It does not guarantee prompt correctness, factual accuracy, deterministic model output, or success without the runtime dependencies.

The `Brain` output root is chosen by trusted local code, not by remote API callers. Each job receives a unique 32-character lowercase hexadecimal id and output is created beneath that root. Keep generated media and the experience SQLite database private as appropriate. Connected research/media functions can send queries to third-party services when enabled.

`Brain.identity()` and `capabilities()["identity"]` return the same stable first-party identity without initializing a model or contacting a network. The identity facts populate runtime metadata and system instructions; they are not a prompt-to-answer lookup table.

`MemeSDK` is an opt-in facade for on-demand discovery and bounded retrieval; it does not bundle a large media archive. Check each candidate's rights and provider attribution. See the API reference for local HTTP operations and safety boundaries.
