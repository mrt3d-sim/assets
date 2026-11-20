# Setup (MacBook, this repo only)

> Concept/demo — not an official MRT Jakarta product; data simulated.

Whole-system setup lives in `../platform/docs/SETUP-MACBOOK.md`. This page covers `assets` alone.
Clone location: `~/code/mrt3d-sim/assets` is the recommended default, but any sibling folder of `platform` works.

Assets are build-time only. You do not need any of this just to run the demo; the `viewer` reads
committed outputs.

## Prerequisites

1. Homebrew, Node 26, pnpm 11.9.0, Python 3: `brew install node pnpm python`. Node must be >= 26.13.1 (`node --env-file-if-exists` and native TypeScript type stripping are used).
2. Blender 5.3.0, for rebuilding (headless use only): `brew install --cask blender`. Verified with
   `blender -b --version`: `Blender 5.3.0 (hash 02f0899d78e3 built 2026-11-10 01:31:21)`. Override the
   binary with `make shell BLENDER=/path/to/blender`.
3. Git LFS 3.8.1: `brew install git-lfs && git lfs install`. `.gitattributes` carries the LFS patterns (including `*.ttf`, `*.otf`).
4. Project dependencies, exact-pinned in `package.json` (no global installs): `pnpm install --frozen-lockfile`. This provides gltf-transform CLI/core/functions/extensions 4.5.1, meshoptimizer 1.3.0, ajv 8.20.0, yaml 2.9.1, @resvg/resvg-js 2.6.2, opentype.js 2.0.0, @dotlottie/dotlottie-js 1.10.0, typescript 7.0.2, @types/node 26.6.6.
5. Barlow SemiBold font (OFL) is vendored in `vendor/fonts/`; re-fetch with `bash scripts/fetch-font.sh` (pinned google/fonts commit, sha256 verified).

## Steps

```bash
cd ~/code/mrt3d-sim        # or any folder that also holds the platform clone
gh repo clone mrt3d-sim/assets
cd assets
cp .env.example .env     # fill TRIPO_API_KEY only after owner approves the purchase
```

## Run (planned — Phase 1)

```bash
make shell      # headless Blender: work/shell.params.json -> work/raw/shell.glb (ASSET-01)
make all        # shell + signage + splash + optimize + budget + manifest from committed raw inputs
make budget     # fail on > 40 MB payload or over-budget props
```

No pipeline code exists yet; these commands arrive in Phase 1.
