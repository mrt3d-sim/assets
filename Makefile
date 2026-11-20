BLENDER ?= blender
DIST ?= dist
SHELL_OUT ?= work/raw/shell.glb
PLACEHOLDER_DIR ?= work/raw/placeholders
NODE = node --env-file-if-exists=.env

.PHONY: help test typecheck all clean

# Rebuild from committed raw inputs (NFR-21); props stay placeholders unless raw/props/*.glb exist.
all: params shell placeholders signage splash optimize manifest budget

clean:
	rm -rf work dist

help:
	@echo "targets: all clean manifest budget check params shell placeholders signage splash logo optimize test typecheck help"

typecheck:
	pnpm typecheck

test:
	pnpm test

.PHONY: params
params: work/shell.params.json

work/shell.params.json: params/shell.yaml scripts/lib/sourced.ts
	mkdir -p work
	$(NODE) scripts/lib/sourced.ts params/shell.yaml work/shell.params.json

.PHONY: shell
shell: work/shell.params.json
	mkdir -p $(dir $(SHELL_OUT))
	$(BLENDER) -b --factory-startup --python scripts/blender/shell.py -- work/shell.params.json $(SHELL_OUT)

work/budget.json: config/budget.yaml scripts/lib/sourced.ts
	mkdir -p work
	$(NODE) scripts/lib/sourced.ts config/budget.yaml work/budget.json

.PHONY: placeholders
placeholders: work/budget.json
	mkdir -p $(PLACEHOLDER_DIR)
	$(BLENDER) -b --factory-startup --python scripts/blender/placeholders.py -- work/budget.json $(PLACEHOLDER_DIR)

.PHONY: signage
signage:
	$(NODE) scripts/signage/build.ts params/signage.yaml work/raw/signage.glb work/raw/signage

.PHONY: splash
splash:
	mkdir -p $(DIST)
	$(NODE) scripts/splash/build.ts $(DIST)/splash.lottie

.PHONY: logo
logo:
	bash scripts/splash/fetch-logo.sh

RAW_INPUTS = work/raw/shell.glb work/raw/signage.glb $(PLACEHOLDER_DIR)/sign-frame.glb

work/raw/shell.glb: work/shell.params.json scripts/blender/shell.py scripts/blender/compat.py scripts/blender/common.py
	$(MAKE) shell SHELL_OUT=$@

work/raw/signage.glb: params/signage.yaml scripts/signage/build.ts scripts/signage/render.ts
	$(MAKE) signage

# placeholders.py writes every prop in one run; sign-frame.glb stands in for the set.
$(PLACEHOLDER_DIR)/sign-frame.glb: work/budget.json scripts/blender/placeholders.py scripts/blender/compat.py scripts/blender/common.py
	$(MAKE) placeholders

.PHONY: optimize
optimize: $(RAW_INPUTS) config/optimize.yaml config/budget.yaml scripts/optimize.ts
	mkdir -p $(DIST)
	DIST=$(DIST) $(NODE) scripts/optimize.ts

.PHONY: manifest budget check
manifest:
	$(NODE) scripts/manifest.ts write $(DIST)

budget:
	$(NODE) scripts/budget.ts $(DIST)

# No Blender: validates the existing manifest (schema, paths, bytes) and the budget.
check:
	$(NODE) scripts/manifest.ts validate $(DIST)
	$(NODE) scripts/budget.ts $(DIST)
