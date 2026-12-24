# Worldgen Development History

## 2026-11-01 — Milestone 1 baseline established

- Implemented local-first world package initialization and canonical record scaffold.
- Implemented source ingestion pipeline with deterministic IDs, content-hash idempotence, and provenance-linked observations/evidence/assertions.
- Implemented contract/schema validation, referential-integrity checks, and derived SQLite indexing.
- Implemented first organizational proposal generation methods and corresponding CLI surfaces.

Primary references:
- `src/worldgen/world.py`
- `src/worldgen/ingest.py`
- `src/worldgen/contracts.py`
- `src/worldgen/indexer.py`
- `src/worldgen/proposals.py`

## 2026-11-01 — World development recipes became first-class

- Added filesystem-native recipe definition and execution record model.
- Added recipe composition, run, and history surfaces.
- Implemented `seed-foundation`, `ingest-source`, and `discover-domains`.
- Kept planned recipes explicitly marked as planned rather than implied implemented.

Primary references:
- `src/worldgen/recipes.py`
- `src/worldgen/cli.py`
- `tests/test_recipes.py`
- `docs/world-development-recipes.md`

## 2026-11-01 — Development context bootstrap added

- Added root `AGENTS.md` and `.pattern/ROUTER.md` to standardize session orientation.
- Added focused context, continuity, and pattern documents grounded in current implementation.
- Added `worldgen-development` reusable skill for orientation, evidence-backed updates, and continuity maintenance.
- Accepted ADR 0002: use skill/workflow for repository maintenance, not a world recipe.

Primary references:
- `AGENTS.md`
- `.pattern/`
- `.agents/skills/worldgen-development/SKILL.md`
- `docs/development/adr-0002-development-context-scaffold.md`

## 2026-11-23 — Click CLI, uv packaging, and ChatGPT export processing

- Replaced the argparse CLI with Click while keeping the existing command surface.
- Added a hatchling build backend so `uv sync` and `uv build` install and package the app.
- Extended ChatGPT ingestion to directories, JSON files, split conversation files, and zip exports, including non-text parts and unix timestamps.
- Added optional LiteLLM interpretation for a configured model, including a network Ollama server. Deterministic ingest remains the default.
- Stopped writing null `valid_until` so ingested assertions satisfy the contract.

Primary references:
- `src/worldgen/cli.py`
- `src/worldgen/adapters.py`
- `src/worldgen/models.py`
- `src/worldgen/ingest.py`
- `docs/development/adr-0003-click-uv-and-optional-litellm.md`

## 2026-11-28 — CI pipeline and tag-based semantic versions

- Added GitHub Actions for unit tests, ruff, pip-audit, bandit, and `uv build`.
- Switched packaging to hatch-vcs so the wheel version follows git tags, with a `0.1.0` fallback.
- Added a semantic-release workflow. `feat`, `fix`, `refactor`, `perf`, and breaking prefixes choose the next tag. Other subjects do not release.
- Tag pushes build with uv, publish to TestPyPI and PyPI, and attach the distributions to the GitHub release.

Primary references:
- `.github/workflows/test.yaml`
- `.github/workflows/semantic-release.yaml`
- `.github/workflows/release.yaml`
- `.github/scripts/next-version.sh`
- `docs/development/adr-0004-ci-and-semantic-release.md`

## 2026-11-28 — SecretZero skills and PAT seed manifest

- Installed the bundled SecretZero skills into `.agents/skills` and `.cursor/skills`.
- Added `Secretfile.yml` so `pat_token` is stored as the `zloeber/worldgen` Actions secret `PAT_TOKEN`.
- Left generation manual. No GitHub App credentials are configured, and the GitHub account for this repo is `zloeber`.
- Seeded `PAT_TOKEN` from a fine-grained PAT for `zloeber/worldgen`. The token value is not in the repository.
- Pointed the test workflow uv cache at the runner temp directory. A literal `~/.cache/uv` was created inside the checkout and broke `uv build`.

Primary references:
- `Secretfile.yml`
- `.agents/skills/secretzero-author/SKILL.md`
- `.agents/skills/secretzero-agent/SKILL.md`
- `.github/workflows/semantic-release.yaml`

