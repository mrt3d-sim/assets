# ADR 0001 (assets) — Scripted Blender props vs Tripo3D props

Status: accepted (owner decision 2026-11-21)

Date: 2026-11-21. Builds on [platform ADR 0001](../../../platform/docs/decisions/0001-ai-3d-tool.md)
(Tripo3D for props) and [platform ADR 0008](../../../platform/docs/decisions/0008-headless-blender-shell.md)
(headless Blender shell).

## Context

Platform ADR 0001 sends every prop to Tripo3D. The first two live props showed where that stops working:

- **Tripo3D ignores exact proportions in prompts.** Task `b530c350-67c2-4848-9cde-fb26186236d2`
  (sign-frame, 30 credits, success) asked for a 2.0 x 0.6 x 0.06 m sign frame and returned a
  0.875 x 1.0 x 0.205 m near-square panel. No uniform scale can fix that (Y would be 3.3 x and Z
  6.8 x the budget after scaling the long side), so the size check failed. The raw model was not
  committed; the ledger keeps the task as spent.
- **Dimension-critical props must match station geometry.** A sign frame carries scripted sign
  textures of fixed width (ASSET-09); PSD panels, ticket gates and escalators meet the shell's
  door pitch, gate lines and escalator openings (`params/shell.yaml`). A prop that is "roughly"
  the right shape at the wrong proportions does not fit.
- **Scripted props cost 0 credits and are deterministic.** Same parameter file in, same glTF out
  (NFR-21), like the shell; Tripo3D generation is neither and is never part of `make all`.
- Tripo3D is good at **shape-heavy** props whose exact proportions matter less than their form:
  the bench (task `b3e07384`, done) passed the proportion check, and the Ratangga head and middle
  cars are planned there.

## Decision

- **Dimension-critical → Blender script.** `scripts/blender/props.py` builds the prop exactly to its
  `config/budget.yaml` size, with every other dimension in `params/props.yaml` (sourced or
  `assumption`). One script, one builder function per prop. Manifest generator `blender-script`; the
  size check is exact (±1 mm, `scripted_size_tolerance_m`). sign-frame is the first; escalator,
  ticket-gate and psd-panel are expected to follow as builders in the same script.
- **Shape-heavy → Tripo3D** (`props/<id>.yaml`, `scripts/tripo/runner.ts`). The size check applies
  one uniform scale so the model's longest side equals the budget's longest side, then requires the
  other two sides within ±25% (`size_tolerance`). It fails only on wrong proportions and never
  scales per axis; the scale is recorded per prop as `uniformScale` in the manifest.
- A scripted prop has no `props/<id>.yaml`; the runner refuses it without any network call. Credits
  already spent on it stay in `raw/props/ledger.json` and count toward the 1,800-credit cap.

## Consequences

- Positive: dimension-critical props fit the shell and signage exactly, rebuild for free, and are
  reviewed as code; Tripo3D credits go to props that need a modelled shape.
- Negative: scripted props look plainer than AI meshes (no texture detail); each new scripted prop
  needs a builder and parameter entries.
- The 30 credits of task `b530c350` are sunk.
