---
name: worldgen-development
description: >-
  Orient on Worldgen repository development and decisions, then execute changes
  with evidence-backed continuity updates. Use for implementing or changing
  Worldgen itself (src/, tests/, recipes, CLI, Explorer, contracts, docs under
  .pattern/), not for operating a World Package as an end user.
---

# worldgen-development

Use this workflow to perform substantial Worldgen repository work without drifting from implemented behavior or accepted decisions.

## Scope

- Repository development workflow for `worldgen` itself.
- Not a World Package recipe and not day-to-day operation of a World (see `worldgen-operate`).

## Implemented capabilities (ground truth)

Treat `src/worldgen/` + `tests/` as authoritative. Currently implemented:

| Area | Modules / entrypoints |
| --- | --- |
| World init, ingest, validate, index | `world.py`, `ingest.py`, `adapters.py`, `contracts.py`, `indexer.py` |
| Domain proposals | `proposals.py`, `worldgen propose` / recipe `discover-domains` |
| Characterization | `characterize.py`, recipe `characterize-world`, `worldgen characterize` |
| Templates | `templates.py`, `bundled_templates/`, recipe `apply-template` |
| Constructs | `constructs.py`, recipe `discover-constructs` |
| Context compilation | `context.py`, recipe `compile-context` |
| Context Registry | `context_registry.py`, `kv_cache.py`, `worldgen registry` (not a canonical Context; metadata-only KV backend; read-only inspect/restore; version snapshots) |
| Navigation | `navigation/`, `worldgen navigate` (WAS/1 addresses, locate/traverse/expand/focus/compare/simulate/reflect, append-only sessions; not a second graph) |
| Typed review | `review.py`, `worldgen review accept\|reject` |
| Recipes | `recipes.py`, `worldgen recipe …` |
| Optional models | `models.py` (LiteLLM / Ollama); off unless configured |
| Explorer UI | `explorer_query.py`, `explorer_app.py`, templates/static, `worldgen explore-ui` (`worldgen[explorer]` extra) |

**Deferred / planned:** `reconcile-claims`, transactional multi-file recipe writes, model-assisted context refinement, recipe execution from Explorer, a Context Registry recipe, and a live KV backend beyond metadata-only.

Key docs: `docs/characterization-and-context.md`, `docs/world-development-recipes.md`, `docs/examples/agent-prompts.md`, ADRs in `docs/development/`, specs/plans in `docs/superpowers/`.

## Workflow

1. **Orient**
   - Read `AGENTS.md` then `.pattern/ROUTER.md`.
   - Read `.pattern/continuity/CURRENT.md`.
   - Load only relevant files from `.pattern/context/`, `.pattern/patterns/`, `src/worldgen/`, `tests/`, and ADRs.

2. **Branch for delivery (required)**
   - Sync `main`, then create a focused feature branch before substantive edits.
   - Do **not** commit implementation work directly on `main`.
   - End state for a completed slice: **push branch + open PR targeting `main`** (unless the human explicitly asks otherwise).

3. **Ground in implementation**
   - Inspect actual source and tests before editing.
   - Treat implemented behavior and tests as authoritative over proposals and older docs.

4. **Check decisions and conventions**
   - Confirm alignment with `.pattern/context/conventions.md` and `.pattern/context/decisions.md`.
   - If the change conflicts with an accepted ADR, explicitly surface and document the conflict.

5. **Apply and verify**
   - Implement focused changes.
   - Run full test suite (`uv run pytest` or `.venv/bin/python -m pytest`) unless the work is docs-only.
   - Before every push: run `task prepush` (lint + tests). Git `.githooks/pre-push` and Cursor push gates enforce this after `task setup`.
   - Avoid silent behavior shifts; update tests when behavior intentionally changes.
   - Preserve: local-first filesystem truth, proposal-before-accept, no silent promotion of inference, additive contracts where possible.

6. **Maintain development knowledge**
   - Update `.pattern/continuity/CURRENT.md` after substantial work.
   - Append durable milestones/decisions to `.pattern/continuity/DEVELOPMENT.md`.
   - Update context/pattern files only when supported by current repository evidence.

7. **Ship via PR**
   - Ensure `task prepush` passes, then push the branch and create a pull request to `main`.
   - Summarize implemented changes, decisions made, unresolved questions, and follow-up work in the PR body / session report.

## Guardrails

- Do not auto-rewrite durable architectural decisions.
- Do not create broad generic patterns without repository evidence.
- Keep guidance concise; link to source-of-truth documents rather than duplicating them.
- Do not build a second persistence model for UI or agents; reuse services.

## Attribution

This workflow adapts ideas from `zloeber/patternmaker` (MIT License) for Worldgen’s local-first architecture and recipe boundaries, without introducing any Patternmaker runtime dependency.