## 2026-11-29 — Characterization, templates, constructs, and context compilation

- Added `characterize-world`, `apply-template`, `discover-constructs`, and `compile-context` as implemented recipes with service modules and CLI (`characterize`, `definition show`, `template`, `constructs`, `context`, `review accept|reject`).
- Characterization and template applications write a `world.json` `definition` only after human acceptance. Constructs stay proposals; accepting one creates no entities or assertions.
- Contexts compile deterministically from the filesystem, preserve status, interpretation level, validity, evidence, and conflicts, include agent constraints, and drop `reconcile-claims` as a dependency.
- Contracts extended additively (new proposal types, `definition`, Context fields); `contract_version` stays `1.0.0` (ADR 0005).
- Added an offline home-infrastructure fixture builder and an end-to-end CLI test with model calls blocked. Updated README and recipe docs and added `docs/characterization-and-context.md`.
- Deferred: World Explorer UI, model-assisted context refinement, `reconcile-claims`, transactional recipe writes.

Primary references:
- `src/worldgen/characterize.py`, `templates.py`, `constructs.py`, `context.py`, `review.py`
- `tests/test_home_infra_e2e.py`, `tests/home_infra.py`
- `docs/characterization-and-context.md`
- `docs/development/adr-0005-characterization-constructs-and-context-contracts.md`

## 2026-11-30 — Branch + PR delivery convention

- Documented that substantive Worldgen development always uses a feature branch and a pull request targeting `main` (not direct commits on `main`).
- Updated `AGENTS.md`, `.pattern/ROUTER.md`, `.pattern/context/conventions.md`, and `worldgen-development` skill.

## 2026-11-29 — Explorer design + operate skill + agent prompt examples

- Accepted World Explorer UI design/plan under `docs/superpowers/`; started `explorer_query` facade and `worldgen[explorer]` optional deps on `feat/world-explorer-ui`.
- Split agent skills: `worldgen-development` (repo) vs `worldgen-operate` (World Package / Context handoff).
- Added `docs/examples/agent-prompts.md` with copy-paste prompts for bootstrap, ingest, constructs, Context compile, and Context consumption without a Worldgen runtime.
- Updated `AGENTS.md`, README, characterization guide, and `.pattern` router/continuity pointers.

Primary references:
- `docs/superpowers/specs/2026-11-29-world-explorer-design.md`
- `docs/examples/agent-prompts.md`
- `.agents/skills/worldgen-operate/SKILL.md`
- `.agents/skills/worldgen-development/SKILL.md`

## 2026-11-30 — World Explorer MVP shipped (`worldgen explore-ui`)

- Added `worldgen explore-ui PATH [--host 127.0.0.1] [--port 8765] [--open/--no-open]` (separate from the index-query `explore` command). It imports uvicorn and the app lazily and fails with an install hint when the `explorer` extra is missing.
- Added read-only `/recipes` page (catalog + execution history newest first). Introduced `explorer_query.list_recipe_catalog` because `recipes.recipe_catalog_by_id` seeds definition files on disk, which a GET must not do.
- Documented the Explorer in `docs/world-explorer.md`; updated README, characterization guide, `worldgen-operate` skill, and `.pattern/context/implementation.md`.
- Decision recorded: Explorer is localhost-only by default with no auth; writes limited to proposal accept/reject and Context compile via existing services; no recipe runs or whole-World graph from the UI.

Primary references:
- `src/worldgen/explorer_app.py`, `explorer_query.py`, `cli.py`
- `tests/test_explore_ui_cli.py`, `tests/test_explorer_app.py`, `tests/test_explorer_query.py`
- `docs/world-explorer.md`

## 2026-12-01 — Infrastructure ingestion adapters (Kubernetes, Ansible, ArgoCD)

- Added new source adapters for `kubernetes_cluster`, `ansible_facts`, and `argocd_applications`.
- Added layered Ansible fact-tree parsing for setup baseline and optional `k8s`, `nfs`, and `argocd` enrichment directories.
- Registered the new source types in ingestion and CLI source type choices.
- Added fixtures and focused tests validating extraction, assertions/source references, and idempotent re-ingest behavior.

