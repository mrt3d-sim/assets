# Public cleanup (assets) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline, per
> `../platform/prompts/03-public-cleanup.md`). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Remove the real MRT Jakarta logo and its download script from `assets`, replace it with an
original "MRT3D Sim" project mark built in code, rebuild `dist/splash.lottie` from it with the same
markers contract, and clear the public-release scan in this repo.

**Architecture:** One geometry module builds the mark (simplified train-front icon + "MRT3D Sim"
wordmark from vendored Barlow SemiBold glyph outlines via opentype.js). The splash builder animates
those shapes in the existing timeline (no PNG tracing any more); a small brand builder renders the
reversed mark to `dist/brand/logo-white.png` (resvg, existing toolchain) plus a provenance JSON that
web, dashboard and viewer copy in their own sessions.

**Tech Stack:** Node 26 TS (strip-types), opentype.js 2.0.0, @resvg/resvg-js 2.6.2,
@dotlottie/dotlottie-js, fflate, node:test.

**Spec:** `../platform/prompts/03-public-cleanup.md` (owner decisions 2026-11-23, F5, F6);
`../platform/docs/DESIGN.md` "Splash" and "Color tokens".

## Global Constraints

- No breaking changes: same file names and paths (`dist/splash.lottie`, `dist/manifest.json`),
  same manifest top-level and splash keys, same markers `intro 0–72`, `loop 72–120`, `outro 120–135`,
  `reducedMotionFrame 72`, `w/h 480`, `fr 30`, `op 135`, same `make` targets.
- Colours from DESIGN tokens only: `--color-brand-blue #24478C`, `--color-brand-green #4AAB48`,
  `--color-queue-line #F5C662`; reversed mark adds `--color-on-sign #FFFFFF`.
- Splash: ≤ 300,000 bytes, target ≤ 60 KB, vector only, no text layer, no disclaimer text, byte-identical rebuilds.
- Mark: "MRT3D Sim" wordmark + simple train icon; no MRT Jakarta logo shapes, no traced raster.
- Do not rewrite git history. `.claude/` is owner-edited: F6 goes out as a patch file.
- Scan must return nothing in this repo:
  `git grep -n -I -i -E "beweb|10\.1\.[0-9]|pentest|backend host|dev server|Tenaga|permanent staff|Department Head|Division Head|Team Lead|gapeka|operator reference|mrt-jakarta-logo|fetch-logo"`

## Review Focus

- Glyph outlines with counters ("R", "D", "3" curves): holes must stay holes in the Lottie fill →
  test that "R" and "D" shapes carry a hole path.
- Quadratic TrueType segments must become cubic Lottie tangents exactly (Q→C conversion) → test a
  single Q segment against hand-computed cubic tangents.
- Rebuild in another timezone / second run must be byte-identical (splash and PNG) → determinism tests.
- `make check` / manifest validation must still pass with the new provenance → manifest test on schema.
- Reversed PNG must be legible at 20 px height on `#111721` → aspect ratio ≥ 3 and ≤ 5, white pixels present.

---

### Task 1: Mark geometry (wordmark + icon)

**Files:**
- Create: `scripts/splash/shapes.ts` (types `Vec`, `Bezier`, `Shape`; `groupSubpaths`, `bboxOf` moved from `trace.ts`)
- Create: `scripts/splash/mark.ts`
- Modify: `scripts/splash/logo.ts` (import types from `shapes.ts`)
- Test: `tests/mark.test.ts`

**Interfaces:**
- Produces: `wordmark(text: string, placement: { left: number; baseline: number; size: number }): Shape[]`
  (glyph shapes sorted by x, holes grouped); `MARK_TEXT = "MRT3D Sim"`;
  `quadToCubic(p0: Vec, q: Vec, p1: Vec): { c1: Vec; c2: Vec }`;
  `FONT_URL` (pinned google/fonts Barlow-SemiBold URL from `scripts/fetch-font.sh`).

- [ ] Step 1: Tests — `quadToCubic([0,0],[3,3],[6,0])` → `c1 [2,2]`, `c2 [4,2]`; `wordmark(MARK_TEXT, …)`
  returns 9 shapes (M, R, T, 3, D, S, i stem, i dot, m) all closed, R and D have ≥ 2
  paths; two calls deep-equal.
- [ ] Step 2: Run `node --test tests/mark.test.ts` → FAIL (module missing).
- [ ] Step 3: Implement with opentype.js `parse(readFileSync(vendor font))`, `font.getPath(text, x, y, size).commands`, Q→C, `groupSubpaths`.
- [ ] Step 4: Run → PASS.

