# ADR 0001 (assets) — Scripted Blender props vs Tripo3D props

Status: accepted (owner decision 2026-11-21); amended 2026-12-06 (Tripo Studio MCP channel), 2026-12-27 (platform-bench is scripted) and 2026-12-29 (tvm and vehicles are scripted)

Date: 2026-11-21. Builds on platform ADR 0001
(Tripo3D for props) and platform ADR 0008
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
  size check is exact (±1 mm, `scripted_size_tolerance_m`). Each scripted prop declares its `front`.
- **Shape-heavy → Tripo3D** (`props/<id>.yaml`, `scripts/tripo/runner.ts`). The size check applies
  one uniform scale so the model's longest side equals the budget's longest side, then requires the
  other two sides within ±25% (`size_tolerance`). It fails only on wrong proportions and never
  scales per axis; the scale is recorded per prop as `uniformScale` in the manifest.
- A scripted prop has no `props/<id>.yaml`; the runner refuses it without any network call. Credits
  already spent on it stay in `raw/props/ledger.json` and count toward the 1,800-credit cap.

## Classification (owner, 2026-11-21)

| Prop | Path | Reason |
|---|---|---|
| sign-frame | Blender script | carries fixed-width sign textures (ASSET-09); Tripo task `b530c350` returned wrong proportions |
| psd-panel | Blender script | one door bay must equal the shell's `psd.door_pitch` (5.0 m) and `psd.height` (2.4 m), asserted |
| ticket-gate | Blender script | cabinet length must fit the shell's GATE-1/GATE-2 gate-line depth (3 m), asserted |
| escalator | Blender script | must meet the shell's 12 x 1.6 m ESC footprint and the 6.0 m platform-to-concourse rise, asserted; fits ESC-P1..P4 only |
| ratangga-middle | Blender script | doors must sit on the shell's PSD bays (pitch, count, opening asserted); see "Ratangga: hybrid" |
| ratangga-head | Blender script (composite: scripted body + scripted nose) | nose confirmed scripted 2026-12-04; see "Ratangga nose: scripted (confirmed)" |
| bench | Tripo3D | shape-heavy; proportions matter less than form |
| platform-bench (2026-12-27) | Blender script | a slab on four legs is no shape for a generator, and its measures are read off a photo; see "Studio batch 2" |
| tvm (2026-12-29) | Blender script | from 1.5 m the generated parts were not readable; see "Lesson from the TVM A/B" |
| vehicles (2026-12-29) | Blender script | the owner wants no generated model and no copy of one maker's car on the road; the viewer has to find wheels, glass and lamps by themselves, and each level is modelled anew instead of simplified. The people in and on them are the crowd figures, bent and dressed by script: no new model |

psd-panel, ticket-gate and escalator replaced their Tripo3D configs (never run, 0 credits). None of them has a placeholder any more.

## Escalator height (controller ruling 2026-11-21, option a)

The first budget, [12, 6.0, 1.6] overall, could not hold together with the shell's rise
(`levels.concourse_ffl` 6.0 - `platform_ffl` 0 = 6.0 m). The balustrades and handrails above the upper
landing add about 1 m. The budget is now [12, 7.0, 1.6] = rise 6.0 + `balustrade_height` 1.0. The incline
is 35 deg, which leaves 1.716 m landings inside the shell's 12 m ESC footprint. That EN 115-1 allows 35 deg
for rises up to 6 m is an `assumption` (not verified against the standard; the cited source only says
escalators typically rise at 30 or 35 deg). The rise, length and width are asserted against
`params/shell.yaml`.

The prop fits only the platform-level ESC-P1..P4. The concourse-level ESC-C1..C4 share the 12 x 1.6 m
footprint but climb `concourse_height + slab` = 5.5 m to the street. Resolved by platform decision 53
(2026-12-03): a scripted variant `escalator-concourse` (`variant_of: escalator`, budget [12, 6.5, 1.6]). At
the same 35 deg incline the run is 7.855 m, which leaves 2.073 m landings (min_landing 1.5). At the 30 deg
standard they would be 1.237 m, too short. 5.5 m is within the 6 m limit for 35 deg (same `assumption`). The
footprint is unchanged. The lift (LFT-1) and the street entrance stub are scripted too (dimension-critical:
shell void and ESC-C pair); 0 Tripo3D credits.