Primary references:
- `src/worldgen/adapters.py`
- `src/worldgen/ingest.py`
- `src/worldgen/cli.py`
- `tests/test_infra_adapters.py`
- `tests/fixtures/ansible_facts/`

## 2026-12-01 — Pre-push lint and test gate

- Fixed ruff format drift in adapters and infra adapter tests.
- Added `task prepush` (lint + tests) and wired `task setup` to set `core.hooksPath=.githooks`.
- Added `.githooks/pre-push` and Cursor `.cursor/hooks.json` so pushes always require local lint + tests.
- Documented the requirement in `.pattern/context/conventions.md` and `worldgen-development`.

Primary references:
- `Taskfile.yml`
- `.githooks/pre-push`
- `.cursor/hooks.json`
- `.pattern/context/conventions.md`

## 2026-12-02 — Checked-in demo World

- Designed and planned a checked-in World Package at `examples/demo-world/`, built from `tests/home_infra.py` through the same CLI flow as the home-infra e2e test.
- Added `scripts/build_demo_world.py` (`--dest`, `--check`), `task demo:rebuild`, `task demo:check`, and added `demo:check` to `task prepush`.
- Pinned `utc_now()` with `WORLDGEN_FIXED_TIME`. Two independent builds were byte-identical.
- Builder writes `.gitkeep` into empty directories and re-includes `sources/raw/.gitkeep`, because git drops empty directories and `validate_world` requires them.

Primary references:
- `docs/superpowers/specs/2026-12-02-demo-world-design.md`
- `docs/superpowers/plans/2026-12-02-demo-world.md`
- `scripts/build_demo_world.py`
- `tests/test_demo_world.py`, `tests/test_utils_clock.py`
- `examples/demo-world/`

## 2026-12-02 — Explorer dark mode

- Moved every hard-coded Explorer color into CSS variables and added a dark palette; the graph SVG is styled by the same variables.
- Added `explorer_static/theme.js` (OS preference by default, header toggle, `localStorage` persistence, follows OS changes until the user chooses).
- Versioned `app.css` and `theme.js` URLs with a content hash. Found while verifying in a browser: a cached old stylesheet plus the new script produced a dark-state page with light styling.
- Tests assert the palette is complete, no hard-coded colors remain outside the palettes, and asset versions are consistent.

Primary references:
- `src/worldgen/explorer_static/app.css`, `theme.js`
- `src/worldgen/explorer_templates/base.html`, `explorer_app.py` (`_asset_version`)
- `tests/test_explorer_theme.py`
- `docs/world-explorer.md`

## 2026-12-02 — Context Registry slice (metadata, not a KV store)

- Added non-canonical prepared-context manifests under `context_registry/`, separate from compiled `contexts/`. `contract_version` stays `1.0.0`. Manifests are excluded from validation, the SQLite index, JSON-LD, and Explorer record scans.
- Fingerprints split semantic identity, rendered prompt identity, and cache-compatibility identity. Cache status is written only from a backend report. The shipped backend is metadata-only and cannot report a hit.
- `worldgen registry` lists, shows, creates, prepares, inspects, restores, branches, invalidates, retires, and reports cache status. Hypothetical branches do not modify canonical World files or the parent manifest.
- Surveyed vLLM, SGLang, LMCache, Ollama, and provider prompt caches in `CAPABILITY_MATRIX` without implementing them. Chronos is not imported; `plan_temporal_actions` maps event names to registry actions.
- Deferred: a registry recipe, Explorer UI, agent ACLs beyond the World directory, and any live inference backend.

Primary references:
- `src/worldgen/context_registry.py`, `kv_cache.py`, `cli.py`
- `tests/test_context_registry.py`
- `docs/context-registry.md`
- `docs/development/adr-0006-context-registry.md`

## 2026-12-03 — Context Registry resume

