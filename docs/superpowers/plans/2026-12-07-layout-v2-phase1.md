# Layout v2 phase 1 (geometry only) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Rebuild the Bundaran HI shell to the 400 × 20 m box, 8 m / 10 m rises, entrances A–F as side passages, a central paid area with gates at both ends, two ticket offices, amenities, retail, and a south scissors crossing, keeping the 20 facility IDs.

**Architecture:** All numbers live in `params/shell.yaml` (each sourced or `assumption`); `scripts/blender/shell.py` turns them into geometry. Open concourse space is a list of axis-aligned rectangles (public + passages); walls are the boundary of their union, so back offices are the closed space left inside the box. Escalator/stair/lift props are rebuilt from the new rises by the existing size-driven builders.

**Tech Stack:** Blender headless Python, Node 26 TypeScript scripts (`node --test`), gltf-transform.

**Spec:** platform decisions 86–99 (`../platform/docs/PROGRESS.md`), `../_research/2026-12-07-bhi-layout-v2.md` (incl. "Outline trace"), `../_research/2026-12-07-bhi-layout-v2-outline.json`. The owner's phase 1 brief is reproduced in the session report. **Never copy building or tenant names from the research into the repo.**

## Global Constraints

- Facility IDs stay exactly: ESC-C1..4, STR-C1..2, ESC-P1..4, STR-P1..5, LFT-1, GATE-1..2 (params) + PSD-1..2 (derived) = 20. No adds, no drops.
- No edits outside `assets/`. Payload ≤ 40,000,000 B. Shell triangles ≤ `config/budget.yaml shell_triangles`.
- Generic labels only ("Entrance A"…"Entrance F"); no logos, no brand colours, no readable words in geometry or textures (signage: letters, numerals and pictograms only).
- Every new value: `source` (https URL) or `assumption`. Business-site station text: `https://bisnis.jakartamrt.co.id/location/details/12` (400 × 20 m, 10 m / 18 m depths, scissors crossing, circulation counts).
- Coordinate mapping (record in shell.yaml header): x = (f − 0.642) × 400 m (north = +X); z = 10 − 20·g (plan top edge, entrances A/B → +Z; bottom edge, C–F → −Z); east/west unconfirmed → `assumption`. Box x −256.8 … 143.2 (centre −56.8), z ±10. Platform −70…70 unchanged.
- Gate per group (decision 81, never through rtk): `bash <scratchpad>/gate.sh <tag>` must print `GATE=PASS` (typecheck, `make all` into dist/work and into scratch, byte-identical sha256 lists, `make check`, `pnpm test` with Blender, 0 skipped). `bash ../platform/scripts/check-secrets.sh .` before every commit. Push to `main` only after the gate.
- Conventional commits, one logical change each, no Co-Authored-By.

## Review Focus

1. A door, room, kiosk or fence that sits inside a void, a passage mouth or another room → shell.py must raise. Test: overlapping room/void params raise `RuntimeError` (Task 3.1).
2. Rectangles that overlap or do not touch → walls would cut across a walkway or leave a gap. Test: `open_rects` validation raises on overlap and on a disconnected rect (Task 1.1).
3. A passage too short for its escalator/stair → circulation pokes out of the passage. Test: every street circulation footprint lies inside one well and every well inside its entrance's passage rects (Task 2.1).
4. Escalator landings shorter than `min_landing` at the new rises. Test: scripted.ts rejects a 17.0 m ESC-P footprint at 8 m rise (Task 1.2).
5. Coplanar overlapping faces (scissors rails on main rails, slab strips under the crossing) → z-fighting. Test: no rail-head top face of the crossing legs at exactly rail top (Task 4.1).

---

## Coordinate table (all groups use these; z ranges are [z0, z1])

Public concourse rects `concourse.public` (x0, x1, z0, z1): S-corridor −207.52, −69.0, 2.5, 9.7 · S-stub −207.52, −192.32, 1.25, 2.5 · hall −69.0, 68.96, −9.7, 9.7. (9.7 = box inner face; traced 9.58.)

