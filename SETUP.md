# Setup (MacBook, this repo only)

> Concept/demo — not an official MRT Jakarta product. All operational data is simulated.

No access to `platform`? The README's Run it steps are enough.

Whole-system setup lives in the private companion repo `platform` (members only). This page covers `assets` alone.
Clone location: `~/code/mrt3d-sim/assets` is the recommended default, but any sibling folder of `platform` works.

Assets are build-time only. You do not need any of this just to run the demo; the `viewer` reads
committed outputs.

## Prerequisites

1. Homebrew, Node, pnpm 11.9.0, Python 3: `brew install node pnpm python`. Node 24.2 or newer; `.nvmrc` pins 26.
2. Blender 5.3.1, for rebuilding (headless use only): `brew install --cask blender`. Verified with
   `blender -b --version`: `Blender 5.3.1 (hash 6dba84d904e6 built 2026-12-08 01:43:02)`. Override the
   binary with `make shell BLENDER=/path/to/blender`.
3. Git LFS 3.8.1: `brew install git-lfs && git lfs install`. `.gitattributes` carries the LFS patterns (including `*.ttf`, `*.otf`).
4. Project dependencies, exact-pinned in `package.json` (no global installs): `pnpm install --frozen-lockfile`. This provides gltf-transform CLI/core/functions/extensions 4.5.1, meshoptimizer 1.3.0, ajv 8.20.0, yaml 2.9.1, @resvg/resvg-js 2.6.2, opentype.js 2.0.0, @dotlottie/dotlottie-js 1.10.0, typescript 7.0.2, @types/node 26.6.6.
5. Archivo SemiBold and Archivo Condensed SemiBold (SIL OFL 1.1) are vendored in `vendor/fonts/`; re-fetch with `bash scripts/fetch-font.sh` (pinned Omnibus-Type/Archivo commit, sha256 verified). The mark wordmark uses SemiBold; sign lettering uses SemiBold, Condensed for text of three or more characters.

## Steps

```bash
cd ~/code/mrt3d-sim        # or any folder that also holds the platform clone
GIT_LFS_SKIP_SMUDGE=1 git clone https://github.com/mrt3d-sim/assets   # the big files follow below
cd assets
cp .env.example .env     # optional: only for make props, after owner approves credits
```

## Run

```bash
git lfs install && git lfs pull   # fetch binaries (dist/, raw/, vendor/)
pnpm install --frozen-lockfile
make all        # params, shell, placeholders, signage, splash, logo, optimize, manifest, budget
make check      # validate dist/manifest.json and the budget (no Blender needed)
```

`make all` needs only this repo (no `../platform`). `.env` is needed only for `make props` (Tripo3D, owner-approved credits).

## Exact versions

Blender 5.3.1, Node 26 (`.nvmrc`), pnpm 11.9.0, Git LFS 3.8.1, gltf-transform 4.5.1, ktx2-encoder 0.6.0, sharp 0.35.5.
