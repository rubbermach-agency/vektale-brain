# Procedural world example

`world.json` is a human-editable example of the renderer-independent environment format. Generate equivalent metadata in Python with `generate_environment("temperate", seed=17, parameters={"density": 0.8})` from `vektale.world`. Generation is deterministic for a family and seed. Each ordered layer has depth and a normalized parallax factor (0 is fixed to camera, 1 follows at scene speed). This metadata currently does not render assets itself.

Asset registries are explicit local allowlists: register an ID, root-relative file, media type, license identifier, and optional attribution. The loader has no URL/network capability and rejects paths outside its root and files above the configured byte limit. Only add assets whose license permits your intended distribution. Preserve the upstream license and attribution in the registry and in shipped notices. The bundled example uses no third-party artwork, so no external asset license is implied.
