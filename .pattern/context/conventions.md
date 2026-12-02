# Worldgen Development Conventions

## Code and data conventions

- Keep canonical records as human-readable JSON with stable key ordering.
- Use deterministic identifiers (`stable_id`) and explicit UTC timestamps.
- Preserve provenance fields and evidence links when creating new records.
- Keep derived artifacts rebuildable from canonical files.

## Testing conventions

- Use synthetic fixtures only (`tests/fixtures/`).
- Validate behavior through end-to-end flow tests, not only unit helpers.
- Preserve idempotence and deterministic behavior across reruns.
- Do not weaken existing tests to accommodate new behavior.

## Documentation conventions

- Keep durable architecture decisions in ADRs under `docs/development/`.
- Keep `.pattern/context/*` focused and link to canonical docs instead of duplicating them.
- Keep `.pattern/patterns/*` evidence-backed and repository-specific.
- Keep continuity split between:
  - current snapshot (`.pattern/continuity/CURRENT.md`)
  - chronological milestones (`.pattern/continuity/DEVELOPMENT.md`)

## Agent workflow conventions

- Read router/context/continuity before substantive changes.
- Inspect relevant implementation and tests before editing.
- If a proposed change conflicts with an accepted ADR, surface the conflict explicitly.

## Git delivery conventions

- **Never land substantive work by committing directly to `main`.**
- Always: sync `main` → create a feature branch → implement/verify → push → open a PR to `main`.
- Prefer conventional commit subjects (`feat:`, `fix:`, `docs:`, …) so semantic-release tagging keeps working.
- Keep PRs focused; split unrelated work into separate branches/PRs when practical.
- Only commit on `main` when the human explicitly requests that exception (for example a one-line meta note); default remains branch + PR.

## Pre-push verification (required)

- **Always run local lint and tests before every push.** Prefer `task prepush` (or `task lint` then `task test`).
- After `task setup`, git uses `core.hooksPath=.githooks` so `.githooks/pre-push` blocks pushes when lint or tests fail.
- Cursor agents are also gated by `.cursor/hooks.json` (`beforeShellExecution` on `git push`).
- Do not use `git push --no-verify` for routine work. Emergency-only bypass: `WORLDGEN_SKIP_PRE_PUSH=1 git push`.
