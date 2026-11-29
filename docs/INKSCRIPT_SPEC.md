# INKScript v1/v2 specification

This is a top-level entry point; the maintained full description is [`docs/inkscript.md`](docs/inkscript.md) and its canonical shape is [`docs/scene-ir.md`](docs/scene-ir.md).

INKScript v1 remains UTF-8 JSON stored with a `.ink` suffix and is a Scene IR v1 object. V2 is opt-in: setting `version` to `2` enables the declarative camera, references/definitions, action, transition, style, audio and effects fields described by [`docs/scene-ir.md`](docs/scene-ir.md). V1 examples and their meaning are unchanged. Parse/validate using `inkscript.load(path)` or `inkscript.parse(text)` where supported; the reference validator is `python tools/validate_scene.py` for JSON scenes.

Required core fields: format (`vektale-scene`), integer version (`1` or opt-in `2`), non-empty id/name, canvas width/height/fps/duration, and ordered layers with `id`, `name`, `visible`, `locked`, and objects. Current primitive renderable types are `rect`, `ellipse`, polygonal `path`, and `text`. Object transforms and keyframes support x/y/rotation/scaleX/scaleY/opacity; v2 camera tracks support x/y/zoom/rotation. Easing is linear, step or smoothstep (`easeInOut`). Colors are hex RGB/RGBA.

No shell execution, code expressions, imports, network fetching or arbitrary asset paths are represented by the language. V2 is declarative metadata, not a guarantee of renderer support or a prompt-to-video language model. Camera center/zoom semantics and relative asset limits are defined in the Scene IR spec.

Examples and executable validators: `examples/bouncing-dot.ink`, `python tools/validate_inkscript.py examples/bouncing-dot.ink`, `python tools/render_inkscript.py examples/bouncing-dot.ink preview.svg --time 1`.
