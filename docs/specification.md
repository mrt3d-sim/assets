# Specification of the built files

> Concept/demo — not an official MRT Jakarta product. All operational data is simulated.

The rules that `scripts/` follow and `make check` and `make test` verify. Paths are from the root of the repo.

## Manifest contract for `viewer`

`viewer` loads only what `manifest.json` lists; it validates against `schema/manifest.schema.json`.
Per asset: `id`, `kind` (`shell` | `signage` | `prop`), `lods[]` (`level`, `path` relative to `dist/`, `bytes`,
`triangles`, `simplifier`), `nodes` (shell: facility, `ENT-` and `SHELL-` names; signage: sorted `SIGN-*` names, required by the schema), and `provenance`. `payloadBytes` is the sum of every listed file.

- Decoders to register: every glb requires `EXT_meshopt_compression` (meshoptimizer decoder) and
  `KHR_texture_basisu` (KTX2 / Basis transcoder). Also used: `KHR_mesh_quantization`, `EXT_mesh_gpu_instancing`, `KHR_materials_emissive_strength`.
  The list is in `requiredExtensions`.
- The 20 shell facility anchors (contract 0.2.0 registry) are empty nodes named exactly `ESC-C1..C4`, `ESC-P1..P2`,
  `STR-C1..C4`, `STR-P1..P3`, `LFT-1..3`, `GATE-1..2`, `PSD-1..2` (extras `facilityKind`, `level`). The street lifts
  `LFT-2` (Entrances D/E) and `LFT-3` (Entrance B) stand on the concourse floor and also carry `propKind:
  "lift-street"`, the prop that stands there. Street entrance anchors `ENT-A` .. `ENT-F` (extras `facilityKind:
  "entrance"`, `level: "street"`) sit at each entrance's street end on the street datum (y 18 =
  `levels.street_datum`); they are not facilities (`params/shell.yaml` `entrances`). Geometry nodes are prefixed `SHELL-`.
- Box and levels (layout v2, `params/shell.yaml`): the box is 400 x 20 m with its centre at x -56.8 (outer faces
  x -256.8..143.2, z -10..10; on the concourse it ends at x -189.6, see "Moved without a bake"); the 140 m platform stays centred on x = 0. Platform floor y 0, concourse floor y 8
  (ceiling 12.5), street datum y 18 (business-site depths 18 m / 10 m, finished floor assumed). The public concourse
  is the union of `concourse.public` rects (the hall x -69..68.96 across the full width, a corridor along the -Z wall
  to x -140.32 with a stub); walls round that union close off the back of house (no interiors). Rails, trackbed,
  platform walls and ceiling, concourse floor and ceiling span the whole box. Baffles: one blade mesh per public
  rect (`SHELL-baffle-NNNN` numbered in rect order). Concourse-level ESC-C / STR-C stand outside the box, in the
  entrance passages (`entrances[].passage` rects, part of the open area, so the box wall is open at each passage
  mouth): `SHELL-passage-floor` / `-walls` / `-ceiling` (concourse level, lightmapped, ceiling at 12.5), the ceiling
  open over each well (`entrances[].wells`, which hold the street escalators and stairs) and street lift.
  `SHELL-wells`: walls round each well and street lift from the passage ceiling top (15.5) to the plinth underside.
  `SHELL-street` has a node for each of its parts: `SHELL-plinths` over the passages (top = street datum 18, 0.6 m thick, open
  over wells and lifts), `SHELL-canopies` of the unstyled entrances D, E and F (corner posts and roof, top at 21.0), and those
  under "World details". A viewer that draws its own street hides them by name. Stairs (`SHELL-stairs`, params `stair`) rise 8.0 m on the platform
  (STR-P, 17.1 m long) and 10.0 m to the street (STR-C and the plain Entrance C stair of `street_stairs`, 21.6 m):
  1/6 m risers, 0.3 m treads, flights of 12 risers with 1.2 m landings, solid down to the floor; grey stone treads
  (`mat.stair-stone`) with a flush dark nosing strip on every tread and landing (`mat.stair-nosing`, 50 mm). Every
  exposed side carries a glass balustrade with a top rail (`SHELL-glass` / `SHELL-steel`, 1.1 m over the nosings) up
  to the ceiling, where the side of the opening becomes the wall; every side carries a handrail (`SHELL-steel`,
  0.9 m, level over landings and 0.3 m past both ends). The Entrance C stair runs in a walled shaft (`enclosed`), from the
  end of a flat way in the south wall of its link up to the middle of the road. It has no roof: with `?world=0` the viewer builds no glass house, so C stands open there until the next bake.
  `SHELL-tactile` (`mat.queue-line` yellow): a 0.6 m tactile warning strip across every stair and escalator,
  0.3 m beyond its bottom and top end, 10 mm proud of the floor. Concourse and passage floors
  (`mat.floor-concourse`): light warm-grey granite base-colour texture (`floor_texture`, 4 x 4 tiles of 0.6 m with
  subtle joints) on the metre box projection `TEXCOORD_0`, repeating every 2.4 m via `KHR_texture_transform`.