Facilities (final; `rotation_deg` per `transformed`: 0 rises +X, 180 rises −X, −90 rises +Z, 90 rises −Z):

| ID | x | z | length × width | rot | where |
|---|---|---|---|---|---|
| ESC-C1 | −221.0 | 21.06 | 21 × 1.6 | 180 | Entrance A arm |
| STR-C1 | −220.5 | 23.46 | 20 × 2.4 | 180 | Entrance A arm |
| ESC-C2 | 63.22 | 30.0 | 21 × 1.6 | −90 | Entrance B east arm |
| STR-C2 | 33.64 | 29.5 | 20 × 2.4 | −90 | Entrance B west arm |
| ESC-C3 | −97.0 | −21.46 | 21 × 1.6 | 180 | Entrance D strip |
| ESC-C4 | −39.3 | −21.0 | 21 × 1.6 | 0 | Entrance E strip |
| ESC-P1 / ESC-P3 | −31.16 | −2.4 / −0.4 | 17.5 × 1.6 | 0 | group 1 |
| STR-P1 | −31.16 | 2.0 | 16 × 2.4 | 0 | group 1 |
| ESC-P2 / ESC-P4 | −3.38 | −2.4 / −0.4 | 17.5 × 1.6 | 0 | group 2 |
| STR-P2 | −3.38 | 2.0 | 16 × 2.4 | 0 | group 2 |
| STR-P4 / STR-P3 / STR-P5 | 33.22 | −2.4 / 0 / 2.4 | 16 × 2.0 | 0 | group 3 (stair only) |
| LFT-1 | 19.36 | 0 | 2 × 2 | −90 | beside group 3 |
| GATE-1 | −44.3 | −1.05 | 9.8 × 3 | 90 | south paid end (f 0.53) |
| GATE-2 | 45.6 | −1.05 | 9.8 × 3 | 90 | north paid end (f 0.76) |

Plain street stairs `street_stairs` (no node, no ID): STAIR-C −180.16, −22.0, 20 × 2.4, rot 90 · STAIR-E −39.8, −23.2, 20 × 2.4, rot 0 · STAIR-F 73.6, −20.35, 20 × 2.4, rot 0.
Street lifts `street_lifts` (node `LIFT-STREET-<n>`, extras `propKind: "lift-street"`, no `facilityKind`): B 48.66, 27.15 rot −90 · DE −59.24, −22.16 rot 0.
Entrance anchors (y = street_datum): ENT-A −233, 22.36, 180 · ENT-B 63.22, 42.0, −90 · ENT-C −180.16, −33.5, 90 · ENT-D −109, −21.46, 180 · ENT-E −27, −22.2, 0 · ENT-F 85, −20.35, 0.

Passages (x0, x1, z0, z1; ★ = extended beyond the trace, report it):
- A: drop −207.52, −197.32, 9.7, 24.86 · arm −236, −207.52, 19.86, 24.86 ★ (west 12.1 m, widened to the glyph tip). Wells: −231.5, −210.5, 20.26, 24.66. Canopy −236, −228, 19.86, 24.86.
- B: neck 51.2, 63.64, 9.7, 17.85 · forecourt 29.44, 68.96, 17.85, 25.83 · west arm 29.44, 37.84, 25.83, 44.5 ★ (8.25 m) · east arm 59.08, 67.36, 25.83, 44.5 ★ · bump 44.52, 52.8, 25.83, 28.47. Wells: 32.44, 34.84, 19.5, 39.5 and 62.42, 64.02, 19.5, 40.5. Canopies 29.44, 37.84, 37.5, 44.5 and 59.08, 67.36, 38.5, 44.5.
- C (low confidence, simple): link −186.8, −173.52, −9.7, 2.5 (inside the box, through back of house) · channel −186.8, −173.52, −36, −9.7 ★ (5 m). Well −181.36, −178.96, −32, −12. Canopy −186.8, −173.52, −36, −29.
- D: strip −111.6, −64.56, −23.06, −19.86 · connector −64.56, −50.76, −24.24, −9.7. Well −107.5, −86.5, −22.26, −20.66. Canopy −111.6, −104, −23.06, −19.86.
- E: strip −50.76, −24.0, −24.6, −19.86 ★ (east 4.76 m, 0.36 m wider). Well −49.8, −28.8, −24.4, −20.2. Canopy −31, −24, −24.6, −19.86.
- F: drop 55.04, 63.52, −18.68, −9.7 · foot 55.04, 87.6, −22.01, −18.68 ★ (east 14.2 m). Well 63.6, 83.6, −21.55, −19.15. Canopy 80, 87.6, −22.01, −18.68.