- `restore` returns the rendered prompt and its fingerprint when inputs still load, and `rendered: null` when they do not. `registry render` prints that prompt as text and fails if an input is missing.
- `inspect`, `restore`, and `cache-status` no longer write. `refresh` persists preparation and cache fields and leaves fingerprints unchanged.
- Semantic `prepare` changes and `extend` copy the previous head to `context_registry/versions/<id>/<version>.json` before replacing it. Model-only prepare updates the head in place. An unchanged prepare does not write. `schema_version` stays `1.0.0`.

Primary references:
- `docs/superpowers/specs/2026-12-03-context-registry-resume-design.md`
- `src/worldgen/context_registry.py`, `cli.py`
- `tests/test_context_registry.py`
- `docs/context-registry.md`

## 2026-12-04 — ChatGPT code block extraction in ingestion

- Added `_extract_code_blocks()` to `src/worldgen/adapters.py` using a fenced code block regex pattern.
- `ExtractedObservation` dataclass extended with `code_blocks: list[dict[str, str]]` field.
- `_observations_from_conversation()` now calls `_extract_code_blocks()` on each message's content before entity extraction.
- Code blocks stored with `language`, `code`, `char_start`, `char_end`; original content replaced with `[code block: <lang>]` placeholder.
- Entity extraction no longer sees syntax tokens (`def`, `class`, `import`, `return`, `if`, `for`, `while`, braces, brackets) as candidate entities.
- Preserves code blocks for future AST/tree-sitter based symbol extraction (planned).
- All 346 tests pass; ruff and mypy clean.

Primary references:
- `src/worldgen/adapters.py`
- `tests/test_chatgpt_export.py`, `tests/test_infra_adapters.py`

## 2026-12-04 — World navigation and addressing

- Added WAS/1 addresses that resolve to existing record ids. Perspective (`via`, `focus`) is not identity. Ambiguous matches are not auto-selected. Relative addresses stay inside the opened World.
- Added locate, traverse, expand, focus, compare, simulate, and reflect. Results cite paths, exclusions, and uncertainty. Deterministic ranking does not use embeddings. An optional model completer cannot introduce unknown ids.
- Sessions under `navigation/` are append-only and store references plus digests. Resume replays events and reports whether a registered Context is fingerprint-stale or merely missing new records.
- Expand and focus compile a new Context when applied. Simulate and extend use the Context Registry. Navigation files are excluded from validation, the SQLite index, JSON-LD, and Explorer scans.
- `worldgen navigate` and a read-only Explorer `/navigate` page expose the operations. `scripts/demo_navigation.py` runs the backup-investigation story on the home-infrastructure fixture.
- Accepted ADR 0007.

Primary references:
- `docs/development/adr-0007-world-navigation.md`
- `docs/navigation.md`
- `src/worldgen/navigation/`
- `tests/test_navigation.py`


## 2026-12-21 — World rebuild convention scaffold

- `init_world` now scaffolds the "track what is not idempotently regenerable" contract: a convention `.gitignore` that keeps `sources/raw/` tracked while ignoring the regenerable corpus (entities, observations, assertions, evidence, relationships, indexes, contexts, proposals), plus an executable `rebuild.sh`.
- `rebuild.sh` snapshots source manifests, wipes the corpus + manifests + ingest log (ingest is idempotent by content hash, so manifests must go for re-ingest to happen), re-ingests every raw source under `sources/raw/<source_id>/` deterministically using the manifest's recorded source_type/display_name/origin, rebuilds the index, and validates. Worlds with live exports fill in the `--refresh` hook.
- Implementation: `src/worldgen/scaffold.py`; tests: `tests/test_scaffold.py` (includes an end-to-end run of the generated script). The committed demo World gained `examples/demo-world/rebuild.sh` via `task demo:rebuild`.

## 2026-12-22 — G3 context-package mode