### Task 2: Splash from the mark, remove logo tracing

**Files:**
- Modify: `scripts/splash/build.ts`, `tests/splash.test.ts`, `Makefile`, `package.json` (drop `potrace`), `pnpm-lock.yaml`
- Delete: `scripts/splash/trace.ts`, `scripts/splash/fetch-logo.sh`, `scripts/types/potrace.d.ts`, `raw/brand/mrt-jakarta-logo.{png,json}`
- Modify: `schema/manifest.schema.json`, `scripts/manifest.ts` (splash `provenance.logo` sub-shape), `dist/splash.lottie`, `dist/manifest.json`

**Interfaces:**
- Consumes: Task 1 `wordmark`, `MARK_TEXT`, `FONT_URL`.
- Produces: `buildSplash(): Lottie` (no argument); `splashProvenance()` →
  `{ generator: "splash-script", references: [FONT_URL], logo: { mark: "original project mark", script: "scripts/splash/mark.ts", sha256 } }`
  where `sha256` hashes `JSON.stringify` of the wordmark shapes + train front (geometry fingerprint).
- Layers keep the timeline: `mark-mrt3d` ("MRT3D", blue, mask reveal 0–24), `mark-accent`
  (green bar under the wordmark, reveal 24–36), `mark-sim` ("Sim", blue, fade 60–72), track, train, dot unchanged.

- [ ] Step 1: Update tests: drop logo PNG/trace tests; add "splash shapes come from the project mark
  (layers mark-mrt3d, mark-accent, mark-sim present; no layer named logo-*)", provenance test with new shape,
  keep markers/colours/size/determinism/seamless/dist-match tests.
- [ ] Step 2: Run `node --test tests/splash.test.ts` → FAIL.
- [ ] Step 3: Implement; delete tracing files and potrace; Makefile `logo` builds the mark (Task 3) instead of downloading.
- [ ] Step 4: `make splash && node scripts/manifest.ts write dist` (manifest splash section only changes; diff checked), `pnpm test`, `pnpm typecheck`, `make check` → PASS.
- [ ] Step 5: Render frames 0/36/72/130 with `tools/preview/splash.html` via Playwright MCP; look.
- [ ] Step 6: Commit `feat(assets): rebuild splash from original project mark`.

### Task 3: Reversed mark PNG for the sign bands

**Files:**
- Create: `scripts/splash/brand.ts`, `tests/brand.test.ts`, `dist/brand/logo-white.png` (LFS), `dist/brand/logo-white.svg`, `dist/brand/logo-white.provenance.json`
- Modify: `Makefile` (`logo` target; `all` includes `logo`), `README.md` (splash/brand section)

**Interfaces:**
- Produces: `markSvg(variant: "white"): string`, `renderMarkPng(svg: string, heightPx: number): Buffer`;
  CLI `node scripts/splash/brand.ts dist/brand` writes the three files. Provenance JSON:
  `{ "name": "MRT3D Sim project mark", "note": "original project mark", "generator": "scripts/splash/brand.ts", "font": FONT_URL, "sha256": <png sha256> }`.
  Height 144 px (≥ 7× the 20 px display height).

- [ ] Step 1: Tests: SVG has no `<text>` and no `<image>`; colours ⊂ {#FFFFFF, #4AAB48}; PNG aspect 3–5,
  height 144; two renders byte-identical; committed dist files match a fresh build; provenance sha256 matches PNG.
- [ ] Step 2: FAIL → Step 3: implement → Step 4: PASS; full gate.
- [ ] Step 5: Commit `feat(assets): add original reversed project mark for sign bands`.

### Task 4: Text cleanup and F6 patch

**Files:**
- Modify: `CLAUDE.md` (rule line: "No internal systems or databases; reference data only from public sources…"; splash/brand commands),
  `docs/superpowers/plans/2026-11-20-phase1-01d-assets.md` (header line "Edited 2026-12-03 for public release; decisions unchanged." + neutral Task 6 lines)
- Create (scratchpad, not committed): `data-safety.patch` for `.claude/rules/data-safety.md`

- [ ] Step 1: Re-run scan → only `.claude/rules/data-safety.md` remains (owner patch).
- [ ] Step 2: check-secrets, commit `docs(assets): neutral wording for public release`, push.
- [ ] Step 3: Print handoff block for `platform` PROGRESS and the sibling sessions (logo-white copy path, provenance JSON, manifest provenance sub-shape change).