- World details (all positions and sizes `assumption`, generic, no lettering). **I1 floor bands:**
  `SHELL-floor-bands` (child of `SHELL-tactile`, so the cutaway ghosts it with the floors; unlit): dark charcoal
  wayfinding bands (`mat.floor-band`, 4 mm proud) across the south corridor at the entrance mouths and across the
  unpaid halls, and on the platform across the floor in front of each ESC-P / STR-P group, queue line to queue line;
  dark tactile guide strips (`mat.tactile-guide`, 0.3 m wide, 8 mm proud, under the 10 mm yellow warning strips)
  along the corridor centre to the GATE-1 front, along the GATE-2 front to the cross corridor between the Entrance F
  drop and the Entrance B neck, and on the platform from each group's warning strips to both PSD queue lines
  (`params/shell.yaml` `floor_bands`; shell.py raises if one leaves its floor or crosses an obstacle). **E1
  entrances:** entrances with a `style` get a styled street end instead of posts and a flat roof, node
  `SHELL-entrance-<letter>` (child of `SHELL-street`, extras `entranceStyle`). `SHELL-entrance-A` (`canopy`): a white
  flat cantilevered roof (`mat.canopy-white`, top 21.0, 1.4 m past the open front) over the whole well with soffit
  panel joints and two rows of recessed linear lights (`mat.led-strip`), framed glass side and back walls
  (`mat.glass-green` up to 1.1 m, `mat.psd-glass` above, 0.3 m vent gap under the roof). `SHELL-entrance-B`
  (`portal`, both arms): a box clad in dark-grey panels (`mat.portal-cladding`, top 22.5) over a 3.2 m recessed
  opening with a front frame and a grid of square downlights (`mat.led-strip`). Both: the plinth is a raised
  threshold 0.45 m above the pavement, three risers of dark stone steps with nosings down to it on the street side,
  stainless handrails on posts, yellow tactile strips (`mat.queue-line`) on the threshold and the pavement.
  **Street:** `SHELL-pavement` (child of `SHELL-street`): pavement round A and B at y 17.55 (`mat.paving`, a grey
  paver base-colour texture on the metre box projection `TEXCOORD_0`, repeating every 1.2 m), hedges
  (`mat.hedge`) and yellow guide strips; `SHELL-road`: a road over the station box one kerb lower (y 17.4,
  `mat.asphalt`) with dashed lane lines and solid edge / centre lines (`mat.road-marking`). Both hide with
  `SHELL-street` in the cutaway.
- Realism parts (positions `assumption`): `SHELL-rails` (two rails per track, head + web, rail top
  at -`track.bed_depth`, whole box length) on a slab track (slot 1 `mat.track-slab` of `SHELL-trackbed-n`; the
  trackbed sits `rail_height + slab_thickness` lower). Scissors crossing (`track.scissors`, `assumption`): two
  1:8 crossover legs in `SHELL-rails` crossing at x -128 (x -180.8..-75.2), leg rail tops 2 / 4 mm below the
  main rail top; one full-width slab under the crossing; 4 point machines in `SHELL-steel`. Glass railings (1.1 m, stainless top rail)
  round every ESC-P / STR-P void in the concourse floor and every entrance well in the street plinths, open where an
  escalator or stair lands, set back `railings.setback` outside the edge. Static glass and stainless are
  merged by material: `SHELL-glass` (railings, paid-area fences, ticket office windows, shopfronts) and
  `SHELL-steel` (railing and fence rails, office counters, amenity door leaves, staff door frames). Paid area: a
  glass fence (railings dims) along z -6.74 from GATE-1 to GATE-2 and at each gate x from the gate footprint to that
  line and from the +Z box wall to the footprint. Staff doors: nodes `SHELL-staff-door-1` (S, corridor end wall
  x -207.52, hinge z -6.6) and `SHELL-staff-door-2` (N, hall wall x 68.96, hinge z 5.5) at the hinge on y 8,
  unrotated, each with child `SHELL-staff-door-<n>-leaf` (closed, in the wall opening), extras `{ hingeAxis: "y",
  swingAngleDeg: 90, restState: "closed" }` (open = rotate the node by swingAngleDeg about +Y, into the concourse);
  the opening is cut in the public boundary wall with a dark reveal. Rooms against a public wall (`params/shell.yaml`
  `ticket_offices`, `amenities`, `retail_units`), walls in `SHELL-concourse-walls` (lightmapped): two ticket offices
  (counter and window) on the unpaid side, toilets and nursing room (solid fronts, closed door leaves) in the paid
  area, prayer room and health post on the corridor, two retail units (glass fronts). `SHELL-kiosks`
  (`mat.wall-panel`, screens `mat.sign-panel`): 7 generic kiosks (vending, ATM, top-up) and 2 info counters.
  shell.py raises if a room, door, kiosk, counter or fence overlaps a void, a passage or its mouth, a gate footprint
  or another of them. Partition: floor-to-ceiling wall
  on the platform centreline over x -60..60 (`partition.end_margin` 10 m from each platform end) minus every
  platform facility footprint on the centreline plus 3 m (`end_clearance`): x -60..-42.91, -19.41..-15.13,
  8.37..15.36 and 44.22..60, part of
  `SHELL-platform-walls`; framed mirror panels on both faces in `SHELL-mirrors` (`mat.mirror`).
