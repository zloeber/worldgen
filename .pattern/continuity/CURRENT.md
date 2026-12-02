# Worldgen Current Development Snapshot

## Current milestone and objective

Milestone 1 implementation baseline is active. Current objective is to evolve implementation safely while preserving local-first determinism, provenance boundaries, and recipe/contract integrity.

## Current implementation state

- World package initialization, source ingestion, validation, indexing, and proposal generation are implemented.
- Recipe system is implemented for catalog/contract/composition. Implemented recipes: `seed-foundation`, `ingest-source`, `discover-domains`, `characterize-world`, `apply-template`, `discover-constructs`, `compile-context`. The rest (for example `reconcile-claims`, `identify-gaps`) are planned placeholders.
- World characterization (`world.json` `definition`), bundled/local templates (`home-infrastructure`), semantic construct discovery, typed `review accept|reject`, and deterministic Context compilation (`contexts/<id>.json` + `.md`) are implemented and covered by an offline home-infrastructure end-to-end test. See `docs/characterization-and-context.md`.
- Click CLI supports world operations, recipe lifecycle commands, and `explore-ui` (local World Explorer; optional `explorer` extra).
- The project builds and installs with uv (`uv sync`, `uv build`) using hatchling. The package version comes from git tags through hatch-vcs.
- GitHub Actions runs unit tests, ruff, pip-audit, bandit, and `uv build`. Pushes to `main` cut a semver tag from commit-subject prefixes.
- SecretZero skills are installed under `.agents/skills` and `.cursor/skills`. `Secretfile.yml` declares `pat_token` for the `zloeber/worldgen` Actions secret `PAT_TOKEN`. That secret is seeded with a fine-grained PAT owned by `zloeber`.
- ChatGPT ingestion accepts a directory, conversation JSON, split conversation files, or a zip export and validates afterwards.
- Optional LiteLLM interpretation can target an Ollama server. It is off unless a model is configured.

## Recently completed work

- Added light/dark mode to the World Explorer: OS preference by default, header toggle persisted in `localStorage`, palettes as CSS variables, content-hashed asset URLs. See `docs/world-explorer.md`.
- Added a checked-in, deterministic demo World at `examples/demo-world/` built from the home-lab fixture by `scripts/build_demo_world.py`. `task demo:rebuild` regenerates it and `task demo:check` (also in `task prepush`) fails on drift. `WORLDGEN_FIXED_TIME` pins `utc_now()` for reproducible builds.
- Enforced local lint + tests before every push via `.githooks/pre-push`, `task prepush`, `task setup` (`core.hooksPath`), and Cursor `.cursor/hooks.json` push gate.
- Added repository-native development scaffold: root `AGENTS.md`, `.pattern` router/context/patterns/continuity, and `worldgen-development` skill.
- Added ADR 0002 documenting development-context governance and recipe-system boundary decision.
- Delivered World Explorer MVP on `feat/world-explorer-ui`: `worldgen explore-ui`, read-only query facade, bounded graph, constructs/sources, proposal accept/reject, Context compile, and read-only recipes page. See `docs/world-explorer.md`.
- Delivered characterization, templates, constructs, review accept/reject, and context compilation (Phases 1-3 of `docs/superpowers/specs/2026-11-29-world-characterization-context-design.md`), with docs, fixture, and ADR 0005.
- Added `kubernetes_cluster`, `ansible_facts`, and `argocd_applications` ingestion adapters with layered Ansible fixture coverage and idempotent ingest tests.

## Active architectural decisions

- ADR 0001: Milestone 1 foundation decisions (canonical format, idempotent ingest, derived index, proposal boundaries).
- ADR 0002: Lightweight development memory scaffold; no Patternmaker runtime dependency; development bootstrap remains a skill/workflow concern.
- ADR 0003: Click CLI, uv packaging, real ChatGPT export layouts, and optional LiteLLM interpretation. Default ingest stays deterministic.
- ADR 0004: CI checks and git-tag semantic versions driven by commit-subject prefixes.
- ADR 0005: Additive contracts for `world_characterization`, `template_application`, and `semantic_construct` proposals, the `definition` block, and Context fields. `contract_version` stays `1.0.0`.

## Known limitations

- Multi-file recipe mutations are not yet transactional.
- Identity resolution remains heuristic and conservative.
- Planned model-assisted recipes other than optional ingest interpretation, characterization wording, and construct discovery are not implemented. Context compilation is deterministic only.
- Conflicting assertions are surfaced in Contexts but not resolved (`reconcile-claims` is planned).
- Task matching is lexical plus graph proximity; there is no semantic search.
- Explorer is local-only with no authentication; it defaults to `127.0.0.1`. Binding a public interface exposes accept/reject and compile actions.
- The Explorer has no recipe-run UI and no whole-World graph by design.

## Open questions

- How to stage/commit multi-file recipe writes safely while staying filesystem-native?
- Which reconciliation recipe (`reconcile-claims` vs. identity improvements) should be prioritized next?

## Immediate next steps

1. Merge World Explorer PR (`feat/world-explorer-ui`); consider Explorer follow-ups only if needed.
2. Implement `reconcile-claims` recipe with explicit conflict/supersession proposal outputs.
3. Add staged-write strategy for recipe mutation safety.
4. Expand decision/pattern coverage only as new implementation evidence appears.

Development delivery convention: substantive work always goes through a feature branch + PR to `main` (`AGENTS.md`, `.pattern/context/conventions.md`).

## Reference links

- Source: `src/worldgen/`
- Tests: `tests/`
- ADRs: `docs/development/`
- Recipes: `docs/world-development-recipes.md`
- Characterization, constructs, context: `docs/characterization-and-context.md`
- Explorer UI: `docs/world-explorer.md`
- Fixture: `tests/home_infra.py`, `tests/fixtures/home_infra_world/`
- Charter: `docs/charter.md`