Rooms (back face on a wall, local frame: width along local X, depth into the concourse along local +Z, rotation as `transformed`; (x, z) = centre of the back face):
- ticket offices: S −69.0, −0.5, rot 90 · N 68.96, 2.0, rot −90 (shared dims from `ticket_office`).
- staff doors (in the public wall at (x, z), opening into the concourse): S −207.52, 6.1, rot 90 · N 68.96, −5.0, rot −90.
- amenities (front: solid wall with door openings + closed static leaves): toilets −7.5, −9.7, rot 0, 18 × 3.7, doors at local x −6, 0, 6 · nursing 4.5, −9.7, rot 0, 6 × 3.7, 1 door · prayer −125, 2.5, rot 0, 8 × 2.5, 1 door · health post −116, 2.5, rot 0, 5 × 2.5, 1 door.
- retail units (front: glass with one door opening): R1 −95, 9.7, rot 180, 6 × 2.5 · R2 −87, 9.7, rot 180, 6 × 2.5.
- info counters (box 1.6 × 1.1 h × 0.6, back 0.05 m off the wall): S −41, −9.7, rot 0 (paid side of GATE-1) · N 51.5, −9.7, rot 0.
- kiosks (generic boxes, dark screen panel on the front, back 0.05 m off the wall; vending 1.0 × 1.9 h × 0.8, atm 0.8 × 1.7 × 0.8, topup 0.6 × 1.5 × 0.5): on the +Z wall (z 9.7, rot 180) vending −150, −148.8 · atm −140, −139 · topup −132 · vending 48.5 · atm 66.5.

Paid area fences (glass + rail, railings dims): side fence z 6.74 from x −44.3 to 45.6; gate-line fences at each GATE x for z 3.85…6.74 and −9.7…−5.95 (the gate footprint z −5.95…3.85 holds 9 cabinets + the wide gate).

Scissors crossing: centre x −128 (`assumption`), 1:8 legs (`assumption`): leg length along x = 2 × 6.6 × 8 = 105.6 → x −180.8…−75.2.

---

## Group 1 — box, depths, all circulation positions and rises

### Task 1.1: Box, levels, open-rect walls

**Files:** Modify `params/shell.yaml`, `scripts/blender/shell.py`, `scripts/lib/sourced.ts` only if a new unit/shape needs it, `tests/shell.test.ts`, `tests/params.test.ts`, `README.md` (frame + dimensions section).

**Interfaces:**
- Produces (shell.py): `box_x(p) -> tuple[float, float]` (inner x0, x1 using `box.centre_x`); `open_rects(p) -> list[Rect]` (public + passage rects, validated: no overlap, connected); `boundary_walls(rects, skip_lines) -> MeshData` (union boundary minus shared edge intervals, walls placed outside the rects, thickness `finishes.wall_thickness`, segments on the box inner faces skipped); `street_rise(p) = street_datum - concourse_ffl`.
- shell.yaml: `box.centre_x` −56.8; `levels.concourse_ffl` 8.0 and new `levels.street_datum` 18.0 (source S1 URL, comment "finished floor assumed"); `concourse.length` removed, `concourse.public` added (coordinate table); `lighting.led.concourse_rows_z` [−6.5, 0, 6.5] (rows clipped to the public rects that contain them); `entrances` replaced by ENT-A..F anchors {id, x, z, rotation_deg, assumption}; `facilities` per the coordinate table; new `street_stairs`, `street_lifts` lists (geometry for them comes in group 2; group 1 only builds the stairs and the anchors).