- Shell lighting: `SHELL-led-strips` (platform edge rows, three concourse rows, one row on each
  passage rect's centreline along its walking direction, cut over voids, rooms, wells and street lifts) uses the emissive `mat.led-strip` (6500 K, strength 2.0
  via `KHR_materials_emissive_strength`). 6500 K converts to sRGB `#FFFEFA`, the design "cool-white"
  (`params/shell.yaml`); the lightmap bake uses the same colour. Floors, walls, ceilings and trackbeds carry a baked lightmap per level (`lightmap-platform`,
  `lightmap-concourse`): Cycles diffuse irradiance without albedo (256 spp on the concourse, 128 on the platform, fixed seed), denoised with OIDN on
  the float bake (`lightmap.denoise`), linear, multiplied by `lightmap.exposure` (16) and clamped to 1. Texel
  density: the meshes are split at `lightmap.island_cuts_x` (hall end walls,
  platform ends) so no UV island spans the 390 m box, faces that are flush against other geometry or look out of
  the model get no atlas area, and the islands are repacked to fill it: >= 7 px/m on every visible face (was 5.1;
  tests/shell.test.ts also bounds grain and mottle on the passage and concourse walls). glTF has no lightmap slot, so it is stored as `occlusionTexture` on `TEXCOORD_1`, with
  material extras `{ "lightMap": "<image>", "lightMapTexCoord": 1, "lightMapExposure": 16 }`. Lightmapped
  materials are per-level copies named `<token>@<level>` with the token in extras `materialToken`. Stairs,
  baffles, PSD rails, LED strips, rails and railings are not lightmapped.
- Lightmaps in `viewer` (three.js): `GLTFLoader` turns `occlusionTexture` into `aoMap` (indirect light only,
  red channel), which is wrong for baked irradiance. For each material with `extras.lightMap`: set
  `material.lightMap = material.aoMap`, `lightMap.channel = 1`, keep it linear (`NoColorSpace`, no sRGB
  conversion), set `material.aoMap = null` so it is not applied twice, tune `lightMapIntensity` (the map is
  exposure-scaled, not physical), and reduce or skip the runtime hemisphere ambient on these meshes because the
  lightmap already contains that light. `material.envMapIntensity = 0` alone does nothing while
  `scene.environment` is set: three uses `scene.environmentIntensity` for every material without its own
  `envMap`. To hold the environment off a lightmapped material, also set `material.envMap = scene.environment`
  (then its own `envMapIntensity` applies), as `viewer` does; or lower `scene.environmentIntensity` for all.
- Signage nodes are `SIGN-*` (for example `SIGN-entrance-A`, `SIGN-station-code-1`) with `widthM` and `kind` extras
  (`entrance | exit | escalator | stair | lift | platform | station-code | toilets | nursing | prayer | health |
  info`). Signs carry letters, numerals and original pictograms only, no words: a badge letter A-F, platform 1/2,
  or the station code "BHI". Directional signs carry a white arrow (`arrow` in `params/signage.yaml`: left, right
  or ahead); entrance signs point towards their street end. Each
  sign mesh has two primitives: the textured front (`mat.sign-<id>`, facing +Z) and a plain back
  (`mat.sign-panel`, facing -Z), so it stays visible from behind with back-face culling on.
- LOD naming: `props/<id>.lod<N>.glb`, level 0 is the most detailed. Prop textures are at most 1024 / 512 /
  256 px for LOD 0 / 1 / 2 (ratangga-head LOD 0: 2048; some material and normal maps are smaller, `mapMaxSize`;
  `config/optimize.yaml`). `lods[].simplifier` is
  `{ "mode": "none" | "standard" | "permissive", "error": number | null, "target": number | null, "reached": number | null }`:
  that LOD's own simplification step (LOD 0: the face-budget fit from the raw mesh; LOD 1/2: the ratio step from
  LOD 0), with the meshoptimizer mode and ladder error of the kept result (`none`/`null` when the step removed no
  triangle) and its triangle target and result (`null` for shell and signage, which have no step). The records come
  from `dist/simplify.json`, written by `make optimize`. `make budget` prints a WARNING when LOD 1 keeps more than
  `lod1_warn_ratio` (90%) of LOD 0's triangles. `permissive` collapses across UV seams and may smear textures; only
  LOD 2 may use it. LOD 1 can stay close to LOD 0 when standard simplification stalls on UV seams. Coordinates are glTF metres, +X north, +Y up,
  +Z east, origin at the platform centre on the B2 platform floor (the box centre is at x -56.8).
- Props follow the placement convention below. Tripo3D props carry `uniformScale` (the one uniform scale the
  pipeline applied to the raw model); other props have none.
