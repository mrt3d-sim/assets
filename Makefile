BLENDER ?= blender
NODE = node --env-file-if-exists=.env

.PHONY: help test typecheck

help:
	@echo "targets: params test typecheck help"

typecheck:
	pnpm typecheck

test:
	pnpm test

.PHONY: params
params: work/shell.params.json

work/shell.params.json: params/shell.yaml scripts/lib/sourced.ts
	mkdir -p work
	$(NODE) scripts/lib/sourced.ts params/shell.yaml work/shell.params.json