## Ratangga: hybrid (owner decision 2026-11-21, option 2)

The full-car Tripo3D task `59600f21` (ratangga-head, image_to_model, 50 credits, in the ledger) failed: after the
one uniform scale it measured 20 x 10.8 x 11.7 m against the 20 x 3.7 x 3.0 m budget, and it copied the
third-party "Le Minerale" ad wrap of the reference photo's car side into its texture. Its nose (the cab front)
looked right. So:

- **Both car bodies are Blender scripts** with one shared cross-section and one livery (`params/props.yaml`
  `ratangga`, `scripts/blender/ratangga.py`). A car body is dimension-critical: its doors must stop at the platform
  screen doors, so the door pitch, door count per train and door width are asserted against `params/shell.yaml`
  (`psd.door_pitch`, `psd.door_count_per_side`, `track.train_cars`) and the psd-panel `door_opening`.
  ratangga-middle is a plain scripted prop; its Tripo3D config (never run) is removed.
- **Only the head car's nose is generated**: `props/ratangga-head-nose.yaml`, image_to_model from a new
  front-only crop of the same Wikimedia original (cab front face, no body side, no ad), max 2 attempts, its own
  face budget (`config/budget.yaml` `parts.ratangga-head-nose`). Not run yet (owner approval needed).
- `scripts/compose.ts` joins the body and the nose into one prop with sub-nodes `ratangga-head-body` /
  `ratangga-head-nose`: rotation + one uniform scale (least squares on the rear-face width and height) + translation,
  never per axis; joint residuals (width, height, roof line) within `nose_fit_tolerance_m` (50 mm) and the
  composed length within 0.5%, or the build fails. The Tripo3D nose texture is repainted onto the scripted livery
  by a deterministic palette mapping (chosen over material reassignment by region, which would need a reliable
  segmentation of an unknown AI mesh; palette mapping keeps the texture detail and leaves glazing and lights alone).
- **Fallback**: a scripted nose (`nose: scripted`, or automatically while `raw/props/ratangga-head-nose.glb` is
  missing), so `make all` builds the head car before and without the live run.
- Manifest: generator `composite` with `parts.body` (blender-script) and `parts.nose` (tripo3d with its task ids,
  model, config hash, credits and attribution, or blender-script for the fallback).