- Composite props (`ratangga-head`): `provenance.generator` is `composite` (script `scripts/compose.ts`) with
  `provenance.parts.body` and `provenance.parts.nose`, each with its own `generator` (`blender-script` or `tripo3d`
  with the `tripo` block: task ids, model, texture model, config hash, credits, and `attribution`, which names reference
  photos with a Creative Commons licence and is empty when a prop used none; the credit for Tripo3D itself is in the
  README under "Licence"), `references` and
  `node` (the sub-node in the glb). The nose part also carries `uniformScale` and `residualMm` {`width`, `height`,
  `crown`, `roof`} (the fit, also in that node's extras `noseSource`, `uniformScale`, `residualMm`).
- Splash: `splash.path` is the light variant, `splash.dark` {`path`, `bytes`} the dark one; both count towards
  `payloadBytes` and each must stay within `splash_bytes`. `splash.markers` are `intro` 0-72, `loop` 72-120, `outro` 120-135 (frames); `reducedMotionFrame` is 72
  (show that static frame under `prefers-reduced-motion`).
- Disclaimer: the Lottie does not contain it. Apps render the HTML disclaimer bar over the splash
  ("Concept/demo — not an official MRT Jakarta product; data simulated."); the same text is in `manifest.disclaimer`.

## Traced and delivered

`params/shell.yaml` holds the station plan as it was traced. On the concourse and the street the trace has east and west
exchanged: its z grows to the west there. The platform level is right: the tracks (1 west, 2 east), and beside each other the
escalator (west) and the stair (east) of ESC-P1 / STR-P1 and ESC-P2 / STR-P2. Sources: the station plan of the business site
read from above, public maps, and photographs and films of the signs, the platform and the street.

`scripts/mirror.ts` turns the concourse and the street over (z to -z) inside `make optimize`, so everything in `dist/` is right:
+X is north, +Z is east, Entrances A and B are on the west side of the street, D, E and F on the east side.

- **Traced frame:** `params/shell.yaml`, `scripts/blender/shell.py`, `work/raw/shell.glb` and `tests/shell.test.ts`.
- **Delivered frame:** `dist/`, `params/signage.yaml`, `tools/preview/`, this document and `viewer`. Signs and props are
  placed at the right spot and never turned over, so no text reads backwards.
- **What stays:** the platform level, and in the shared meshes every triangle with its middle within 11 m along the station of
  the anchor of ESC-P1 or ESC-P2 and 2.35 m to each side of the middle line (z 0), up to the top of the glass on the concourse. The outer edge of both openings in the
  concourse floor is the same from both sides, so the turned floor fits round them. The long floor pieces north of the openings are cut
  at those 11 m, so that the yellow strips at the head of the stairs keep the floor with their own shade.
- **Light:** the shell is not baked again. A lightmap holds the brightness of each spot and no direction, every point keeps its texture
  coordinates, and lamps, walls and floors of a level move together. The files of the two lightmaps are the same.
- **At the next bake** (a change of the shell needs one anyway): above the platform level give every z in `params/shell.yaml`
  the other sign and turn the rotations. In the same change delete `scripts/mirror.ts`, its two lines in `scripts/optimize.ts` and
  the tests of the script in `tests/mirror.test.ts`, but keep its last test, "committed shell: every entrance, track, stair and
  escalator is on its own side". Take the sign change out of `tests/placements.test.ts` and `tests/signage.test.ts`, and turn the
  expected z in `tests/shell.test.ts`. Until then do not edit `params/shell.yaml`, not even a comment: `make` would bake.
- **To make `dist/` again without a bake:** `make -o work/raw/shell.glb optimize manifest`, with the baked `work/raw/shell.glb` at hand (it is not in
  git). Without `-o`, `make optimize` also bakes when a source of the shell only has a newer date, for example after git wrote it again.
- **To undo it:** `git revert` the commit that added `scripts/mirror.ts` here, and the commit with the same subject in `viewer`.
  One without the other gives a station whose walls and doors do not match.

## Moved without a bake (batch A7.2)

The public map (OpenStreetMap, © OpenStreetMap contributors; `platform/docs/research/street-reality.md`) has Entrances A, C and D in other
places than the trace. `scripts/move.ts` puts them there, inside `make optimize` right after the mirror. All numbers are in the frame of
`dist/`, in metres.

| Part | Traced | In `dist/` |
|---|---|---|
| Entrance A with its passage, stair, escalator, well and pavement | stair x -231.5..-209.9 | + 67.2: stair x -164.3..-142.7 |
| Link of Entrance C | x -186.8..-173.52 | + 63.0: x -123.8..-110.52 |
| Stair of Entrance C | in a channel east of the box, up to the east | in the middle of the road, up to the south: x -131.0 (foot)..-152.6 (top), z -0.65..1.75 |
| Flat way from the link to that stair | a piece of D's passage, x -72.8..-65.6, 5 m wide | x -131.0..-123.8, 2.4 m wide |
| Entrance D with its stair and escalator | well x -107.5..-86.5 | + 19.2: well x -88.3..-67.3 |
| B, E, F, the lifts, the hall and the platform level | | the same |

- **How:** two pieces of the corridor (x -191.65..-187.45 and -166.6..-103.6) and one of the passage to D (x -84.5..-65.3) go out, and what
  lies south of them comes north. 7.2 m of the piece of D's passage are the flat way from the link to the stair of C, with their two sides moved
  together: no lamp stood behind the walls of the box, so its own floor and roof are black there. Each cut lies between two blades of the ceiling
  and each piece is a whole number of floor tiles long, so both patterns run on. The seams are at x -124.45 and -103.6 in the corridor and x -65.3 in the passage. The channel of C is gone, and a piece of the lost west
  wall closes the box there.
- **What went with the pieces:** the prayer room and the health post, whose pictograms now hang on the east wall of the corridor, and the roof over C.
  The five machines stand 24 m farther north along the same wall.
- **Light:** the shell is not baked again. Every spot keeps its texture coordinates, so it keeps its light; the two lightmaps are the same files.
- **It runs once:** the script stops when ESC-C1, ENT-C or ESC-C3 is not where it was traced (x -221, -180.16 and -97), so no entrance is moved twice.
- **At the next bake** it is no longer needed: put the places of the table into `params/shell.yaml` (the corridor shorter, the channel of C turned),
  and in the same change delete `scripts/move.ts`, its two lines in `scripts/optimize.ts` and the first two tests of `tests/move.test.ts`. The
  other tests there read `dist/` and must still pass. Take `movedTo` out of `tests/placements.test.ts` and `tests/signage.test.ts`, and `asShell` and
  `moveEntrances` out of `tests/optimize.test.ts`. Until then
  do not edit `params/shell.yaml`.
- **To undo it:** `git revert` the commit that added `scripts/move.ts`, and the one in `viewer` that moved `src/scene/layout.ts`. One without the
  other gives a station whose walls and paths do not match.

## Dry run of the bake

`make dry-run` builds the shell from `params/shell.yaml` as `make shell` does, with every check, the cuts and the layout of the lightmaps, but
without the light: about a minute instead of 45. It writes only to `work/dry/`, and it cannot bake: it sets `NO_BAKE`, with which the one
call of Cycles (`scripts/blender/compat.py`) refuses.

- **What it prints:** for each zone what moves, what is new and what is gone against `dist/shell.glb`, in metres and in the frame of `dist/`, and how
  long its light would take. The zones are `street` (passages, wells and all that is outside the box or above the concourse roof), `corridor` (the
  concourse south of the hall), `hall` (the rest of the concourse) and `platform`.
- **How it compares:** the new shell first takes the same steps as the delivered one (`deliverShell` in `scripts/optimize.ts`). Then it compares
  surfaces, not triangles, and less than 1 cm is no move. A part that goes the same way as an anchor within 13 m is named with that anchor.
- **Minutes:** texels x samples x the speed of the bakes of December 2026 (`SPEED` in `scripts/dry-run.ts`), so a range.
  It goes from the fastest to the slowest of nine bakes; the longest took 56 minutes for both levels. `make shell` always bakes both.
- **Same shapes and layout as in the last bake:** said of a level when all its shapes and their places in the lightmap are those of
  `work/raw/shell.glb`. The light inside that file is the old light, and it still fits them. One change lays out the whole lightmap of a level anew.
- **What it does not see:** which way a door swings, the parent of a node, the name of a node that is no anchor, faces turned inside out,
  lamps, colours and samples, and light that falls through an opening from the other level.
- **After a pull** `make optimize` can start the bake: git gives every file it writes a new date, and a source of the shell is then newer than
  `work/raw/shell.glb` (`make -n optimize` shows it and runs nothing). When the dry run says that nothing moves and that both levels have the
  same shapes and layout as in the last bake, and no lamp or colour has changed either, run `touch work/raw/shell.glb` once. It holds for every
  later `make optimize`, and a change of the plan still bakes. `make -o work/raw/shell.glb optimize manifest` holds for that one call only, and
  it takes the old shell also when the plan has changed. `make all` always bakes.
- **At the end** it runs `tests/shell.test.ts` on the new shell, without the tests of the light, and fails when one fails.
- **In a worktree** `dist/` may hold LFS pointers and there is no `work/raw/`: name the files with `DIST=<dir>` and `LAST_BAKE=<shell.glb>`. They are only read.

## Bake in zones

`make shell` bakes the light zone by zone (corridor, hall, street, then platform) and prints a line when a zone is started, done or kept from an
earlier run. All zones of a level go into the same float image on the same layout, so the result is that of a bake in a single go. After each
zone the image is stored in `work/raw/zones/` (EXR, 32 bit, lossless). When the bake was stopped, `make shell` goes on after the last stored zone.

- **When a stored zone counts:** the parameters, the scripts in `scripts/blender/` and the Blender version are the same. A key of all three is part of its file name. It
  is written beside and then renamed, so a half-written one never counts.
- **To stop it,** press Ctrl-C twice: the first one waits until Blender has finished the part it is baking. It ends with a Python traceback, which is normal.
  The zone in work is lost, the finished ones stay. Until the next start no `git pull` and no change in `params/shell.yaml` or `scripts/blender/`,
  otherwise it begins anew (and says so).
- **A stored zone that cannot be read** ends every run with `TypeError: expected sequence size`: delete that one file.
- **After the last zone** of a level come the denoiser and the PNG, as before. `work/raw/zones/` is deleted when the shell is finished.
- **Test:** `tests/bake.test.ts` bakes a made-up station of three boxes and a lamp with the same code, at once and in zones with a stop.

## Prop placement convention

Every prop glb (Tripo3D output, scripted prop and placeholder alike), in glTF metres:

- One scene root node named after the prop id, with an identity transform. Place a prop by moving its root
  (or a parent group); the pipeline never puts the placement offset on the root.
- Front faces **+Z**. Each Tripo3D `props/<id>.yaml` names its front (`orientation.front`, for example "seat side")
  and the raw model axis that is the front (`orientation.rawFront`: `+x`, `-x`, `+z` or `-z`).
- The longest horizontal side runs along **X** (`orientation.longAxis`, default `x`; `z` is allowed per prop).
- The base sits on the floor (**min y = 0**) and the box is centred on X and Z (origin = centre of the footprint).
  This is set and checked on LOD 0. LOD 1/2 share LOD 0's origin; simplification can pull their hull in by a few
  millimetres (bench LOD 2 is about 2 mm off-centre on Z), so they are not re-centred.
- Overall size matches `config/budget.yaml` `props.<id>.size` [x, y, z] (overall bounding box). For sign-frame the
  0.6 m height includes the two 0.1 m hanger rods on top, so the panel is 0.5 m tall (front +Z is the blank face).
- Scripted props declare `front` in `params/props.yaml` (required; `make all` fails naming the prop without it):
  sign-frame the blank face; psd-panel the platform side (track behind, -Z); ticket-gate the lane face
  (flap and top overhang, passenger walks towards +X, reader pad at the -X entry end); escalator and
  escalator-concourse the right-hand side when riding up (lower landing at -X on y = 0, upper landing at +X); lift the
  landing doors.
- Values shared with the shell (asserted by `scripts/lib/scripted.ts`, so prop and shell cannot drift):
  psd-panel width/height = `params/shell.yaml` `psd.door_pitch` / `psd.height` (the shell's PSD header beam sits
  above the 2.4 m); ticket-gate length (along the passage) fits every `GATE-n` facility width; escalator length and
  width = the footprint shared by every ESC-P facility (17.5 x 1.6 m) and rise = `levels.concourse_ffl - platform_ffl`
  (8.0 m), so its overall height is 9.0 m (rise + 1.0 m balustrade above the step nosings), at 30 deg with 1.822 m
  landings.
- **Two escalator props.** `escalator` fits ESC-P1..P2 (platform to concourse, 8.0 m rise). `escalator-concourse`
  fits ESC-C1..C4 (concourse to street, `levels.street_datum - concourse_ffl` = 10.0 m): `variant_of: escalator` in
  `params/props.yaml`, so it has every value of the ESC-P prop (30 deg, steps, style) and only its `level`, and so its
  rise and length, differ. Overall [21, 11.0, 1.6] m with 1.840 m landings. Each prop's length and width are asserted
  against the ESC facilities of its own level. Its nodes are `escalator-concourse-*` (steps node
  `escalator-concourse-steps`). Place each at its shell anchor.
- **Moving escalator steps** (both escalator props). `<id>-steps` is an empty node (prop frame) with
  extras `pathStart` / `pathEnd` ([x, y, z] on the nosing line: the first incline step's nosing and the upper
  landing edge), `inclineDeg`, `stepPitch` (along the path) and `stepCount` (= path length / stepPitch). Its one
  child `<id>-step` is a single step mesh whose node origin is the step nosing, placed at `pathStart`. Draw it at
  `pathStart + (k * stepPitch + phase) * dir`, k = 0..stepCount-1, phase in [0, stepPitch), wrapping past
  `pathEnd`. The landing plates stay in `<id>-landings`.
- **Moving escalator handrails** (both escalator props). `<id>-handrails` is one primitive
  with its own material `mat.handrail-rubber` (a 64 px repeating rubber texture): per side one closed rounded loop
  whose top run is 1.0 m over the nosing line and whose ends turn down round semicircular newels into a return run
  hidden in the truss side panel. TEXCOORD_0 U = metres along the loop centre line x `uPerMetre` (U grows along the
  top run in +X, the riding-up direction); V runs round the section. Extras `scrollAxis: "u"`,
  `speedMatchesSteps: true`, `uPerMetre` (4): offset U by `stepSpeed * uPerMetre * t` in the steps' travel direction.
  The glass balustrades (`<id>-balustrades`) stay still; their ends follow the newel curve inside the loop.
- **Gates**. Moving parts rest **open** (inside the prop's budget size) with extras `restState: "open"`:
  `ticket-gate-flap-a` (+Z lane) / `-flap-b` (-Z lane), extras `slideAxis: "z"`, `slideDistance` ±0.25 m (close =
  translate by it; two closed flaps leave 0.1 m in the 0.6 m lane at the 0.9 m cabinet pitch). `ticket-gate-wide`
  ([2.0, 1.0, 1.5] m) is two 2.0 m cabinets across a 0.9 m accessible lane: leaves `-leaf-a` / `-leaf-b` (origin = hinge
  on the lane face at x 0), extras `hingeAxis: "y"`, `swingAngleDeg` -90 / 90 (close = rotate about local y; open
  they lie along their cabinet towards +X); outer faces carry `-flap-a` / `-flap-b`. Place it at one end of an array
  (preview: +Z end of GATE-1 and GATE-2, centre z 5.1); the flap at the array end closes nothing.
- **lift** (LFT-1, [2.0, 11.0, 2.0] m): glazed shaft = the LFT-1 void footprint, from the platform floor to
  `shaft_head` 3.0 m above the concourse floor (below the baffles and LED strips). Closed landing doors on the front
  (+Z) at y 0 and 8.0 (`lift-doors`). The car is node `lift-car` with extras `travelAxis: "y"` and
  `travelDistance: 8` (translate it by that to reach the concourse). The shell's LFT-1 anchor has `rotation_deg`
  -90, so placed by its anchor the door faces -X (`assumption`).
- **lift-street** ([2.0, 13.0, 2.0] m, `variant_of: lift`, level concourse): the same lift from the concourse floor to
  the street (travelDistance 10, shaft top 3.0 m above the street datum); nodes `lift-street-*`. Its size is asserted
  against the LFT-2 and LFT-3 footprints. Place it at those anchors.
- Street entrances have no prop: passages, wells, plinths and canopies are shell geometry around the `ENT-A` ..
  `ENT-F` anchors.
- psd-panel: the prop's own 0.3 m header (with the dark strip) sits inside the 2.4 m, so the door glass ends at
  2.1 m and the shell's 0.3 m PSD header beam stacks on top (accepted look, review M-1). The door leaves are
  separate nodes (`psd-panel-leaf-left` / `-right`) with node extras `slideAxis: "x"` and `slideDistance` (±1.0 m,
  door_opening / 2): translating a leaf by it opens it. Leaves run in front of the jambs and the fixed glass, so
  they slide without touching any part.
- Scripted props never use Permissive simplification (`config/optimize.yaml` `scriptedPermissiveLods: []`), and
  `make budget` checks their LOD1/LOD2 size too, within `scripted_lod_tolerance_m` (5 mm).

## Ratangga cars

- **ratangga-middle** (scripted) and **ratangga-head** (composite) share one cross-section and one livery
  (`params/props.yaml` `ratangga`, `scripts/blender/ratangga.py`): 20 m long, 3.0 m wide, 3.7 m high above the
  base y = 0 (rail top), flat sides up to the eave (3.2 m), quarter-ellipse roof curve, dark skirt block (bogies and
  underfloor equipment, not modelled separately) below the body underside (0.8 m), car floor / door sill at 1.15 m.
  Windows, window band and the blue stripe are flush cells of the side surface (the width stays 3.0 m
  exactly); the doors are separate leaves (below). Livery colours are sampled from public Commons photos (unwrapped side of `File:Jakarta_MRT_train.jpg`,
  cab front of `File:Jakarta_MRT_TS11_leaving_Haji_Nawi_Station.jpg`); never from an ad-wrapped side.
- Front +Z = right-hand side in the direction of travel; the head car's cab nose points to +X; gangways at the
  coupled ends (both ends of ratangga-middle, -X of ratangga-head).
- **Door alignment.** Four double doors per side (1.3 m) at the pitch car length / 4 = 5.0 m, centred at
  x = -7.5, -2.5, 2.5, 7.5 m in the car frame. `scripts/lib/scripted.ts` asserts: pitch = `params/shell.yaml`
  `psd.door_pitch`; doors per side x `track.train_cars` = `psd.door_count_per_side` (4 x 6 = 24); door width <
  psd-panel `door_opening` (2.0 m), leaving 0.35 m stopping tolerance each way; the last head-car door
  (outer edge 8.15 m) is on the body, before the nose joint (8.5 m).
- **Door leaves** (for the viewer). Each doorway is a hole in the side wall (the 20 mm outer seams stay on the wall)
  closed by two pocket leaves 20 mm inside the wall (`door_leaf_inset`, 30 mm thick), in front of a dark vestibule
  box 80 mm in (node `<car>-vestibules`, one mesh, `livery.window_band`; hide it while the interior shows). Nodes, per car (`<car>` = `ratangga-middle` or `ratangga-head-body`):
  `<car>-doors-right` (+Z) and `<car>-doors-left` (-Z), each with eight leaf children `<car>-door-<side>-<n><a|b>`:
  n = 1..4 from -X (door centres -7.5, -2.5, 2.5, 7.5 m, the PSD bays), a = the -X leaf, b = the +X leaf. Leaf
  extras `{ "slideAxis": "x", "slideDistance": -0.63 | 0.63, "side": "right" | "left" }` (the psd-panel convention,
  leaf width = door_width / 2 - door_seam): translating a leaf by it opens it into the wall pocket, a 1.26 m clear
  doorway; leaf transforms are identity at rest. Group extras `{ "side": "right", "sideNormal": [0, 0, 1] }` /
  `{ "side": "left", "sideNormal": [0, 0, -1] }`: the side's outward normal in the car frame.
  **Side convention:** right / left as seen standing in the car facing +X (the head car's cab direction) with +Y up:
  right = +Z, left = -Z, in every car's own frame (a car rotated 180° about Y swaps them in world terms). Open one
  side only, the one facing the platform: transform `sideNormal` by the car's world rotation and open the group
  whose world normal points at the platform. Both sides carry leaves; each leaf's inside face (seen from the
  saloon) has the door window pane (`livery.glass`), the dark centre seam and stainless elsewhere, no stripe. Each leaf has one child mesh `<leaf>-panel` with ONE opaque primitive: material
  `livery.door-leaf` (door finish, metallic 1, roughness 0.3) with the door, dark window, seam and stripe colours
  as vertex colours (`COLOR_0`, linear); three.js `GLTFLoader` sets `vertexColors` from it. Draw calls: 16 more
  per car (one per leaf). The leading car's platform side is right or left depending on the travel direction (the
  trailing head car is rotated 180° about Y). The head car's last +X leaf slides 0.28 m past the nose joint,
  hidden inside the nose.
- **Interior** (`ratangga.interior`, generic, Ratangga-plausible, no operator marks). Node
  `<car>-interior` (empty, extras `{ "showWhen": "doorsOpen or cameraNear", "hideWhileShown": "<car>-vestibules" }`)
  inside each car body, in the car frame, so it shares the car's transform and geometry clones. Show it while the
  doors are open or the camera is near and hide `<car>-vestibules` meanwhile; hide it otherwise.
  Children: `<car>-interior-saloon` (one mesh, materials `interior.floor`, `interior.lining`, `interior.window`,
  `interior.seat`, `interior.light` (emissive 2.0), `mat.stainless`): floor, side lining 80 mm inside the wall with
  a dark window band and the doorways open (stainless reveals), cove and flat ceiling (y 3.45), end walls with a dark
  gangway / cab door panel, longitudinal bench seats between the doors, two stanchion poles by each door, an overhead
  grab rail per side with hanging handles over the benches, two ceiling light strips, a display housing above
  every door and an end screen (draft screen) at every bench end beside a door: a stainless frame (`mat.stainless`)
  round a glass panel (`interior.screen_glass`, alphaMode BLEND, alpha 0.35), 0.55 m out from the lining, 0.2 to
  1.8 m above the floor, on the door side of the bench end (bench ends at the car end walls have none). Middle car 16
  screens, head body 14; all in the saloon mesh (one more primitive, so one more draw call per shown car). `<car>-interior-display-right` (+Z) and `-left` (-Z): the door indicator screens, ONE quad per door
  (n = 1..4 from -X, centred over the door), material `interior.display` (a 4 x 4 blank texture as base colour and
  emission, strength 1), `TEXCOORD_0` 0..1 per quad; extras `{ display: "door-indicator", side, doors: 4, aspect: 4 }`.
  Screen 0.64 x 0.16 m (aspect 4:1, e.g. a 512 x 128 canvas), lower edge 0.07 m above the door head (y 3.07). UV
  orientation: texcoord (0, 0) is the screen's top-left as seen from inside the car (the right side faces -Z, so its
  left edge is at +X), so a `CanvasTexture` with `flipY = false` (as for glTF textures) shows upright, unmirrored.
  Drive it with `material.map = material.emissiveMap = canvasTexture`, `material.emissive = white` (clone the
  material per side or per car to show different text). Triangles: about 5,200 per car (seats, poles, rails,
  handles, lights, housings, end screens: 60 each); the screens are 8 triangles per side. lod0 totals: middle 8,640,
  head 8,860.
