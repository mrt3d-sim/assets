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
  x -256.8..143.2, z -10..10; the concourse level ends at x -189.6, `box.concourse_x0`); the 125 m platform stays centred on x = 0, with an end wall at
  each end and a solid piece from it to the first screen door. Platform floor y 0, concourse floor y 8, street datum y 18 (business-site depths 18 m / 10 m,
  finished floor assumed). The public concourse
  is the union of `concourse.public` rects (the hall x -49.7..52 across the full width, a corridor along the -Z wall
  to x -140.32 with a stub); walls round that union close off the back of house (no interiors). Rails, trackbed,
  outer platform walls and the panel over the tracks (top at y 5) span the whole box, concourse floor and ceiling the concourse level. Concourse-level ESC-C / STR-C
  stand outside the box, in the
  entrance passages (`entrances[].passage` rects, part of the open area, so the box wall is open at each passage
  mouth): `SHELL-passage-floor` / `-walls` / `-ceiling` (concourse level, lightmapped), the ceiling
  open over each well (`entrances[].wells`, which hold the street escalators and stairs) and street lift.
  `SHELL-wells`: walls round each well and street lift from the top of the passage ceiling (15.5) to the plinth underside.
- Ceilings (heights judged from photos, `assumption`): corridor and passages at y 11.2 (`levels.concourse_height`), the hall at 11.1
  (`concourse.ceiling.hall_height`), all closed up to 15.5 (`levels.roof_height`). Along the middle of the hall one shallow barrel vault per bay: 7.4 m wide, an
  upright edge of 0.35 m, the crown at 12.4. A bay ends at the beam over each pair of columns and 0.45 m before the ticket office of a gate line. The platform has 3.4 m
  (`levels.platform_height`): a panel closes the gap between the header of the screen doors and the ceiling, and blades of 100 mm cross its middle, z -3.3..3.3
  (`SHELL-baffle-NNNN` from south to north, children of `SHELL-baffles`, one mesh for all). A blade over an opening is left out.
- Columns (`SHELL-concourse-columns`, `SHELL-platform-columns`, lightmapped): round, 1.15 m thick, in pairs at z -2.5 and 2.5. Their places follow from the gate lines:
  `columns.pairs_between_gates` (5) pairs at one pitch between them, none in a gate line itself, `pairs_beyond_gates` (1) beyond each, and on the platform the same
  pitch on to 2 m before the end walls, so each pair of the hall stands on one of the platform. shell.py raises when one meets a stair, a railing, a gate, a room or a
  passage mouth.
  `SHELL-street` has a node for each of its parts: `SHELL-plinths` over the passages, and where `entrances[].plinth` names another slab: round the stair of C in the road and under the house of B (top = street datum 18, 0.6 m thick, open
  over wells and lifts), `SHELL-canopies` of the unstyled entrances C, D, E and F (corner posts and roof, top at 21.0), and those
  under "World details". A viewer that draws its own street hides them by name. Stairs (`SHELL-stairs`, params `stair`) rise 8.0 m on the platform
  (STR-P, 17.1 m long) and 10.0 m to the street (STR-C and the plain Entrance C stair of `street_stairs`, 21.6 m):
  1/6 m risers, 0.3 m treads, flights of 12 risers with 1.2 m landings, solid down to the floor (`steps` gives one stair another number of risers, and shell.py says which
  length that needs; `middle_rail` puts a handrail on posts in its middle, as on STR-P3); grey stone treads
  (`mat.stair-stone`) with a flush dark nosing strip on every tread and landing (`mat.stair-nosing`, 50 mm). Every
  exposed side carries a glass balustrade with a top rail (`SHELL-glass` / `SHELL-steel`, 1.1 m over the nosings) up
  to the ceiling, where the side of the opening becomes the wall; every side carries a handrail (`SHELL-steel`,
  0.9 m, level over landings and 0.3 m past both ends). The Entrance C stair fills its passage from wall to wall (`enclosed`) and runs from the
  south wall of its link through the box roof and the road slab, both open over it, up to the middle of the road. Its canopy covers only the landing at the street end: over the whole stair it would take the light from its foot.
  The stair and the escalator of a platform group share one opening in the concourse floor. It ends at their heads and starts where the stair would have less than
  `stair.headroom_min` (2.1 m) under the platform's ceiling, 1.8 m from its foot.
  `SHELL-tactile` (`mat.queue-line` yellow): a 0.6 m tactile warning strip across every stair and escalator,
  0.3 m beyond its bottom and top end, 12.5 mm proud of the floor. Concourse and passage floors
  (`mat.floor-concourse`): light warm-grey granite base-colour texture (`floor_texture`, 4 x 4 tiles of 0.6 m with
  subtle joints) on the metre box projection `TEXCOORD_0`, repeating every 2.4 m via `KHR_texture_transform`. On parts without such a
  texture that projection is all zeros in the packed file.
