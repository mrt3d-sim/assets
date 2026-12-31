# assets

Scripted 3D/animation asset pipeline for a 3D simulation of an MRT Jakarta station.
Concept/demo — not an official MRT Jakarta product. All operational data is simulated.

## Purpose

Public repo. Its `dist` goes into the image of `viewer`.

Produce the Bundaran HI station shell, props, signage and Lottie splash as optimized glTF plus a JSON
manifest, rebuilt entirely by script (NFR-21). `viewer` consumes the output; nothing runs at demo time.

## Stack

Blender headless Python scripts (`blender -b --python`) + gltf-transform CLI, Git LFS for binaries.
No app framework (spec §6, ADR 0008). Tripo3D (ADR 0001) is called by script for props only.
Python is allowed here only as Blender/Lottie scripting; no Go, no Rust, no web framework.

## Commands

All implemented. Dimension-critical props, both train cars included, are scripted (Blender). Shape-heavy props use
committed Tripo3D models (`raw/props/*.glb`): bench (stands nowhere, the tests use it as their sample),
waste bin, planter, service booth, extinguisher cabinet and the crowd figures. The Tripo3D head-car nose was rejected; the nose is scripted.

- `make shell` — run the Blender script on `params/shell.yaml`, export raw shell glTF (ASSET-01, ASSET-02). Bakes zone by zone; after a stop the same command goes on after the last finished zone
- `make dry-run` — all of `make shell` but the light, about a minute: per zone what moves against `dist/` and how long a bake would take. It cannot bake
- `make props` — run recorded Tripo3D generation configs (ASSET-03); not part of the rebuild
- `make scripted-props` — Blender: dimension-critical props (sign-frame, psd-panel, ticket-gate, lift, escalator, platform-bench, tvm, ratangga-middle, ratangga-head body + scripted nose parts) from `params/props.yaml`, then `scripts/compose.ts` joins ratangga-head = body + nose (Tripo3D nose if `raw/props/ratangga-head-nose.glb` exists). Before them the vehicles for the road, from `params/vehicles.yaml`, when that or their script has changed
- `make signage` — scripted textured sign planes from text/SVG (ASSET-09)
- `make splash` — generate `splash-light.lottie` + `splash-dark.lottie` from the original project mark (ASSET-08)
- `make logo` — render the header project mark `dist/brand/logo-{light,dark}.png` (ink + accent per DESIGN Identity) and the organisation avatar `dist/brand/avatar-500.png`
- `make characters` — copy the finished files of the character from `raw/characters/` to `dist/characters/`; how they are used: `src/characters/oc-01/README.md`
- `make optimize` — gltf-transform stage: decimate, meshopt/Draco, KTX2, LOD (ASSET-04). Starts the bake when a source of the shell is newer than `work/raw/shell.glb`, as after a pull: look with `make -n optimize`
- `make budget` — fail if initial payload > 40 MB or a prop exceeds its face budget (ASSET-05)
- `make manifest` — write and validate the output manifest (ASSET-07)
- `make all` — params, shell, placeholders, scripted-props, signage, splash, logo, characters, optimize, manifest, budget from committed inputs (`DIST=` overrides `dist`)
- `make check` — validate committed manifest and budget, no Blender
- `make test` — unit tests. A test can never start a shell bake (half an hour or more): `make shell` refuses under a test, and the shell tests
  read `work/raw/shell.glb` or `SHELL_GLB=<path>`; run `make shell` first after a change of the shell. Heavy files, with short Blender runs:
  `tests/shell.test.ts`, `tests/bake.test.ts`, `tests/optimize.test.ts`, `tests/scripted.test.ts`, `tests/placeholders.test.ts` and `tests/vehicles.test.ts`
  (three minutes). When several sessions run on one machine, only one of them may run these, `make test`, `make all` or `make reproducible` at a time. The other test files are light.
- `make test-characters` — the Python scripts that made oc-01 (`src/characters/oc-01/oc01/`); `PYTHON=` must have its `requirements.txt`
- `make reproducible` — two clean `make all`, manifests must match (NFR-21); bakes twice, by hand only
- `bash ../platform/scripts/check-secrets.sh .` — run before every commit

## Contracts