- **Stopping datum.** Cars are coupled end to end at their 20 m length (no coupler gap). A stopped six-car train
  has its car origins (prop root, x = 0 of each car) at PSD bay boundaries: with the 24 bays of one platform side
  centred on the PSD anchor (`PSD-1` / `PSD-2`, x = 0) and running from -60 to +60 m, car k (k = 0 the leading head
  car) sits at x = ±(50 - 20 k) m in the travel direction; the leading nose tip is nominally at ±60 m (±0.1 m with a
  Tripo3D nose). Every car door centre is then a PSD bay centre. The trailing head car is a ratangga-head rotated
  180° about Y.
- **Vertical datum.** The car base y = 0 is the rail top and the car floor is 1.15 m above it. The shell's
  rail top (`SHELL-rails`) is `track.bed_depth` = 1.15 m below the platform floor, asserted equal to the car's
  `floor_height`. A car placed with its base on the rail top (y = platform_ffl - 1.15 in the shell frame)
  has its floor level with the platform. Viewer: stop cars with the floor at platform level.
- **ratangga-head = body + nose** (`scripts/compose.ts`): root `ratangga-head` with sub-nodes `ratangga-head-body`
  (18.5 m: car length minus the 1.5 m nose module, `config/budget.yaml` `parts.ratangga-head-nose`) and
  `ratangga-head-nose`. The nose is the Tripo3D `raw/props/ratangga-head-nose.glb` when `nose: tripo` and the file
  exists, else the scripted nose (`nose: scripted` forces it). Either nose is rotated (Tripo3D: `rawFront` to +Z),
  scaled by ONE uniform scale (least squares of its rear-face width and height against the body's joint
  cross-section; never per axis) and translated (rear face on the joint, lowest point on y = 0, rear face centred
  on Z). The rear face is the slab of vertices within `joint_slab_ratio` (5%) of the nose length from its rear end.
  The residuals at the joint must stay within `nose_fit_tolerance_m` (50 mm) and the composed length within
  `scale_tolerance` (0.5% of 20 m), else the build fails: width and height of the rear face, crown (step in the roof
  line) and roof (the roof curve: the worst half-width difference of both joint faces at `roof_probe_heights`,
  eave 3.2 m, 3.45 m and 3.6 m). A Tripo3D nose's base-colour
  textures are repainted onto the livery by palette mapping (blue texels to the stripe or navy cab colour, silver
  mid tones rescaled to the body colour, dark glazing, bright lights and other hues such as the red destination
  display untouched).