- World details (all positions and sizes `assumption`, generic, no lettering). **I1 floor bands:**
  `SHELL-floor-bands` (child of `SHELL-tactile`, so the cutaway ghosts it with the floors; unlit): dark charcoal
  wayfinding bands (`mat.floor-band`, 4 mm proud) across the south corridor at the entrance mouths and across the
  unpaid halls, and on the platform across the floor in front of each group, queue line to queue line;
  dark tactile guide strips (`mat.tactile-guide`, 0.3 m wide, 8 mm proud, under the 12.5 mm yellow warning strips)
  along the corridor centre to GATE-1 and before it from the west gates round its ticket office to the east ones, the same before GATE-2 and on to the cross corridor
  between the Entrance F drop and the Entrance B neck, and on the platform from each group's warning strips to both PSD queue lines
  (`params/shell.yaml` `floor_bands`; shell.py raises if one leaves its floor or crosses an obstacle). **E1
  entrances:** entrances with a `style` get a styled street end instead of posts and a flat roof, node
  `SHELL-entrance-<letter>` (child of `SHELL-street`, extras `entranceStyle`). `SHELL-entrance-A` (`canopy`): a white
  flat cantilevered roof (`mat.canopy-white`, top 21.0, 1.4 m past the open front) over the whole well with soffit
  panel joints and two rows of recessed linear lights (`mat.led-strip`), framed glass side and back walls
  (`mat.glass-green` up to 1.1 m, `mat.psd-glass` above, 0.3 m vent gap under the roof). `SHELL-entrance-B`
  (`portal`, one house over both wells and the lift): a box clad in dark-grey panels (`mat.portal-cladding`, top 22.5), closed on
  its sides and at the back, over a 3.2 m recessed opening to the road with a front frame and a grid of square downlights (`mat.led-strip`). Both: the plinth is a raised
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
  round the opening of every platform group in the concourse floor and every entrance well in the street plinths, open where an
  escalator or stair lands, set back `railings.setback` outside the edge. Static glass and stainless are
  merged by material: `SHELL-glass` (railings, paid-area fences, ticket office windows, shopfronts) and
  `SHELL-steel` (railing and fence rails, office counters, amenity door leaves, staff door frames). Paid area: a
  glass fence (railings dims) along z -7.2 from GATE-1 to GATE-2, and in each gate line wherever neither gates nor its ticket office stand, up to the +Z box wall. Its one opening is
  the side exit (`paid_area.side_exit`, x -5.85..-1.65): three gates and a wide one, no facility, turned so that one walks out into the free passage; they are placed by
  `tools/preview/placements.json` and stand inside the paid area. A gate line
  (`gate_line`) is one facility: a group of gates on each side of a ticket office, `lanes` (4 and 4) and the side of the `wide` gate as numbers; shell.py raises when they do
  not fit between the fence and the wall. Staff doors: nodes `SHELL-staff-door-1` (S, corridor end wall
  x -140.32, hinge z -6.6), `SHELL-staff-door-2` (N, hall wall x 52, hinge z 7.1), and in the corridor's east wall, z -2.5, `SHELL-staff-door-3` (prayer room, hinge x -73.5) and
  `SHELL-staff-door-4` (health post, hinge x -78.5), at the hinge on y 8, unrotated, each with child `SHELL-staff-door-<n>-leaf` (closed, in the wall opening), extras `{ hingeAxis: "y",
  swingAngleDeg: 90, restState: "closed" }` (open = rotate the node by swingAngleDeg about +Y, into the concourse);
  the opening is cut in the public boundary wall with a dark reveal. Rooms against a public wall (`params/shell.yaml`
  `ticket_offices`, `amenities`, `retail_units`), walls in `SHELL-concourse-walls` (lightmapped): a ticket office and a retail unit (glass front) at each end wall of the hall,
  toilets and nursing room (solid fronts, closed door leaves) in the paid area; and in the middle of each gate line a ticket office that stands free, with windows on three
  sides and a closed door in one side, right behind its front and before the gates: at its back the opening of the stairs begins. The prayer room and the health post have their doors and pictograms, no rooms. `SHELL-kiosks`
  (`mat.wall-panel`, screens `mat.sign-panel`): 7 generic kiosks (vending, ATM, top-up) and 2 info counters.
  shell.py raises if a room, door, kiosk, counter or fence overlaps a void, a passage or its mouth, a group of gates, a column
  or another of them. Walls round the stairs of the platform (part of `SHELL-platform-walls`, light panels, `assumption`): one round every group of
  stairs and escalators, from the floor to the ceiling, along both sides from the head to the end of the escalator or of the handrails, whichever reaches
  farther, and across the end under the head. Only the front is open. It is 12.5 cm thick, the gap between the stairs and the columns: its inner face
  is the side of the opening above, its outer face touches the columns; at the front it goes on past the line where it touches the column beside it, or a slit would stay. On that side the stair has a handrail on the wall and no glass. There is no wall in
  the middle of the platform.