- The ledger keeps task `59600f21` under `ratangga-head` (spent, counts toward the cap). Its config
  `props/ratangga-head.yaml` and crop `raw/reference/ratangga-head-front.jpg` are removed (in git history); the
  Wikimedia original `raw/reference/ratangga-head-original.jpg` and the nose crop left the tree on 2026-12-19 (platform
  decision 171: they show the operator's emblem and no build step reads them); `scripts/tripo/crop-reference.ts`
  downloads them again into git-ignored files.

Why hybrid rather than all scripted: the cab front carries the shape and surface detail that a scripted box
nose cannot (windscreen frame, lights, curved flanks); everything that has to line up with the station (length,
cross-section, doors) stays exact and scripted. Risk: the nose may again come back at wrong proportions; the fit
check then fails the build loudly and the scripted nose remains the fallback.

## Ratangga nose: scripted (confirmed, owner 2026-12-04)

Status: supersedes the generated-nose part of "Ratangga: hybrid". The head car's nose is a confirmed
**Blender script** part (`params/props.yaml` `ratangga-head.nose: scripted`); **Tripo3D is not used for train
parts**. Three Tripo3D tasks for the train failed, 150 credits in total:

| Task | Prop | Credits | Why rejected |
|---|---|---|---|
| `59600f21` | ratangga-head (full car) | 50 | 20 x 10.8 x 11.7 m after the uniform scale; copied the third-party ad wrap |
| `47052ad2` | ratangga-head-nose | 50 | fit residuals width +750, height -1069, crown +1356, roof +874 mm |
| `e095638d` | ratangga-head-nose (platform decision 54 retry) | 50 | crown +354 mm, roof +636 mm, composed length 23.16 m; cab face on a tall block taken from the photo's silver flank; MRT emblem and destination display carried into texture and mesh |

Both nose tasks are `rejected` in `raw/props/ledger.json` (reason recorded; credits count toward the cap); neither
raw model is committed. The single front-only crop invites the flank block: the photo is three-quarter, so the
generator reads the flank as volume. `props/ratangga-head-nose.yaml` (max_attempts 3, used up) and the `tripo`
path in `scripts/compose.ts` stay as the record and as tested code; no further nose run without a new owner
decision. Cab detail (windscreen, headlights, roof curve) is refined in the Blender script instead, 0 credits.

## Amendment: Tripo Studio MCP channel (owner 2026-12-06)

Status: accepted (platform decisions 55, 82, 83, 84). Adds a second Tripo channel next to the API runner;
the classification above is unchanged and narrowed below.

- **Channel.** Tripo Studio, driven from a Claude Code session in this repo through the Tripo Studio
  MCP server (OAuth to the owner's Studio account; no key in any file). Studio credits are a separate
  balance from the API credits: Studio tasks are recorded in the same ledger with `channel: studio`
  and do **not** count toward the API cap (`capCredits`); they count toward `studioCapCredits`
  instead, and the owner sets a cap per session before the first generate.
- **Classification.** Tripo (either channel) only for **free-standing, shape-heavy props** (bench,
  TVM, waste bin, planter, service booth, extinguisher cabinet) and the **crowd figures** (generic
  commuters, no faces or logos). **Never train parts** (see "Ratangga nose: scripted") and **never
  dimension-critical props** (anything that meets the shell's geometry: PSD, gates, escalators, lift,
  entrance, sign frames). Those stay Blender scripts.
- **Inputs** (platform decision 82): text prompts or the owner's own images only; no third-party photos.
  The Studio channel currently takes text prompts only.
- **Config and intake.** `props/<id>.yaml` with `channel: studio` records the prompt verbatim, the Studio
  model label, the MCP request settings, the face budget, a reference credit estimate and
  `max_attempts` (≤ 2, decision 84). After a generate the model is exported as a triangle GLB and
  `scripts/tripo/studio.ts intake` saves it as `raw/props/<id>.glb` (Git LFS) and appends a ledger
  entry: channel, task id, idempotency key, model, settings, credits, date, config hash (sha256 of
  tool, model, prompt and settings). `make all` reads only committed files; generation is never part
  of it. The size check is the existing one (one uniform scale, other sides within ±25%).
- **Licence** (decision 82): Studio outputs on a paid plan are owned by the user and ship under
  CC BY 4.0 (`LICENSE-docs`) like the other assets.

### Lesson from the TVM A/B (owner 2026-12-06)

Same prompt, two Studio models, both optimised by `make optimize` with 1024/512/256 px textures:

| Variant | Studio model | Raw | After optimize | Credits | Result |
|---|---|---|---|---|---|
| `tvm-a` | H3.5 Preview HD (detailed, face_limit 500k, 4K) | 472,744 tris | 5,998 / 2,998 / 1,198 | 70 | **rejected**: crumpled, foil-like shading at every LOD after 98.7% decimation (also without the normal map, so it is the geometry) |
| `tvm-b` → `tvm` | P2.0 Smart Mesh (triangles, face_limit 25k, 4K) | 23,320 tris | about 10,000 at LOD0 | 115 | **picked**: clean shape at every LOD; by script (`texture_edits`, `make optimize`): three illegible pseudo-text marks painted out, mirror-metal flat panels repainted as satin painted steel |

Rule for Studio props: **use P2.0 Smart Mesh with `face_limit` close to the final face budget**. H3.5
HD output does not survive decimation to browser budgets (thousands of triangles). Both models
ignored the 0.6 m depth in the prompt (about 0.95 m), so the size check stays the gate. A Smart Mesh
output is already near its simplification floor: budget at or above about 40% of `face_limit`.

**tvm is scripted since 2026-12-29** (owner, batch A10: "like a toy"). From 1.5 m the generated machine had an empty screen, readers that
melted into each other and a black blot over its tray, and its three maps were most of its 779 KB. The scripted one
(`scripts/blender/fittings.py`, `params/props.yaml`) keeps its box, because its shadow is baked into the floor, and says by its parts what it is:
a word, a lit screen, slots, keys. The raw model is gone; both configs stay as the record of the A/B (`props/tvm-a.yaml`, `props/tvm-b.yaml`),
and the ledger keeps both tasks.

### Studio batch (platform decision 84, 2026-12-06)

Eight text prompts, P2.0 Smart Mesh, triangles, `face_limit` 2x the face budget, `texture_quality` standard (2K),
Remove Lighting + PBR; 9 tasks, 1,035 Studio credits recorded at 115 each (owner to confirm the real charges).

| Prop | Task | Result |
|---|---|---|
| crowd-office / -hijab / -student / -elder | `01a24c4c-1cc8`, `01a24c4c-23f6`, `01a24c4e-7bda`, `01a24c4e-873a` | shipped; 1,500 / 600 / 200 LOD targets (`propOverrides` `simplify.ratios`), 512 / 256 / 128 px. A dark slit in the back of crowd-elder's shirt was no hole but the trousers beside it in the picture, over which the simplifier had pulled the edge of the shirt: `mesh_edits` moves the texture coordinates back (2026-12-29) |
| waste-bin attempt 1 | `01a24c50-0ce9` | **rejected**: lidded crate with handles, 0.78 x 0.95 x 0.52 m (1.30 x on X and Z) |
| waste-bin attempt 2 | `01a24c52-4ce0` | shipped (prompt: slim, no lid, no handles) |
| planter, service-booth, extinguisher-cabinet | `01a24c50-1758`, `01a24c51-0ce9`, `01a24c52-61eb` | shipped; booth "2.5 m" pseudo-text and the extinguisher label's glyph row painted out (`texture_edits`) |

Lessons: Studio again ignored stated widths and depths (bins and cabinets deeper, figures wider with arms off the
body, the planter's canopy wider than its pot), so the planned budget sizes were revised to the generated
proportions where the shape was right (each revision is an `assumption` in `config/budget.yaml`; owner to confirm).
Plan the budget size as the overall box including canopies, arms and bags. The figures' LOD2 (Permissive, 200
triangles) smears the texture across UV seams; LOD0/LOD1 are clean.

### Studio batch 2 (platform decisions 85/86, 2026-12-07)

Same settings; 4 tasks, 460 Studio credits recorded at 115 each (owner to confirm the real charges).

| Prop | Task | Result |
|---|---|---|
| platform-bench attempt 1 | `01a25065-0a51` | **rejected**: four 0.45 m seats instead of three; noisy perforation |
| platform-bench attempt 2 | `01a25083-9f5c` | shipped (prompt: "exactly three seats ... each about 0.6 m wide"); 1.80 x 0.91 x 0.70 m. In use until 2026-12-27, for its last day without the backrests |
| crowd-casual, crowd-woman-casual | `01a25065-1495`, `01a25065-2048` | shipped; crowd LOD targets. crowd-woman-casual has the tote's shoulder strap but no bag body |

Lessons: Studio does not count seats from "3 seats" alone; state the count twice and the per-seat width. It also
drops small carried objects (the tote) while keeping their straps; check carried items from all sides.

**platform-bench is scripted since 2026-12-27** (owner). A photo of this platform shows the real bench: one flat steel slab on
four square legs, no backrest, no separate seats
([RailTravel Station](https://railtravelstation.com/mrt-jakarta-bundaran-hi-to-lebak-bulus-grab-by-ratangga-train/), taken on
30 March 2019). It is not a free photo: a source of facts only, not in this repo. `params/props.yaml` says how each measure was read
off it. The generated model, its config and the script that cut its backrests off are gone; the ledger keeps the two tasks.

### Studio batch 3 (owner 2026-12-08)

Same settings; 1 task, 115 Studio credits recorded (owner to confirm the real charge); no retry allowed.

| Prop | Task | Result |
|---|---|---|
| crowd-wheelchair | `01a255b7-43aa` | shipped; 0.73 x 1.30 x 1.15 m; crowd LOD targets (LOD2 floor 323). Bald head, no face detail. Rear wheels were single-sided zero-thickness discs (far wheel culled): closed into 30 mm slabs by `mesh_edits` (2026-12-16) |

Lesson: a figure with a vehicle is longer front to back than wide, so it needs `orientation.longAxis: z`
(the default check expects the long side along X).

## Consequences

- Positive: dimension-critical props fit the shell and signage exactly, rebuild for free, and are
  reviewed as code; Tripo3D credits go to props that need a modelled shape.
- Negative: scripted props look plainer than AI meshes (no texture detail); each new scripted prop
  needs a builder and parameter entries.
- The 30 credits of task `b530c350` are sunk.