- [ ] Step 1: tests (fail first): `open_rects` raises on an overlapping and on a disconnected rect; built shell: box world X extent −256.8…143.2 ±0.01 and Z ±10; `SHELL-concourse-floor` top y = 8.0; concourse ceiling underside 12.5; every facility node at the table position; ENT-A..F nodes at y 18.0; node names `ENT-1`/`ENT-2` absent; walls: a ray along z at x −100 from z 0 hits a wall face at z 2.5 (corridor edge) — check via vertex bounds of `SHELL-concourse-walls`.
- [ ] Step 2: implement. Rails, trackbed, platform walls/ceiling, concourse floor and ceiling span the full box inner length; back offices are what the boundary walls close off (no interiors). Baffles: one blade mesh per public rect spanning its z range (nodes keep `SHELL-baffle-NNNN` numbering, sorted rect order); none over passages. Staff door and ticket office stay single mappings in this group, positioned inside the hall (staff door x −4 on the −Z wall, office x −60 on the +Z wall — interim, replaced in group 3).
- [ ] Step 3: run the targeted tests, then commit `feat(shell): 400 x 20 m box, 8/10 m depths, traced concourse`.

### Task 1.2: Rises, escalators, stairs, lift, partition

**Files:** `params/props.yaml`, `config/budget.yaml`, `scripts/lib/scripted.ts`, `scripts/blender/props.py` (entrance_stub removal), `scripts/blender/shell.py` (`stair_rise`, `partition_spans`), `tools/preview/placements.json` (drop entrance-stub, re-anchor escalators/lift), tests (`scripted.test.ts`, `shell.test.ts`, `budget.test.ts`, `manifest.test.ts` as they reference removed or resized props), `README.md`.

**Interfaces:**
- escalator: `incline_deg` 30 (same source); budget `escalator` [17.5, 9.0, 1.6], `escalator-concourse` [21, 11.0, 1.6]; scripted.ts asserts length/width against every ESC facility **at the variant's level** and ESC-C rise = `street_datum − concourse_ffl`. Landings: (17.5 − 8/tan30°)/2 = 1.822, (21 − 10/tan30°)/2 = 1.840 ≥ `min_landing` 1.5. Step template + path extras format unchanged.
- lift: budget [2.0, 11.0, 2.0] (8 + shaft_head 3); scripted.ts ceiling check uses the new levels (12.5 − 0.1 − 0.03).
- stairs: `stair_rise(platform) = 8`, `stair_rise(concourse) = street_rise = 10` (67 risers ≤ 0.15).
- entrance-stub prop removed everywhere (props.yaml, budget, builder, checks, tests, placements, README); canopies are shell geometry in group 2.
- partition: new `partition.end_margin` 10 m (`assumption`, decision 96 extent); `partition_spans` = clear spans of the centreline strip over platform ±(length/2 − end_margin) minus every platform facility footprint ± `end_clearance` in X, spans < `min_segment` dropped. Expected spans ≈ −60…−42.91, −19.41…−15.13, 8.37…15.36, 44.22…60.
- railings regenerate from the new void footprints (rotation 0 only, unchanged rule).

- [ ] Step 1: tests (fail first): scripted.ts rejects ESC-P footprint 17.0 at rise 8 (landing < min_landing); escalator `-steps` extras: inclineDeg 30, rise from pathStart to pathEnd y = 8.0 (ESC-P) / 10.0 (ESC-C); partition spans equal the expected list ±0.01; no partition span within `end_clearance` of a facility footprint; lift prop height 11.0.
- [ ] Step 2: implement; Step 3: run tests; Step 4: commits `feat(props): escalators and stairs for the 8 m and 10 m rises`, `refactor(props): drop entrance-stub, canopies move to the shell`, `feat(shell): partition and railings from the v2 footprints`.

### Group 1 gate
- [ ] `bash gate.sh g1` → `GATE=PASS`; check-secrets; push. Record payload and shell LOD0 triangles/primitives.

