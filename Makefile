BLENDER ?= blender
SHELL_OUT ?= work/raw/shell.glb
PLACEHOLDER_DIR ?= work/raw/placeholders
NODE = node --env-file-if-exists=.env

.PHONY: help test typecheck

help:
	@echo "targets: params shell placeholders signage splash logo test typecheck help"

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
	$(NODE) scripts/splash/build.ts dist/splash.lottie

.PHONY: logo
logo:
	bash scripts/splash/fetch-logo.sh
