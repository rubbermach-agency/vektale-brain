# Scene IR v1/v2 specification

This root entrypoint points to the full versioned contract at [`docs/scene-ir.md`](docs/scene-ir.md), structural schema at [`schema/scene-ir.schema.json`](schema/scene-ir.schema.json), and reference validator at [`tools/validate_scene.py`](tools/validate_scene.py). Scene IR is JSON, UTF-8, renderer-independent and has no executable expressions.

Core v1 document: `format: "vektale-scene"`, `version: 1`, stable `id`/`name`, a canvas with integer width, height, fps and positive seconds duration, and ordered layers. Existing v1 semantics and examples remain unchanged. Version 2 is explicit and adds declarative definitions/instances, camera tracks, layer depth/parallax, action timeline, transitions, styles, audio and effects. Camera x/y is world-space center (canvas center by default), zoom defaults to positive 1, and rotation is degrees. See the full v2 contract and migration notes in [`docs/scene-ir.md`](docs/scene-ir.md) and [`examples/scene-ir-v2-camera.json`](examples/scene-ir-v2-camera.json).

The Python validator checks finite values, bounds/ranges, identifiers, v2 references, camera/action/audio timing, and keyframe semantics. Unknown extension fields remain safe opaque data; v2 does not imply renderer support. These declarative constructs do not provide arbitrary asset fetching, code execution, or complete audio mixing.

Test: `python tools/validate_scene.py examples/moving-square.json`. A malformed scene must fail validation before media rendering. Export additionally caps side length at 4096, frames at 3600, total raster pixel-work at one billion and total objects at 1000 to avoid unbounded local resource use.