## Group 2 — entrances A–F and street circulation

### Task 2.1: Passages, wells, canopies, street stairs and lifts

**Files:** `params/shell.yaml` (`entrances[].passage/wells/canopies`, `entrance` dims: canopy_height 3.0, canopy_post 0.2, canopy_roof 0.3, plinth_thickness 0.3, all `assumption`), `scripts/blender/shell.py`, `params/props.yaml` + `config/budget.yaml` (`lift-street`: `variant_of: lift`, level concourse, size [2.0, 13.0, 2.0]), `scripts/lib/scripted.ts` (lift check per level: street lifts' footprints), `tools/preview/placements.json` (`lift-street` at `LIFT-STREET-*` anchors), tests.

**Interfaces:**
- shell nodes: `SHELL-passage-floor`, `SHELL-passage-walls`, `SHELL-passage-ceiling` (lightmapped, concourse level), `SHELL-wells` (well walls from 13.5 to 18.0), `SHELL-street` (plinths with well holes + canopy posts and roofs, unlit), `LIFT-STREET-B`, `LIFT-STREET-DE`.
- walls = `boundary_walls(public + all passage rects)`; the box concourse walls get a hole wherever a passage rect spans the wall line (C link, A drop, B neck, D/E connector, F drop). Passage ceilings get voids for wells and street-lift footprints.

- [ ] Step 1: tests (fail first): every ESC-C/STR-C/street_stairs footprint inside exactly one well of its entrance and every well inside that entrance's passage rects (params test, raises on violation); shell: `SHELL-passage-walls` has no vertex inside any passage rect interior; box concourse wall has openings at the six passage mouths; `SHELL-street` max y = 18 + 3.0; `LIFT-STREET-*` nodes have no `facilityKind`; ESC-C upper landing y = 18.0 at each anchor.
- [ ] Step 2: implement; Step 3: tests; Step 4: commits `feat(shell): entrance passages A-F with wells and canopies`, `feat(props): street lift variant for the 10 m rise`.

### Group 2 gate
- [ ] `bash gate.sh g2` → PASS; check-secrets; push.

## Group 3 — paid area, offices, doors, amenities, retail, signage

### Task 3.1: Rooms, doors, fences, kiosks

**Files:** `params/shell.yaml` (`ticket_offices` list + shared `ticket_office` dims; `staff_doors` list + shared `staff_door` dims; `amenities` list {kind toilets|nursing|prayer|health, x, z, rotation_deg, width, depth, doors}; `retail_units`; `info_points`; `kiosks` {type vending|atm|topup, x, z, rotation_deg}; `paid_area` {side_fence_z 6.74}; dims all `assumption`), `scripts/blender/shell.py`, tests, README.

**Interfaces:**
- one room builder `wall_room(p, room, front) -> tuple[MeshData, MeshData, MeshData]` (walls, glass, steel) in local frame then `transformed`; fronts: `window` (ticket office: sill, counter, glazed window), `doors` (amenity: solid front with door openings + closed leaf panels), `shopfront` (retail: glass front with one door opening).
- staff doors: `SHELL-staff-door-1` (S) / `-2` (N) hinge nodes with `-leaf` children, extras unchanged (`hingeAxis`, `swingAngleDeg`, `restState "closed"`); holes cut in the public boundary wall.
- fences: glass into `SHELL-glass`, rails into `SHELL-steel`; kiosks and info counters into new `SHELL-kiosks` (mat.wall-panel body, mat.sign-panel screen).
- raise `RuntimeError` when a room/kiosk/counter/door overlaps a void footprint, a passage mouth, a gate footprint or another room.

- [ ] Step 1: tests (fail first): overlap params raise; two ticket offices, both x < GATE-1.x or > GATE-2.x (unpaid); toilets + nursing between the gate x values (paid); staff door nodes at the table positions with leaves closed; fence glass present at z 6.74 for x −44.3…45.6 and absent inside each gate footprint; 7 kiosks + 2 info counters in `SHELL-kiosks` bounds.
- [ ] Step 2: implement; Step 3: tests; Step 4: commits `feat(shell): gate lines and paid-area fences`, `feat(shell): two ticket offices and staff doors`, `feat(shell): amenity rooms, retail units, kiosks and info points`.

### Task 3.2: Signage: letters and pictograms only

**Files:** `params/signage.yaml`, `scripts/signage/render.ts`, `scripts/signage/build.ts`, `tests/signage.test.ts`, README.

**Interfaces:** `SignKind` = `entrance | exit | escalator | stair | lift | platform | station-code | toilets | nursing | prayer | health | info`; `Sign` drops `text_id`/`text_en`, keeps `badge` (a single letter A–F, a numeral 1–2, or the station code "BHI"; empty for pure pictograms). Pictograms are original simple SVG shapes in render.ts. Signs: entrance letter A–F at each passage mouth inside the concourse; amenity pictograms over their doors; info over the counters; escalator/stair/lift/exit over the platform groups; platform 1/2; station-code roundels on both track walls (z ±9.68).

- [ ] Step 1: tests (fail first): no sign has `text_id`/`text_en`; every rendered SVG has no `<text>` element except a single-character badge or "BHI"; every sign position lies inside the box or a passage.
- [ ] Step 2: implement; Step 3: tests; Step 4: commit `feat(signage): letters and pictograms only for layout v2`.

### Group 3 gate
- [ ] `bash gate.sh g3` → PASS; check-secrets; push.

## Group 4 — track, platform, bake, preview, report

### Task 4.1: Scissors crossing

**Files:** `params/shell.yaml` (`track.scissors` {x_centre −128, frog_ratio 8, point_machine [0.6, 0.4, 0.3]}, all `assumption`), `scripts/blender/shell.py`, tests.

**Interfaces:** `scissors_rails(p) -> MeshData` into `SHELL-rails` (two legs, two rails each, tops 0.002 m below rail top); in the crossing x range the slab track becomes one full-width slab (−(co + sw/2)…co + sw/2) instead of two strips; 4 point-machine boxes at the turnouts in `SHELL-steel`.

- [ ] Step 1: tests (fail first): rails span x −256.5…142.9 on both tracks; crossing legs exist between x −180.8 and −75.2 and cross z = 0 at x −128 ±0.05; no crossing-leg vertex at y = rail top exactly; no overlapping slab boxes.
- [ ] Step 2–4: implement, test, commit `feat(shell): scissors crossing at the south end`.

### Task 4.2: Preview placements, bake check, contact sheets

**Files:** `tools/preview/placements.json`, `tools/preview/station.html` (views for the new layout), `tools/preview/plan.html` (top-down orthographic, created before group 1), `params/shell.yaml` (`lightmap.size` only if the bake is too coarse; payload ≤ 40 MB).

- [ ] platform-bench copies along both partition faces, ≥ end_clearance from every footprint; no crowd figures. Re-place tvm, service-booth, waste-bin, planter, extinguisher-cabinet, ticket-gate (9 per GATE, along Z), ticket-gate-wide (−Z end of each array), escalator/lift anchors; every prop inside a public rect, clear of voids.
- [ ] Inspect the lightmaps (concourse + platform) in the preview; if lit floors are blotchy at 2048 raise `lightmap.size` to 4096 and re-check payload.
- [ ] After contact sheets (work/contact/v2-after-*.png): plan views of both levels next to the outline SVG; each entrance A–F; the paid area; the platform.
- [ ] commit `chore(preview): placements and views for layout v2`; gate g4 → PASS; push.

### Task 4.3: Report and handoffs (no repo change except README if stale)

- [ ] Payload and triangle/primitive deltas (before: payload 23,651,929 B), all assumptions, viewer handoff (anchors, node names, constants to mirror in `viewer/src/scene/layout.ts`, camera targets, pending realism items: escalator step instancing, wide gate, closed flaps/leaves, staff door ×2, benches, two new crowd variants, entrance-stub removal), platform PROGRESS block.