- `navigate traverse --format package` emits a `context_package` document: `anchor`, `world_slice` (entity/relationship/assertion/evidence records), `budget_used`, `exclusions`/`dropped`, and `state_fingerprint` (catalog digest, for staleness detection). It generalizes `materialize_context` to arbitrary addresses.
- Budgets: `--max-entities` / `--max-assertions` trim ranked paths (seeds always kept; every drop accounted for in `dropped` and `excluded`). `--participant` restricts the walk to a participant's known subgraph; unknown edges are exclusions, not leaks.
- Implementation: `src/worldgen/navigation/engine.py` (`traverse` params, `_fit_traverse_budget`, `_context_package`, `_budget_used`), CLI options in `navigation/cli.py`, docs in `docs/navigation.md`, tests in `tests/test_context_package.py` (8 tests). 397 tests pass.
- Roadmap: G1 (graph seam) and G2 (participant epistemics) merged via PR #44; G3 is this slice. Next: G4 (MCP exposure of navigate).

## 2026-12-23 — G4 MCP exposure of navigate

- `worldgen mcp PATH` serves navigate operations as MCP tools (stdio default; sse/streamable-http available). Tools: `locate`, `traverse` (incl. `format="package"`, `participant`, budgets, backend), `focus`, `compare`, `reflect`, `simulate`. Read-only tools annotated `readOnlyHint`; `focus --apply`/`simulate` annotated as writers. One World per server; catalog rebuilt per call.
- Built on mcp SDK 2.x (`MCPServer`, formerly FastMCP); optional extra `mcp = ["mcp>=1.0"]` in pyproject. CLI command `worldgen mcp` in `src/worldgen/cli.py`; server in `src/worldgen/mcp_server.py`; tests in `tests/test_mcp_server.py` (10 tests). 407 tests pass.
- Roadmap: G1–G4 done. Next: G5 (The Last Observatory PoC, spans worldgen/storygen/zachs-assistant) or G6 (LadybugDB backend, only when in-process limits are felt).

## 2026-12-23 — G5 The Last Observatory PoC

- Second world, first with participant epistemics exercised end-to-end. `scripts/build_observatory_world.py` builds a 15-entity world (5 locations, 4 characters, the flood event, 5 secret-bearing artifacts) with 3 participants holding divergent knowledge overlays: human player (public graph + Halloran), goal-oriented agent (public graph, no Halloran/core island), self-directed agent (Halloran only).
- Secret gating is overlay reachability, not graph structure: the data-core island (core + cache + Halloran) and foundation island (Voss + plaque) are disconnected from the public graph; the signal island attaches to the public mast but stays overlay-gated for the free agent. Secrets are `accepted` assertions with `interpretation_level: inference` — canonical records that surface only for participants whose overlay reaches their subject.
- Belief mechanics: `believes` edges with `contradicted_by` pointing at the opposing account's assertion (Ward's desync story vs Petrova's re-aim account). Disagreement is recorded, never resolved; world truth changes only through human review of a Proposal.
- `scripts/run_observatory_agents.py`: two agent runs through the navigate engine (locate, traverse with participant overlay + package format, reflect, compare). Discovery grows the participant overlay via new Knowledge records. Behavioral indicators in event logs: hypotheses, revisals, contributions, revisits, secrets found. Goal-oriented run finds 4/5 secrets (misses the buried keeper); self-directed finds 5/5 — divergence proven.
- Engine fix: `traverse --format package --participant <unknown-anchor>` now emits a `context_package` document on the unknown-seed early return instead of dropping it.
- Tests: `tests/test_observatory.py` (9 tests). 416 total pass. Downstream consumer: storygen `build_observatory_story.py` (26-passage branching story, SugarCube 2 HTML, both endings reachable).
- Path portability: no hardcoded machine paths; worldgen resolves `src/` repo-relative or via `WORLDGEN_SRC`, storygen resolves the sibling checkout or `WORLDGEN_REPO`/`WORLDGEN_SRC` env.

## 2026-12-23 — G6 LadybugDB graph backend

