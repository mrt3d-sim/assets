# gltf-transform, budget and manifest

- Optimization is `gltf-transform` CLI calls from `make optimize`; settings live in a committed config, not in shell history.
- Rebuild starts from committed raw inputs (Git LFS). Tripo3D generation is not deterministic and is never part of `make all`.
- Budgets (NFR-02, ASSET-05): initial payload ≤ 40 MB, per-prop face budget, sign textures ≥ 256 px per metre of sign width (`proposed`). The budget script exits non-zero on breach.
- Manifest (ASSET-07) lists path, bytes, triangles, LOD levels, provenance for every output; validate it against a schema in CI.
- Splash (ASSET-08): ≤ 300 KB `.lottie`, ≤ 3 s, static reduced-motion frame. The splash must NOT contain the disclaimer; it is an HTML bar in each app (DESIGN.md, NFR-10).
- Binaries (`*.glb`, `*.gltf` bins, `*.ktx2`, `*.png`, `*.jpg`, `*.blend`, `*.lottie`, `*.fbx`) go through Git LFS (`.gitattributes`).
