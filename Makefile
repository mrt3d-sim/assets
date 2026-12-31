BLENDER ?= blender
PYTHON ?= python3
DIST ?= dist
WORK ?= work
SHELL_OUT ?= $(WORK)/raw/shell.glb
PLACEHOLDER_DIR ?= $(WORK)/raw/placeholders
SCRIPTED_DIR ?= $(WORK)/raw/scripted
NODE = node

.PHONY: help test typecheck all clean
.DELETE_ON_ERROR:

# Rebuild from committed raw inputs (NFR-21). Scripted props (params/props.yaml) are built by Blender;
# Tripo3D props stay placeholders unless raw/props/*.glb exist.
all: params shell placeholders scripted-props signage splash logo characters optimize manifest budget

clean:
	rm -rf $(WORK) $(DIST)

help:
	@echo "targets: all clean manifest budget check params shell dry-run shell-keep-light placeholders scripted-props signage splash logo optimize characters props props-estimate test test-characters typecheck reproducible help"

typecheck:
	pnpm typecheck

test:
	pnpm test

# The scripts that made oc-01; none of these tests needs his originals. PYTHON needs src/characters/oc-01/requirements.txt.
.PHONY: test-characters
test-characters:
	cd src/characters/oc-01 && PYTHONPATH=. $(PYTHON) -m unittest discover -s tests -t tests

.PHONY: params
params: $(WORK)/shell.params.json $(WORK)/props.params.json $(WORK)/vehicles.params.json

$(WORK)/shell.params.json: params/shell.yaml scripts/lib/sourced.ts
	mkdir -p $(WORK)
	$(NODE) scripts/lib/sourced.ts params/shell.yaml $(WORK)/shell.params.json

# Blender + lightmap embedding write a temp GLB that replaces SHELL_OUT only when both succeed, so a
# failed post-step never leaves an un-lightmapped shell that make treats as up to date.
# The bake takes half an hour or more, so nothing that a test starts may run it (tests/run.ts, node --test).
# After a stop the same command goes on: bake.py keeps every finished zone in zones/ until the shell is there.
.PHONY: shell
shell: $(WORK)/shell.params.json
	@test -z "$$NO_BAKE$$NODE_TEST_CONTEXT" || { echo "make shell: a test must never start a bake" >&2; exit 1; }
	mkdir -p $(dir $(SHELL_OUT))
	rm -f $(SHELL_OUT).tmp.glb
	$(BLENDER) -b --factory-startup --python scripts/blender/shell.py -- $(WORK)/shell.params.json $(SHELL_OUT).tmp.glb
	$(NODE) scripts/lightmap.ts $(SHELL_OUT).tmp.glb $(dir $(SHELL_OUT))
	mv $(SHELL_OUT).tmp.glb $(SHELL_OUT)
	rm -rf $(dir $(SHELL_OUT))zones

# Everything of `make shell` but the light, in about a minute: what moves against $(DIST), and how long the bake would take
# (docs/specification.md "Dry run of the bake"). It writes in a folder of its own, and with NO_BAKE nothing in it can render light.
# Without --python-exit-code Blender ends with 0 after a script that fails at import, and make goes on with the file of an earlier run.
LAST_BAKE ?= $(SHELL_OUT)
.PHONY: dry-run
dry-run: export NO_BAKE = 1
dry-run:
	$(NODE) --test tests/plan.test.ts tests/placements.test.ts tests/params.test.ts tests/signage.test.ts
	mkdir -p $(WORK)/dry
	$(NODE) scripts/lib/sourced.ts params/shell.yaml $(WORK)/dry/shell.params.json
	$(BLENDER) -b --factory-startup --python-exit-code 1 --python scripts/blender/shell.py -- --dry-run $(WORK)/dry/shell.params.json $(WORK)/dry/shell.glb
	$(NODE) scripts/dry-run.ts $(WORK)/dry $(DIST)/shell.glb $(LAST_BAKE)
	SHELL_GLB=$(abspath $(WORK)/dry/shell.glb) $(NODE) --test --test-skip-pattern='committed dist' tests/shell.test.ts

# The shell from the plan with the light of the last bake, for a change of what has no lightmap (glass, rails). It refuses when a lit part or a lamp has changed.
# The parameters come first: a shell older than them would be baked by the next `make optimize`.
.PHONY: shell-keep-light
shell-keep-light: $(WORK)/shell.params.json dry-run
	mkdir -p $(dir $(SHELL_OUT))
	$(NODE) scripts/lightmap.ts $(WORK)/dry/shell.glb $(dir $(SHELL_OUT)) $(LAST_BAKE)
	mv $(WORK)/dry/shell.glb $(SHELL_OUT)

$(WORK)/budget.json: config/budget.yaml scripts/lib/sourced.ts
	mkdir -p $(WORK)
	$(NODE) scripts/lib/sourced.ts config/budget.yaml $(WORK)/budget.json

# Validates params/props.yaml (provenance + geometry against config/budget.yaml) and writes plain JSON.
$(WORK)/props.params.json: params/props.yaml params/shell.yaml config/budget.yaml scripts/lib/scripted.ts scripts/lib/sourced.ts
	mkdir -p $(WORK)
	$(NODE) scripts/lib/scripted.ts $(WORK)/props.params.json

$(WORK)/vehicles.params.json: params/vehicles.yaml scripts/lib/sourced.ts
	mkdir -p $(WORK)
	$(NODE) scripts/lib/sourced.ts params/vehicles.yaml $(WORK)/vehicles.params.json

