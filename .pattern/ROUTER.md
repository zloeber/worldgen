# Worldgen Router

Worldgen is a local-first runtime for building and maintaining a portable World Package from source material while preserving provenance and uncertainty boundaries.

## Start here

1. `AGENTS.md` (pick `worldgen-development` vs `worldgen-operate`)
2. `.pattern/continuity/CURRENT.md`
3. Relevant context files in `.pattern/context/`
4. Relevant implementation and tests in `src/worldgen/` and `tests/`
5. For agent handoffs / Context usage: `docs/examples/agent-prompts.md`

## Where things live

- **Accepted architecture and implementation context:** `.pattern/context/architecture.md`, `.pattern/context/implementation.md`
- **Conventions:** `.pattern/context/conventions.md`
- **Decisions and ADR index:** `.pattern/context/decisions.md`, `docs/development/`
- **Evidence-backed development patterns:** `.pattern/patterns/INDEX.md`
- **Current state and historical continuity:** `.pattern/continuity/CURRENT.md`, `.pattern/continuity/DEVELOPMENT.md`

## Delivery

Substantive changes ship as a **feature branch + pull request to `main`** (see `AGENTS.md` and `.pattern/context/conventions.md`). Do not commit implementation work directly on `main`.

## End-of-session maintenance

After substantial work:
- Update `.pattern/continuity/CURRENT.md` with current milestone state, open questions, and next steps.
- Append a concise entry to `.pattern/continuity/DEVELOPMENT.md` for durable milestones/decisions.
- Update affected context/pattern files only when repository evidence changed.
- Open or update the PR to `main` rather than merging locally unless the human asks otherwise.