- Third `GraphBackend` implementation: `LadybugGraph` (`src/worldgen/graph.py`) materializes a World into an embedded LadybugDB property graph at `indexes/ladybug/world.lbug` (Entity node table + `relates` relationship table with full edge payload). Optional extra `worldgen[graph]` (PyPI `ladybug>=0.24`, community fork of archived Kuzu); also in the dev group for CI.
- Identical-edge-set contract vs `FilesystemGraph`/`SqliteGraph` enforced by tests; verified on the home-infra fixture and the real home-network world (20 nodes / 26 edges, exact match; identical `traverse` path/visited/excluded).
- Idempotent rebuild: the database directory is wiped and re-materialized on every instantiation — derived projection, filesystem stays canonical (ADR 0008 decision 1). Re-instantiation on an existing DB previously collided on primary keys; fixed by wipe-on-init.
- Ladybug openCypher parser constraint discovered: only single-pattern `MATCH` accepts `$params` (multi-pattern `MATCH (a), (b) WHERE ...` and dual prop-map `MATCH (a {id:$x}), (b {id:$y})` both fail to parse). Edge loading chains `MATCH (a:Entity {id: $start}) WITH a MATCH (b:Entity) WHERE b.id = '<literal>' CREATE (a)-[:relates {...}]->(b)`; worldgen record ids are hex-suffixed and quote-free so literal interpolation is safe, edge properties stay parameters.
- CLI: `navigate traverse --backend ladybug` (Choice extended). `open_graph(world, catalog, backend="ladybug")`. Docs: `docs/navigation.md` "Graph backends" section; ADR 0008 updated with G6 addendum.
- Tests: `tests/test_graph.py` +6 Ladybug tests (edge-set equality, DB file materialization, deterministic rebuild, inactive/self-loop/dangling edge skipping, open_graph dispatch, traverse equality). 422 total pass.

## 2026-12-23 — G7 Engagement indicators + self-directed goals

- **Goal record kind** (`goals/<id>.json`, schema + contracts + KIND_FOLDERS + scaffold WORLD_DIRS): participant-owned objectives with rationale, mirroring the Playthrough per-choice rationale pattern. Append-only revision: `revise_goal` marks the original `revised` and writes a successor linked by `revised_from` with `revision_count`; the original is never rewritten except status/updated_at. Status lifecycle: active → revised → (active|abandoned|completed) → archived. Referential integrity: participant_id, target_ids, evidence_ids, revised_from.
- **`src/worldgen/engagement.py`**: deterministic behavioral indicators derived from records on disk — `session_indicators` (event log: revisits, discoveries, questions), `playthrough_indicators` (passage revisits, choices with rationale), `goal_indicators` (lifecycle counts, revisions), `hypothesis_indicators` (Proposal records with agent_hypothesis approach or body.participant; body.revised), `overlay_indicators` (knowledge records per participant, known-entity fraction), `engagement_report` (all of the above + sessions + playthroughs). No scores, no ranking — observable metrics only, per the mission's anti-victory framing.
- **CLI**: `worldgen navigate engage PATH [--participant ID]`; `worldgen navigate goal {create,list,revise,status}`.
- **Observatory harness (G5)** upgraded: both runs now write canonical navigation sessions (`start_session`/`remember`/`complete_session`), Goal records (create + revise as exploration proceeds), and persist revised hypothesis Proposals to disk. `agent-runs.json` gains an `engagement` section. Verified: goal-oriented 19 steps/4 secrets, self-directed 27 steps/5 secrets (divergence preserved), engagement report: 2 sessions, 4 goals (2 revisions), 33 knowledge records, 93% entities known.
- Tests: `tests/test_engagement.py` (11 tests: goal CRUD + append-only revision + referential integrity, hypothesis/overlay/session/playthrough indicators, report determinism). 433 total pass. Demo world regenerated (goals/ dir in WORLD_DIRS).
- Docs: `docs/navigation.md` "Engagement indicators (G7)" section; `docs/data-contract-v1.md` Goal kind + goals/section.

## 2026-12-24 — Next steps 4-9: recipes, reconciliation, staged writes, real KV backends, bootstrap

