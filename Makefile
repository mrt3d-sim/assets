BLENDER ?= blender
NODE = node --env-file-if-exists=.env

.PHONY: help test typecheck

help:
	@echo "targets: test typecheck help"

typecheck:
	pnpm typecheck

test:
	pnpm test
