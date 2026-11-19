# Setup (MacBook, this repo only)

> Concept/demo — not an official MRT Jakarta product; data simulated.

Whole-system setup lives in `../platform/docs/SETUP-MACBOOK.md`. This page covers `assets` alone.
Clone location: `~/code/mrt3d-sim/assets` is the recommended default, but any sibling folder of `platform` works.

Assets are build-time only. You do not need any of this just to run the demo; the `viewer` reads
committed outputs.

## Prerequisites

1. Homebrew, Node.js LTS, Python 3 (`brew install node python`).
2. Blender, for rebuilding (headless use only): `brew install --cask blender`.
3. Git LFS: `brew install git-lfs && git lfs install`.
   **Owner action:** git-lfs was not installed on the machine where this skeleton was created.
   `.gitattributes` already carries the LFS patterns; install git-lfs before committing any binary,
   otherwise binaries land in plain git.
4. gltf-transform CLI: `npm install -g @gltf-transform/cli` (or run via `npx`).

## Steps

```bash
git clone git@github.com:mrt3d-sim/assets.git ~/code/mrt3d-sim/assets
cd ~/code/mrt3d-sim/assets
cp .env.example .env     # fill TRIPO_API_KEY only after owner approves the purchase
```

## Run (planned — Phase 1)

```bash
make all        # shell + signage + splash + optimize + budget + manifest from committed raw inputs
make budget     # fail on > 40 MB payload or over-budget props
```

No pipeline code exists yet; these commands arrive in Phase 1.