- **`prepare-context` recipe** (`src/worldgen/recipes.py`): wraps the Context Registry services — `create_context` + `prepare_context` with a configurable KV backend (`kv_backend` input; metadata-only default). Writes a normal recipe execution record; registry path, preparation status, cache status, and backend capabilities in outputs. Free-text `task` values are routed to the composition `note` because registry scope fields are token-like.
- **`reconcile-claims` recipe** (`src/worldgen/reconcile.py`): groups assertions by (subject, predicate); emits `evidence_review` proposals for (a) exact-object conflicts — every object claim listed with its conflicting assertion ids and evidence — and (b) temporal supersessions — an expired `valid_until` against a newer valid assertion. Accepting a supersession proposal through the typed review handler marks the older assertion `superseded` (`superseded_by`, `superseded_by_proposal`, reciprocal `supersedes`); conflict proposals carry no canonical side effect on acceptance. Idempotent by content hash. `WORLDGEN_FIXED_TIME` honored for reproducible builds.
- **`navigate-context` recipe**: locate + bounded traverse (`--format package`) for a query; emits the context package, traversal accounting, and a tokenizer-grounded `token_estimate`. Unresolved addresses surface as uncertainty with an empty walk instead of failing.
- **Staged-write strategy** (`src/worldgen/staging.py`, wired into `run_recipe`): every recipe run snapshots all `*.json` files (`snapshot_world`); mutations go through a `StagedWrite` overlay; the overlay is validated against the World contract before commit; any failure (mutation exception or validation errors) restores the snapshot (`restore_snapshot`). Failed recipes leave canonical files byte-identical; the execution record is the only durable trace.
- **Real KV cache backends** (`src/worldgen/kv_backends.py`): `OpenAIPrefixBackend` (liveness via `GET /v1/models` from `WORLDGEN_KV_BASE_URL`; residency only through an explicit `cache_probe_path` hook — without it `cached=False`, `compatible=None`: a live server is not a cache hit) and `LmcacheBackend` (probes `WORLDGEN_LMCACHE_URL`/`LMCACHE_URL`, stores the block reference LMCache returns, reports `cached=True` only on live confirmation). Probe-only; worldgen never stores KV bytes. `get_backend` accepts duck-typed instances; `register_backend` adds named instances (test doubles). metadata-only stays the default (ADR 0006 preserved).
- **Chronos-driven revalidation**: `revalidate_world` (`src/worldgen/context_registry.py`) probes every registered manifest read-only, persists changed live fields (preparation status, cache fields, verification timestamp) via `refresh_context`, never touches fingerprints/composition/scope/lineage. CLI `worldgen registry revalidate`. `plan_temporal_actions` maps a `revalidate` event to `inspect`+`refresh`; `session_changes` folds registry staleness and expiry (new `_expiring_registry_ids`) into the change report.
- **Tokenizer-grounded token estimates** (`src/worldgen/tokens.py`): resolution order explicit tokenizer → `tiktoken` (when installed) → calibrated whitespace/punctuation fallback; every estimate labeled `method`/`estimated`. Used by the navigation engine's `_fit_budget` (replacing the `len(json)//4` heuristic), `context_package.token_estimate`, and the `navigate-context` recipe.
- **Session bootstrap consumption wiring**: `bootstrap()` (`src/worldgen/navigation/session.py`), `worldgen navigate bootstrap PATH --task|--session`, and the MCP `bootstrap` tool. The document carries session position, the located/resumed anchor, a bounded context package with token estimate, outstanding questions, discoveries, registry revalidation results, and planned temporal actions. This is the surface session bootstrap/recall integrations should call (closes the in-repo half of si-009; Hermes-profile adoption remains external).
- Demo world regenerated (new recipe definitions). Tests: `tests/test_reconcile.py` (8), `tests/test_recipes_next_steps.py` (9), `tests/test_staging.py` (6), `tests/test_kv_backends.py` (9), `tests/test_bootstrap.py` (6), `tests/test_context_registry.py` +2. 473 total pass.
- Docs: `docs/world-development-recipes.md` (catalog + milestone changes + resolved atomicity conflict), `docs/navigation.md` (Session bootstrap section, bootstrap rows, MCP tool list), `docs/context-registry.md` (Backends rewrite, Revalidation section, temporal events). ADR 0009 records the staged-write + probe-only-cache decisions.