- Output set: optimized `.glb` files, light + dark `.lottie` splash and `manifest.json` under `dist/`; the binaries are Git LFS tracked, `manifest.json` is plain text.
- Manifest (ASSET-07): per asset path, bytes, triangle count, LOD levels, provenance (reference URLs, generator). `viewer` loads only from the manifest.
- No HTTP/AMQP surface; nothing in `../platform/contracts` applies except the manifest schema, which lives here in `schema/`.
- Standalone/mock mode: the pipeline runs alone from committed raw inputs and needs no backend or other repo. Blender is required only to rebuild, not to run the demo.

## Rules

- No credentials in any file, commit or prompt. Tripo3D key comes from the environment (`.env.example` lists names only).
- Public sources only; no internal systems, no credentials. Reference data only from public https://www.jakartamrt.co.id or https://bisnis.jakartamrt.co.id (decision 127), other cited public sources, or the owner's own photos.
- No MRT Jakarta logo: the splash and header marks are the original "MRT3D Sim" project mark.
- The "Tentang Stasiun" description and its Metromini integration are not used for Bundaran HI.
- Every parameter has a source URL or an `assumption` note (ASSET-02).
- The character oc-01 (`raw/characters/`, `dist/characters/`) is the owner's own and under no licence of this repository. His originals, every `.blend`, his large pictures
  and the movement recordings are never committed; only the finished files are. No two-finger sign and no fist, in no clip, picture or test.
- No manual Blender or After Effects step, ever. If a step cannot be scripted, stop and ask.
- Disclaimer "Concept/demo — not an official MRT Jakarta product; data simulated.": the apps show the
  disclaimer bar over the splash (DESIGN 'Splash'); never bake it into the .lottie (NFR-10).
- One framework only (Blender + gltf-transform). Go in `simulator` and `api`; Rust in `cms` and `auth`; neither here. No frontend code.
- Conventional Commits, one logical change each, no `Co-Authored-By`.
- Changes reach `main` by a pull request (owner, 2026-12-24), which replaces "push to `main`" in older rules: one branch per topic; `gh pr create --assignee @me` with what, why, evidence and before/after; an independent reviewer agent comments and its findings are mended; with green CI a merge commit, then the branch is deleted. Small useful PRs, never a force-push; on conflicts merge `main` into the branch.
- Run `bash ../platform/scripts/check-secrets.sh .` before every commit.
- Do not buy Tripo3D or spend credits without owner approval in `../platform/docs/PROGRESS.md`.

## Requirements

Docs (private companion repo `platform`, members only): `../platform/docs/PRD.md`, `../platform/docs/ARCHITECTURE.md`,
`../platform/docs/decisions/0001-ai-3d-tool.md`, `../platform/docs/decisions/0008-headless-blender-shell.md`,
`../platform/docs/DESIGN.md` (splash spec).

- ASSET-01 (P1): shell generated by headless Blender script, one command, no manual step
- ASSET-02 (P1): shell dimensions from one parameter file; each value sourced or `assumption`
- ASSET-03 (P1): props generated with Tripo3D by script, configs recorded
- ASSET-04 (P1): gltf-transform optimization stage (decimate, meshopt/Draco, KTX2, LOD)
- ASSET-05 (P1): budget check fails build at > 40 MB payload or prop over face budget
- ASSET-06 (P1): binary sources and outputs in Git LFS
- ASSET-07 (P1): JSON output manifest with bytes, triangles, LODs, provenance
- ASSET-08 (P1): scripted Lottie splash packaged as dotLottie, no After Effects
- ASSET-09 (P1): signage as scripted textured planes, not AI meshes
- ASSET-10 (P1): provenance recorded per asset; nothing from internal MRT sources
- ASSET-11 (P2): Dukuh Atas (interchange) shell and props via the same pipeline
- ASSET-12 (P3): low-detail line overview assets

NFRs: NFR-02 (payload ≤ 40 MB), NFR-01 (60 fps budget, with viewer), NFR-10 (disclaimer on splash),
NFR-11 (splash ≤ 300 KB, reduced-motion frame), NFR-12 (data provenance), NFR-13 (no credentials),
NFR-14 (public, hosted), NFR-16 (one framework), NFR-17 (README + SETUP, standalone), NFR-18 (CI gates),
NFR-21 (reproducible assets).
