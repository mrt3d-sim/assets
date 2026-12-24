# Commits

- Conventional Commits: `feat(scope):`, `fix(scope):`, `chore:`, `docs:`, `refactor(scope):`. Subject under 72 chars.
- One logical change per commit. No `Co-Authored-By`.
- Before every commit run `bash ../platform/scripts/check-secrets.sh .` (must exit 0). Changes reach `main` by a pull request (`CLAUDE.md`).