- Shell lighting: `SHELL-led-strips` (on the platform a row on each side of the blades, and across every way up, between its walls, one lamp between two blades
  over the first steps and one on the edge of the ceiling where the opening begins; small lamps on the tunnel walls, one every 10 m; a strip across a vault for about every 4.3 m of it; a lamp in each ticket office and shop, one of 2.4 m before each door of the toilets and of the nursing room, and one in every niche of 1 m or more
  between the rooms at the end walls of the hall, or between a room and the corner (`led.niche_min`); three rows
  along the rest of the concourse, without pieces under 2 m; one row in each
  passage rect along its walking direction, cut over voids, rooms, wells and street lifts; it hangs on the centreline, but at D and along the
  escalator of B, where the well lies on that line, in the middle of the free side) uses the emissive `mat.led-strip` (6500 K, strength 2.0
  via `KHR_materials_emissive_strength`). 6500 K converts to sRGB `#FFFEFA`, the design "cool-white"
  (`params/shell.yaml`); the lightmap bake uses the same colour. Floors, walls, ceilings, columns and trackbeds carry a baked lightmap per level (`lightmap-platform`,
  `lightmap-concourse`): Cycles diffuse irradiance without albedo (256 spp on the concourse, 128 on the platform, fixed seed), denoised with OIDN on
  the float bake (`lightmap.denoise`; it gets an even albedo and normal wherever light falls, because with the light alone it takes noise for a
  texture here and there and leaves it in patches; and it gets noise like that of the face for the margin round every island, because the bake
  repeats the noise of an edge there in streaks, which stayed as stains; texels whose centre lies inside another part, like the top of a wall in the
  ceiling, or the floor under a stair or a thin wall, count as margin, because beside a black edge the stains stay too, and where a strip of such a texel is
  free, its little light darkened the row beside it: by a third below the ceiling, by more on the floor along the walls round the stairs; where the same surface goes on in another sheet of the lightmap, or at the
  other end of its own, as round a column, the margin gets the light of that side, before each run and once more after the last, because with every sheet
  on its own both ends ran flat and a line stood on every column; the light is the mean of `lightmap.denoise` runs, eight, each with other
  noise in the margin; then all of it once more from that light, with the noise of the texels shuffled up to `lightmap.margin_px` far, because
  a few texels that happen to be dark together left a stain), linear, multiplied by `lightmap.exposure` (12.8) and clamped to 1. In the packed
  file its smaller sizes are means: the filter the encoder uses otherwise sharpens, and beside a lamp they went brown. The encoder takes them as
  of sRGB colours, so from afar the edge of a lamp is a little too bright. Texel
  density: the meshes are split at `lightmap.island_cuts_x` (hall end walls,
  platform ends) so no UV island spans the 390 m box, faces that are flush against other geometry or look out of
  the model get no atlas area, and the islands are repacked to fill it: >= 7 px/m on every visible face (was 5.1;
  tests/shell.test.ts also bounds grain and mottle on the passage and concourse walls). The faces without area share one square of a quarter
  texel, and the last of them to be baked decides its light; `make optimize` gives it an even light on both levels, because the floor views show some of those faces: the
  outer edge of the slab, the outer sides of the track beds (`lightHiddenFaces` in scripts/texture-edit.ts). glTF has no lightmap slot, so it is stored as `occlusionTexture` on `TEXCOORD_1`, with
  material extras `{ "lightMap": "<image>", "lightMapTexCoord": 1, "lightMapExposure": 12.8 }`; a viewer divides its intensity by that exposure. Lightmapped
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
  info`). Signs carry letters, numerals and original pictograms, no words: a badge letter A-F, platform 1/2,
  or the station code "BHI". Only the sign over the side exit has words, "Keluar / Exit" (`text`). Directional signs carry a white arrow (`arrow` in `params/signage.yaml`: left, right
  or ahead); entrance signs point to the side on which their stair or escalator starts. Each
  sign mesh has two primitives: the textured front (`mat.sign-<id>`, facing +Z) and the back, facing -Z, so it stays visible from behind with
  back-face culling on. Every sign that hangs has a face there too: with `both_sides` the same one (the numbers and the exit signs over the lanes of the
  platform), with `back` one of its own (`mat.sign-<id>-back`; backs that look alike share one picture): at the foot of a stair or escalator the train, the platform
  and an arrow to its side, behind the letter of an entrance the train and an arrow to the nearest gates, behind the others their own symbol without an
  arrow. The back of a sign on a wall is plain (`mat.sign-panel`). All are matt (roughness 1), or a sign would mirror a lamp and turn grey.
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
- Crowd figures: every vertex of the six figures on their feet (all `crowd-*` but `crowd-wheelchair`) has `_PART`, four unsigned bytes: the part of the
  body (0 trunk, head and backpack; 1 thigh, 2 shin, 3 upper arm, 4 forearm on the left, +X; 5 to 8 the same on the right), then, in whole
  centimetres over the soles, the joint it hangs on, the next joint (of the trunk: the neck) and the hip. With it an app can let them walk, run and ride in
  its vertex shader, without a skeleton. `scripts/body-parts.ts` writes it on the fitted LOD 0, with the heights of each figure in `JOINTS`; the simplifier
  keeps it, so all LODs agree.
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

## Frame and sources of the plan

There is one frame, for `params/shell.yaml`, `params/signage.yaml`, `work/raw/`, `dist/`, `tools/preview/`, this document and `viewer`: metres,
+X north, +Y up, +Z east, origin in the middle of the platform floor. Entrances A and B are on the west side of the street, C in the middle
of the road, D, E and F on the east side. Track 1 is west, track 2 east (`platform/docs/research/station-mirror.md`).

- **From the station plan of the business site**, traced ("layout v2 trace" in the file): the box, the corridor and the passages from the hall and the corridor to the entrances.
- **From the public map, inside the station:** the length of the platform, the end walls of the hall, the gate lines, the stairs, escalators and the lift of the platform. The two
  gate lines stand 62 m apart where the map has 51 to 62 m, and the end walls 3 m farther out on both sides, because stairs for 8 m of height are longer than the mapped ones.
- **From the plan in the station and from photos**, looked at and not copied: the order of the rooms, the ticket office in each gate line, the columns, the vaults and the heights of the
  ceilings. Their numbers are judged by eye, `assumption`. What only the owner can see on site is a number or a switch: `steps` of STR-P3, `gate_line.lanes` and
  `wide`, `columns.pairs_between_gates`, `rotation_deg` and `doors` of LFT-1. A plan that they break does not build, or the tests of the plan that `make dry-run` runs first are red.
- **From the public map** ("map of 24 December 2026" in the file, with the number of the way): where the stairs, escalators and lifts to the street stand. The map is
  OpenStreetMap, © OpenStreetMap contributors; `platform/docs/research/street-reality.md` has the measurements. Both lifts stand exactly there. The ends of
  stairs and escalators are off by more than a metre, because every flight here is straight and 21 to 21.6 m long: up to 15.7 m at B (two flights
  with a turn on the map), 3.9 m at A, 2.9 m at E, 2.4 m at F, 2.0 m at D, 1.7 m at C. C and D also stand 1.3 to 1.7 m to the side of
  their mapped line (D keeps that of the station plan).
- **Before batch A7.3** the file held the trace as it was drawn, with east and west exchanged above the platform, and two scripts turned the
  built file over and moved three entrances. A `work/raw/shell.glb` from before that batch is still in the old frame, so `make optimize` must
  not get it any more: it needs a bake from the new plan.
- **To make `dist/` again without a bake:** `make -o work/raw/shell.glb optimize manifest`, with a `work/raw/shell.glb` that was baked from this plan (it is not in
  git). Without `-o`, `make optimize` also bakes when a source of the shell only has a newer date, for example after git wrote it again.

## Dry run of the bake

`make dry-run` builds the shell from `params/shell.yaml` as `make shell` does, with every check, the cuts and the layout of the lightmaps, but
without the light: about a minute instead of half an hour. It writes only to `work/dry/`, and it cannot bake: it sets `NO_BAKE`, with which the one
call of Cycles (`scripts/blender/compat.py`) refuses.

- **What it prints:** for each zone what moves, what is new and what is gone against `dist/shell.glb`, in metres and in the frame of `dist/`, and how
  long its light would take. The zones are `street` (passages, wells and all that is outside the box or above the concourse roof), `corridor` (the
  concourse south of the hall), `hall` (the rest of the concourse) and `platform`.
- **How it compares:** surfaces, not triangles, and less than 1 cm is no move. A part that goes the same way as an anchor within 13 m is named with that anchor.
- **Minutes:** texels x samples x the speed of the bakes of December 2026 (`SPEED` in `scripts/dry-run.ts`), so a range.
  It goes from the fastest to the slowest of ten bakes; the shortest took 28 minutes for both levels, the longest 56. `make shell` always bakes both.
- **Same shapes and layout as in the last bake:** said of a level when all its shapes and their places in the lightmap are those of
  `work/raw/shell.glb`. The light inside that file is the old light, and it still fits them. One change lays out the whole lightmap of a level anew.
- **What it does not see:** which way a door swings, the parent of a node, the name of a node that is no anchor, faces turned inside out,
  lamps, colours and samples, and light that falls through an opening from the other level.
- **After a pull** `make optimize` can start the bake: git gives every file it writes a new date, and a source of the shell is then newer than
  `work/raw/shell.glb` (`make -n optimize` shows it and runs nothing). When the dry run says that nothing moves and that both levels have the
  same shapes and layout as in the last bake, and no lamp or colour has changed either, run `make params && touch work/raw/shell.glb` once (without
  `make params` a plan with a new date still bakes: make writes `work/shell.params.json` first, and that is newer again). It holds for every
  later `make optimize`, and a change of the plan still bakes. `make -o work/raw/shell.glb optimize manifest` holds for that one call only, and
  it takes the old shell also when the plan has changed. `make all` always bakes.
- **When only glass or a rail moves:** `make shell-keep-light` makes the dry run and gives its shell the light of the last bake as the new `work/raw/shell.glb`
  (`keepLight` in `scripts/lightmap.ts`). It refuses when a part with a place in a lightmap, or a lamp, is not the same to the last bit, colours included; the samples,
  bounces, ambient light and exposure of the bake it cannot see. What has changed keeps its old shadow, so look at the floor there.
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
  sign-frame the blank face; psd-panel the platform side (track behind, -Z); ticket-gate a lane face
  (both are alike; the passenger walks towards +X, the reader is at the -X entry end); escalator and
  escalator-concourse the right-hand side when riding up (lower landing at -X on y = 0, upper landing at +X); lift the
  landing doors.
- Values shared with the shell (asserted by `scripts/lib/scripted.ts`, so prop and shell cannot drift):
  psd-panel width/height = `params/shell.yaml` `psd.door_pitch` / `psd.height` (the shell's PSD header beam sits
  above the 2.4 m); ticket-gate length (along the passage) fits every `GATE-n` facility width; escalator length and
  width = the footprint shared by every ESC-P facility (17.5 x 1.6 m) and rise = `levels.concourse_ffl - platform_ffl`
  (8.0 m), so its overall height is 9.0 m (rise + 1.0 m balustrade), at 30 deg with 1.822 m
  landings; Ratangga cars: gauge of the bogies = `track.gauge`, floor height = `track.bed_depth`, doors as under "Door alignment".
- **Two escalator props.** `escalator` fits ESC-P1..P2 (platform to concourse, 8.0 m rise). `escalator-concourse`
  fits ESC-C1..C4 (concourse to street, `levels.street_datum - concourse_ffl` = 10.0 m): `variant_of: escalator` in
  `params/props.yaml`, so it has every value of the ESC-P prop (30 deg, steps, style) and only its `level`, and so its
  rise and length, differ. Overall [21, 11.0, 1.6] m with 1.840 m landings. Each prop's length and width are asserted
  against the ESC facilities of its own level. Its nodes are `escalator-concourse-*` (steps node
  `escalator-concourse-steps`). Place each at its shell anchor.
- **One line for each escalator prop**, the floor line: level, a bend of 1.35 m radius (6 straight pieces of 5 deg), the
  incline, the same bend back, level. Steps, skirts, glass, brushes and handrails lie straight above it, each at its own height.
- **Moving escalator steps** (both escalator props). `<id>-steps` is an empty node (prop frame) with the extras `path`, the
  points that the front edge of a tread runs through as x, y, x, y, ... (z = 0, from the lower landing to the upper one), and
  `stepPitch`, the distance of the steps along it (0.4 m, the depth of a tread). The path is a whole number of pitches long
  (47 steps, `escalator-concourse` 57). Its one child `<id>-step` is a single step with its front edge on the last point.
  Draw it, always level, `k * stepPitch + phase` along the path, k = 0..steps-1, phase in [0, stepPitch), wrapping past the
  last point. Both ends of the path lie under the landing plates, so nobody sees a step appear or vanish, and the first two
  to three steps are level. A riser is an arc round the back edge of its own tread: the step below touches it at every height.
- **The metal of an escalator** is one material, `mat.escalator`: a repeating texture of one rib (U counts the ribs, V stands
  still) times the vertex colours, which hold the yellow lines, the darker risers and the warm edges of the combs. What stands
  is `<id>-body` (side panels, landing plates with their combs, rails, brushes, and where a handrail goes into the side panel a round black inlet, which hides the point that it would end in). The step has a copy, `mat.escalator-step`,
  that is not drawn from behind. The amber lamps beside the combs are `<id>-lamps` (`mat.escalator-lamp`, emissive).
- **Moving escalator handrails** (both escalator props). `<id>-handrails` is one primitive
  with its own material `mat.handrail-rubber` (a 64 px repeating rubber texture): per side one closed rounded loop
  whose top run is 1.0 m over the floor line and whose ends turn down round semicircular newels into a return run
  hidden in the truss side panel. TEXCOORD_0 U = metres along the loop centre line x `uPerMetre` (U grows along the
  top run in +X, the riding-up direction); V runs round the section. Extras `scrollAxis: "u"`,
  `speedMatchesSteps: true`, `uPerMetre` (4): offset U by `stepSpeed * uPerMetre * t` in the steps' travel direction.
  The glass balustrades (`<id>-balustrades`) stay still; their ends follow the newel curve inside the loop.
- **Gates**. Moving parts rest **open** (inside the prop's budget size) with extras `restState: "open"`:
  `ticket-gate-flap-a` (+Z lane) / `-flap-b` (-Z lane), extras `slideAxis: "z"`, `slideDistance` ±0.25 m (close =
  translate by it; two closed flaps leave 0.14 m between them at the 0.9 m cabinet pitch). `ticket-gate-wide`
  ([2.0, 1.0, 1.5] m) is two 2.0 m cabinets across a 0.9 m accessible lane: leaves `-leaf-a` / `-leaf-b` (origin = hinge
  on the lane face at x 0), extras `hingeAxis: "y"`, `swingAngleDeg` -90 / 90 (close = rotate about local y; open
  they lie along their cabinet towards +X); outer faces carry `-flap-a` / `-flap-b`. Place it at one end of an array
  (preview: +Z end of GATE-1 and GATE-2, centre z 8.25); the flap at the array end closes nothing.
- **Look of a gate** (`scripts/blender/fittings.py`): a folded steel hood, as wide as the budget, on a body 20 mm narrower on each side and
  30 mm shorter at each end (`-body`); a dark console let into the sloping entry end between two cheeks (`-top`, which also holds the joints, the gap
  under the hood, sensors, the cover with the slot that a flap comes out of, plinth and rubber); the yellow field round the reader and the three strokes on it (`-reader-pad`);
  and what glows green, the arrow in the entry end and on the screen a bar, an arrow and two lines, no text (`-lamp`, material `mat.gate-lamp`, emissive). Every mesh has one material: the viewer merges the
  gates by material and takes one from each mesh. `-lamp`, the rubber `-flap-a-edge` / `-flap-b-edge` and the clamps `-leaf-a-clamps` / `-leaf-b-clamps`
  are nodes that LOD0 alone has; the others are in every level. Proportions by eye from photos of several makers' gates on Wikimedia Commons:
  `File:MRT_Jakarta_ticket_gates.jpg`, `File:Gerbang_modul_kartu_kredit_dan_allride_charm.jpg`, `File:Faregates_at_BRT_Sunway_Lagoon.jpg`,
  `File:201701_Ticket_Barriers_at_Bang_Wa_Station.jpg`, `File:Newton_MRT_Station_ticket_barriers_20161203.jpg`; no maker's design, no sign or name.
- **Levels drawn by Blender.** Gates, screen doors, lifts, ticket machine and train have all three from Blender (`scripts/blender/props.py` `OWN_LEVELS`): small parts go
  from one level to the next, outline and nodes that move stay, and `make optimize` simplifies nothing. What stands in or out at LOD0 is painted on at
  LOD1, as reader and windows of a gate, display and call panel of a lift. Gate 1,186 / 132 / 100 triangles, wide gate 2,480 / 260 / 200,
  screen door bay 1,222 / 344 / 248, lift 3,872 / 244 / 156, street lift 2,854 / 212 / 146, ticket machine 3,180 / 898 / 362.
- **Look of a lift**: posts in the corners, bars across the glass (at hand height, at the head of the doors, between the floors about every 1.3 m),
  a plinth, a band in front of the upper floor, a cap; round each pair of doors a steel portal with a display and a call panel;
  in each leaf a narrow window; guide rails behind the glass; and a car that one can see into, with panels, handrails, buttons, floor and ceiling.
  Beside the guide rail on the +X side hangs a counterweight on its ropes, over the upper floor because the car stands at the lower one, and under the cap
  lie the wheel and the motor of the ropes (LOD0; two plain sheets on LOD1, none on LOD2).
  The glass is one sheet on each side that shows from both sides, for every further layer makes the pale panes whiter.
  Dark parts are COLOR_0 on `mat.stainless` and `mat.wall-panel`: five meshes with one material each. LOD0 alone has a sixth, `<id>-lamp`: in the display
  the arrow that leads to the other floor and the ring round the call button, lit with the green of the gates. LOD1 and LOD2 are drawn in sheets
  that show from both sides. Proportions by eye from photos on Wikimedia Commons: `File:Taipei_MRT_Elevator-2.JPG`, `File:Bahnhof_Frankenthal_Süd.jpg`,
  `File:Fukuoka_Airport_Domestic_Passenger_Terminal_Bldg_The_elevators_in_the_atrium_Hakata-ku_Fukuoka_20250304_152738.jpg`.
- **tvm** (ticket machine, [0.798, 1.9, 0.958] m, the box of the generated model before it): two steel cheeks that swing back beside the screen,
  under a steel lid the head with the lit word TIKET and a lamp on its underside, a dark console that leans back by 11 degrees, a ledge, a dark door
  with the tray, two kick plates. On the console a screen in a black bezel, under it the yellow field for cards, the slot for new tickets and
  the one for coins, at the right loudspeaker with call button, slot for notes and card terminal. The screen shows plain fields, no text; its glass is a nearly black
  metal, for plain glass mirrors the light of the ceiling over it. The viewer
  draws a small prop from its first mesh with one material, so `scripts/compose.ts` turns the plain materials into fields of three small textures
  (colour, finish, light); what shines is emissive at strength 1, also on LOD1 and LOD2. LOD1 has the same parts painted on. No maker's design and no
  mark; proportions by eye from photos on Wikimedia Commons: `File:Jakarta_MRT_ticket_vending_machine.jpg`, `File:Ticket_machine_in_Singapore.jpg`,
  `File:TE7_Bright_Hill_MRT_Ticketing_Machines.jpg`, `File:Fastrack_ticket_machine.jpg`.
- **lift** (LFT-1, [2.0, 11.0, 2.0] m): glazed shaft = the LFT-1 void footprint, from the platform floor to
  `shaft_head` 3.0 m above the concourse floor (0.1 m below the hall's ceiling). Closed landing doors on the front
  (+Z) at y 0 and 8.0 (`lift-doors`), and with `doors: both` at the facility on the back too, as LFT-1 has them. The car is node `lift-car` with extras `travelAxis: "y"` and
  `travelDistance: 8` (translate it by that to reach the concourse). The shell's LFT-1 anchor has `rotation_deg`
  -90, so placed by its anchor the front faces -X, to the middle group, and the back +X, to the north stair (`assumption`).
- **lift-street** ([2.0, 13.0, 2.0] m, `variant_of: lift`, level concourse): the same lift from the concourse floor to
  the street (travelDistance 10, shaft top 3.0 m above the street datum); nodes `lift-street-*`. Its size is asserted
  against the LFT-2 and LFT-3 footprints. Place it at those anchors.
- Street entrances have no prop: passages, wells, plinths and canopies are shell geometry around the `ENT-A` ..
  `ENT-F` anchors.
- psd-panel: the prop's own 0.3 m header (with the dark strip) sits inside the 2.4 m, so the door glass ends at
  2.1 m and the shell's 0.3 m PSD header beam stacks on top (accepted look, review M-1). The door leaves are
  separate nodes (`psd-panel-leaf-left` / `-right`) with node extras `slideAxis: "x"` and `slideDistance` (±1.0 m,
  door_opening / 2): translating a leaf by it opens it. Leaves run in front of the jambs and the fixed glass, so
  they slide without touching any part. The jambs belong to `psd-panel-frame`. Steel that lies flat
  mirrors the light panels of the viewer's surroundings as a white strip, so the top of the sill is matt and darker
  (`mat.psd-sill`, a second primitive of the frame; its front keeps the steel of the posts), nothing but black rubber lies at the foot of
  a leaf or a pane, and no pane has an underside. COLOR_0 on `mat.psd-sill` is half as light beside the doorway as in it, so the way in reads as a mat between two sills. Leaves and fixed glass stand on a kick plate, the glass set in behind black
  rubber. The fixed glass is printed black all round, over its frame too; a leaf shows its steel frame round the glass. A frosted stripe runs across both at eye height. The leaves have a lock, a grip and rubber where they meet, the header has joints and a slot under it, and between the posts of two bays runs a dark
  joint. What is dark in header, posts and jambs is part of `psd-panel-header-strip`; round the panes and on the leaves it is COLOR_0 on `mat.stainless`. The front of the
  header and the sides of the posts behind the fixed glass are light grey paint (`mat.stair-stone`), over each doorway a small green lamp is lit in a dark field (`mat.gate-lamp`), and on the
  glass of each leaf an arrow on a dark plate shows the platform which way it slides. On the header over the doorway is a blank sign, `psd-panel-sign`: one quad of 0.648 x 0.09 m with the
  material (`interior.display`), the `TEXCOORD_0` and the extras `{ display: "destination", aspect: 7.2 }` of the one on the nose of the train; the viewer writes on it. That makes 11 primitives on every level.
  COLOR_0 on `mat.stainless` and `mat.stair-stone` is a tone too: steel as light as in its material burnt out white in the viewer. On `mat.psd-glass` it has an opacity as well: that of the material for the
  frosted stripe, less for the clear glass (`glass_look`), so a viewer that gives the panes one colour of its own takes the stripe away. Proportions by eye from photos on Wikimedia Commons: `File:Jakarta_MRT_Setiabudi_Station_Platform.jpg`,
  `File:Jakarta_MRT_Bendungan_Hilir_Station_Platform.jpg`, `File:KLIA_ERL_Station_PSD_(211128)_01.jpg`, `File:Platform_level_Bang_Phai_Station.jpg` and
  `File:Mockup_of_platform_screen_doors_inside_Metro_Academy_during_Metro_Trains_Open_Day_April_2023,_Kensington.jpg`.
- Scripted props never use Permissive simplification (`config/optimize.yaml` `scriptedPermissiveLods: []`), and
  `make budget` checks their LOD1/LOD2 size too, within `scripted_lod_tolerance_m` (5 mm). What this page says of the escalators
  holds on every LOD; only points of the round bends and ends are left out on LOD1/LOD2 (`tests/scripted.test.ts`).

## Vehicles

`vehicles` is a set: seven vehicles and two riders for the road before the start view, in one file for each level and with one manifest
entry. All are made by `scripts/blender/vehicles.py` from `params/vehicles.yaml`: sizes and wheels with their sources, the lines of the bodies
by eye. The people (`people.py`) are the crowd figures of `raw/props`, bent at their joints and dressed by script. No brand, no badge and no
copy of one maker's model. `tests/vehicles.test.ts` checks what this section says.

- **Nodes.** Under the root `vehicles` one node for each kind: `van`, `hatch`, `suv`, `sedan`, `delivery`, `bus`, `scooter`, and one for each
  rider: `rider-man`, `rider-woman`. Each has one mesh of the same name and one primitive.
- **Frame.** Not the placement convention above: each kind stands on its own origin, on the road under the middle of its length (scooter:
  under the rider), **+x ahead, +y up, +z the right-hand side**. The driver sits on the right, the kerb is on the left (-z). A rider has
  the frame of the scooter: put where the scooter is, it sits on it. Its hands do not follow when the handlebar turns.
- **Levels.** Each level is modelled anew, `make optimize` only packs it: at most 12,000, 2,500 and 399 triangles a kind
  (`config/budget.yaml` `vehicle_triangles`, `vehicle_bytes`), 5,000, 1,000 and 200 a rider (`rider_triangles`). Level 1 has the size of
  level 0 to 2 cm, level 2 to 4 cm. Level 0 is meant for the nearest 25 m, level 1 for up to 60 m, on a phone from the nearest on. Behind the
  glass of both lie lining, dashboard, wheel, seats and a driver, in the bus eleven passengers, on level 1 six of a trunk and a head. Only on
  level 0 are seams, grilles, lamps and handles cut into the body; on levels 1 and 2 most of what is left of them are sheets that lie 1 to 5 cm
  before it. On level 2 a lamp is one area of its finish in the mean colour of the whole lamp, and the text is one dim bar.
- **Attributes**, the same in every file: `POSITION`, `NORMAL` (from the formula of the body, so that the paint mirrors without dents),
  `COLOR_0` (linear) and `_PART`, two unsigned bytes `[part, finish]`. The positions are quantised, all on one grid of half a millimetre
  (`config/optimize.yaml` `sharedGrid`): the node of a kind has a scale and a translation, which a viewer that draws many of them has to apply
  to the points. The optimizer changes the order of the triangles.

| part | what |
|---|---|
| 0 | body |
| 1, 2, 3, 4 | wheel front left, front right, rear left, rear right; scooter: 1 front, 3 rear. On levels 1 and 2 of cars and bus the tread and the back lack what a wheel at rest hides, so there a viewer turns only the faces that look outwards |
| 5 | only on some of a kind: roof lamp of a taxi (`sedan`), box behind the seat (`scooter`), the text KOTA (`bus`) |
| 6 | only on the others: the text BLOK M (`bus`) |
| 7 | what turns with the handlebar of the `scooter`: fork, mudguard, cowl, grips, mirrors |
| 8 | the driver, on levels 0 and 1; a viewer leaves him out where a car stands parked: the seat behind him is whole |

| finish | what | colour in the file |
|---|---|---|
| 0 | matt: rubber, plastic, plates; of a rider the skin, the shoes, the scarf | its own; the plates are blank, and nothing else of part 0 is brighter than 0.55: so a viewer can give them the colour of their kind |
| 1 | paint | white, darker where the shape shuts off the sky; the viewer gives the colour |
| 2 | glass, single faces that look outwards | how clear it is: 1 the cover of a lamp, 0.95 the windscreen and the windows beside the driver, 0.5 those behind, 0.05 to 0.12 the visor of a helmet, 0.01 closed dark glass: every pane of level 2, the band round the windows of the bus and the dark field at its rear, the visor of the scooter |
| 3 | bright metal | its own |
| 4, 5, 6 | headlamp, tail lamp, indicator | white to grey, red, amber |
| 7 | the lit letters of the bus: over the windscreen, on levels 0 and 1 also small in the first window on the left | amber |
| 8 | inside, all that lies behind glass: lining, dashboard, wheel, seats, drivers, passengers | its own, as bright as in soft light without sun; darker only where two things meet |
| 9, 10 | jacket and trousers of a rider | white, darker in the folds and on the seat; the viewer gives the colour |
| 11 | shell of a helmet, smooth like paint | white, a stripe darker; the viewer gives the colour |

| extras | what, in metres of the frame above |
|---|---|
| `size` | length, width with mirrors, height; without the parts 5 and 6. A rider has only this one: the box round him |
| `body` | length, width without mirrors and door handles |
| `wheels` | x, y, z of the centre and the radius of each wheel, in the order of the parts |
| `rim` | where the tyre begins on the outer face, as a share of the wheel's radius; the smaller share where front and rear differ |
| `pipe` | end of the exhaust |
| `steer` | scooter: `at`, a point on the steering axis, and `axis`, its direction |

## Ratangga cars

- **ratangga-middle** (scripted) and **ratangga-head** (composite) share one cross-section and one livery
  (`params/props.yaml` `ratangga`, `scripts/blender/ratangga.py`): 20 m long, 3.0 m wide, 3.7 m high above the
  base y = 0 (rail top), flat sides up to the eave (3.2 m), a flat arch for a roof (crown 3.56 m) with two air conditioners on it, as dark as the roof,
  that reach the 3.7 m, bogies with wheels, boxes and tanks under the floor (0.8 m, node `<car>-skirt`), car floor / door sill at 1.15 m.
  COLOR_0 on `<car>-skirt` gives tyres, wheels, frames, boxes and tanks each a tone of the one dark grey. Along the middle under the floor stands a dark wall, so that nobody sees
  through between the boxes, with pipes along it; at a joint without gangway it ends 0.07 m before the end of the car, because `scripts/compose.ts` fits the nose there.
  The windows are panes 8 mm behind the skin with rubber round them, the panels are divided by 8 mm dark lines, and nothing stands out
  farther than the 3.0 m, because the screen doors are 13 cm away; the doors are separate leaves (below). The side walls are flat, but their
  normals lean a little (`wall_light`), so that they mirror the hall as a wall that bulges. Livery colours are sampled from public Commons photos (unwrapped side of `File:Jakarta_MRT_train.jpg`,
  cab front of `File:Jakarta_MRT_TS11_leaving_Haji_Nawi_Station.jpg`); never from an ad-wrapped side.
- Front +Z = right-hand side in the direction of travel; the head car's cab nose points to +X; gangways at the
  coupled ends (both ends of ratangga-middle, -X of ratangga-head), whose folds fill most of the gap between two cars. One slope of a fold is light and the
  next one dark, and so is the end wall behind them: COLOR_0 on `<car>-gangway`.
- **Signs on the sides.** Over the windows in the middle of each side is a display in a dark frame. Both are one mesh, `<car>-sign`: a blank quad for each side with the
  material, the `TEXCOORD_0` and the extras of the one on the nose (below), upright for one who stands beside the car.
- **The nose** (`scripts/blender/ratangga_nose.py`) is round in plan and in the side view; the driver's panes, the emergency door between them
  and the display over it are set into a black mask, the lamps lie in two housings (white `livery.headlight`, emissive, each in a dark bowl, and red
  `livery.taillight`, not lit in the file: the viewer lights the white or the red ones by the way the train goes), the coupler in a pocket of the apron, an iron that hangs over each rail, and before each
  pane lies a wiper (LOD0 and LOD1). `ratangga-head-nose-display` is the blank field of the display over the door: one quad 3 mm before the glass, material `interior.display`,
  `TEXCOORD_0` 0..1 with (0, 0) at the top left as seen from ahead, extras `{ display: "destination", aspect: 7.2 }`; the viewer writes on it as on the door indicators. Its proportions are the average of several makers' metro cars, by eye, from these photos on
  Wikimedia Commons: `File:Jakarta_MRT_front_of_the_train.jpg`, `File:Ratangga_K_1_18_19.jpg`, `File:Ratangga_K_1_18_61.jpg`, `File:MRTset12.jpg`,
  `File:MRTset6.jpg`, `File:Ratangga_MRT_Jakarta_(1).jpg`; no maker's design is copied and nothing was measured.
- **Levels.** Blender draws all three levels of both cars itself (`scripts/blender/props.py` `OWN_LEVELS`), so `make optimize` takes no
  triangle from them: `<id>.glb`, `<id>.lod1.glb`, `<id>.lod2.glb`. Every level has the same nodes, extras and materials.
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
  saloon) has the door window pane (`livery.glass`), the dark centre seam and stainless elsewhere; there is no stripe on the leaves. Each leaf has one child mesh `<leaf>-panel` with ONE opaque primitive: material
  `livery.door-leaf` (door finish, metallic 1, roughness 0.3) with the door, dark window and rubber colours
  as vertex colours (`COLOR_0`, linear); three.js `GLTFLoader` sets `vertexColors` from it. Draw calls: 16 more
  per car (one per leaf). The leading car's platform side is right or left depending on the travel direction (the
  trailing head car is rotated 180° about Y). The head car's last +X leaf slides 0.26 m past the nose joint
  and stays behind the skin of the nose, 3 to 4 mm at the closest place, on every LOD (`tests/scripted.test.ts` opens it).
- **Interior** (`ratangga.interior`, generic, Ratangga-plausible, no operator marks). Node
  `<car>-interior` (empty, extras `{ "showWhen": "doorsOpen or cameraNear", "hideWhileShown": "<car>-vestibules" }`)
  inside each car body, in the car frame, so it shares the car's transform and geometry clones. Show it while the
  doors are open or the camera is near and hide `<car>-vestibules` meanwhile; hide it otherwise.
  Children: `<car>-interior-saloon` (one mesh, materials `interior.floor`, `interior.lining`, `interior.window`,
  `interior.seat`, `interior.light` (emissive 2.0), `mat.stainless`): floor, side lining 80 mm inside the wall with
  a dark window band and the doorways open (stainless reveals, black rubber on the floor behind the sill), cove and flat ceiling (y 3.45), end walls with a dark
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
  handles, lights, housings, end screens: 60 each); the screens are 8 triangles per side. Totals of the three levels: middle 10,906, 6,482
  and 4,550, head 13,908, 7,874 and 5,126.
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
  cross-section; never per axis) and translated (rear face on the joint face of the body).
  The rear face is the slab of vertices within `joint_slab_ratio` (4%) of the nose length from its rear end.
  The residuals at the joint must stay within `nose_fit_tolerance_m` (50 mm) and the composed length within
  `scale_tolerance` (0.5% of 20 m), else the build fails: width and height of the rear face, crown (step in the roof
  line) and roof (the roof curve: the worst half-width difference of both joint faces at `roof_probe_heights`,
  eave 3.2 m, 3.35 m and 3.5 m). A Tripo3D nose's base-colour
  textures are repainted onto the livery by palette mapping (blue texels to the stripe or navy cab colour, silver
  mid tones rescaled to the body colour, dark glazing, bright lights and other hues such as the red destination
  display untouched).
- `make budget` for the composite: body sub-node exact (±1 mm) at 18.5 x 3.7 x 3.0 m, overall length 20 m ±0.5%,
  height and width ±50 mm, X/Z centre within the same tolerances (the body stays fixed, so a slightly long nose
  shifts the centre), a Tripo3D nose within 20,000 triangles, whole car within 14,000; LOD1/LOD2 the overall rule. The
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