.PHONY: placeholders
placeholders: $(WORK)/budget.json
	mkdir -p $(PLACEHOLDER_DIR)
	$(BLENDER) -b --factory-startup --python scripts/blender/placeholders.py -- $(WORK)/budget.json $(PLACEHOLDER_DIR)

.PHONY: signage
signage:
	$(NODE) scripts/signage/build.ts params/signage.yaml $(WORK)/raw/signage.glb $(WORK)/raw/signage

.PHONY: splash
splash:
	mkdir -p $(DIST)
	$(NODE) scripts/splash/build.ts $(DIST)

# Project mark for the apps' headers: logo-light (light grounds) and logo-dark (dark grounds), DESIGN Identity; avatar-500 for the GitHub organisation.
.PHONY: logo
logo:
	$(NODE) scripts/splash/brand.ts $(DIST)/brand

# The character one can walk as comes finished (raw/characters/): his originals are the owner's and stay out of the repository.
.PHONY: characters
characters:
	mkdir -p $(DIST)/characters
	cp raw/characters/LICENSE raw/characters/*.glb $(DIST)/characters/

# Blender builds the scripted props and the parts of composite props (parts/); scripts/compose.ts joins
# ratangga-head = body + nose (Tripo3D raw/props/ratangga-head-nose.glb when present, else the scripted nose).
.PHONY: scripted-props
scripted-props: $(WORK)/budget.json $(WORK)/props.params.json $(SCRIPTED_DIR)/vehicles.lod2.glb
	mkdir -p $(SCRIPTED_DIR)
	$(BLENDER) -b --factory-startup --python scripts/blender/props.py -- $(WORK)/budget.json $(WORK)/props.params.json $(SCRIPTED_DIR)
	$(NODE) scripts/compose.ts $(SCRIPTED_DIR)

# The vehicles take three minutes, so they have a rule of their own. The last of the three files stands in for the set.
$(SCRIPTED_DIR)/vehicles.lod2.glb: $(WORK)/vehicles.params.json $(addprefix scripts/blender/,vehicles.py people.py forms.py common.py) $(wildcard raw/props/crowd-*.glb)
	mkdir -p $(SCRIPTED_DIR)
	$(BLENDER) -b --factory-startup --python scripts/blender/vehicles.py -- $(WORK)/vehicles.params.json $(SCRIPTED_DIR)

RAW_INPUTS = $(WORK)/raw/shell.glb $(WORK)/raw/signage.glb $(PLACEHOLDER_DIR)/bench.glb $(SCRIPTED_DIR)/sign-frame.glb $(SCRIPTED_DIR)/vehicles.lod2.glb

$(WORK)/raw/shell.glb: $(WORK)/shell.params.json scripts/blender/shell.py scripts/blender/bake.py scripts/blender/compat.py scripts/blender/common.py scripts/lightmap.ts
	$(MAKE) shell SHELL_OUT=$@

$(WORK)/raw/signage.glb: params/signage.yaml scripts/signage/build.ts scripts/signage/render.ts
	$(MAKE) signage

# placeholders.py writes every placeholder in one run; bench.glb stands in for the set.
$(PLACEHOLDER_DIR)/bench.glb: $(WORK)/budget.json scripts/blender/placeholders.py scripts/blender/compat.py scripts/blender/common.py
	$(MAKE) placeholders

# props.py + compose.ts write every other scripted prop in one run; sign-frame.glb stands in for them.
$(SCRIPTED_DIR)/sign-frame.glb: $(WORK)/budget.json $(WORK)/props.params.json scripts/blender/props.py scripts/blender/detail.py scripts/blender/fittings.py scripts/blender/ratangga.py scripts/blender/ratangga_nose.py scripts/blender/compat.py scripts/blender/common.py scripts/compose.ts props/ratangga-head-nose.yaml $(wildcard raw/props/ratangga-head-nose.glb)
	$(MAKE) scripted-props

.PHONY: optimize
optimize: $(RAW_INPUTS) config/optimize.yaml config/budget.yaml params/props.yaml scripts/optimize.ts
	mkdir -p $(DIST)
	DIST=$(DIST) WORK=$(WORK) $(NODE) scripts/optimize.ts

.PHONY: manifest budget check
manifest:
	$(NODE) scripts/manifest.ts write $(DIST)

budget:
	$(NODE) scripts/budget.ts $(DIST)

# Two clean builds must give the same manifest (NFR-21). Bakes twice: about two hours, by hand only.
.PHONY: reproducible
reproducible:
	rm -rf $(WORK)/reproducible
	for n in a b; do $(MAKE) all DIST=$(WORK)/reproducible/$$n/dist WORK=$(WORK)/reproducible/$$n || exit 1; done
	$(NODE) scripts/compare-manifest.ts $(WORK)/reproducible/a/dist/manifest.json $(WORK)/reproducible/b/dist/manifest.json

# No Blender: validates the existing manifest (schema, paths, bytes) and the budget.
check:
	$(NODE) scripts/manifest.ts validate $(DIST)
	$(NODE) scripts/budget.ts $(DIST)

# ASSET-03 Tripo3D runner. Never part of `all`: generation is not deterministic and spends credits.
# One prop per call; dry run unless LIVE=1. The key is loaded from .env by node --env-file only for this target.
.PHONY: props props-estimate
props:
	@test -n "$(PROP)" || { echo "usage: make props PROP=<id> [LIVE=1 [REGENERATE=1]]"; exit 2; }
	node --env-file-if-exists=.env scripts/tripo/runner.ts --prop $(PROP) $(if $(LIVE),--live,) $(if $(REGENERATE),--regenerate,)

props-estimate:
	node scripts/tripo/runner.ts --estimate