- `make budget` for the composite: body sub-node exact (±1 mm) at 18.5 x 3.7 x 3.0 m, overall length 20 m ±0.5%,
  height and width ±50 mm, X/Z centre within the same tolerances (the body stays fixed, so a slightly long nose
  shifts the centre), nose within 20,000 triangles, whole car within 50,000; LOD1/LOD2 the overall rule. The
  composite never uses Permissive simplification (like scripted props).

`scripts/optimize.ts` applies this to raw Tripo3D output: it rotates about Y so `rawFront` faces +Z, applies
**one uniform scale** so the model's longest side equals the budget's longest side (never per axis), then
translates the base to y = 0 and centres X/Z, and fails if the long side is not along `longAxis`. The scale is
recorded per prop as `uniformScale` in `manifest.json` (via `dist/scale.json`). Scripted props and placeholders are
built in the convention already and are not scaled. `make all` and `make check` fail (naming the prop) when a prop YAML has
no valid `orientation.front` / `orientation.rawFront`. `make budget` fails when a Tripo3D prop's longest LOD0 side
is not the budget's longest side (on the same axis, within `scale_tolerance`, 0.5% of its length) or either other side differs from
the budget by more than `size_tolerance` (25%) after that scale (wrong proportions); when a scripted prop differs
from its budget size by more than `scripted_size_tolerance_m` (1 mm) on any axis; when a placeholder differs by
more than 25% on any axis; or when a LOD0 min y / X-Z centre is more than `floor_tolerance_m` (1 mm) off. Orientation is post-processing only: it is not sent to Tripo3D and not part
of the config hash in the ledger. Props not yet generated declare `rawFront: "+z"` as an assumption to verify
after generation.
