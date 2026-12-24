# Worldgen Current Development Snapshot

## Current milestone and objective

Milestone 1 implementation baseline is active. Registered contexts can be rendered, resumed, and versioned, and a World can be addressed and walked without a second knowledge graph. See `docs/navigation.md` and `docs/superpowers/specs/2026-12-03-context-registry-resume-design.md`. Graph-aware world engine milestones G1 (graph abstraction seam, PR #44), G2 (participant epistemics, PR #44), G3 (context-package mode, PR #46), G4 (MCP exposure of navigate, PR #47), G5 (The Last Observatory PoC, PR #49), and G6 (LadybugDB graph backend, PR #50) are all merged on `main`. G7 (engagement indicators + self-directed Goal records) is implemented on branch `feat/g7-engagement-indicators`: `worldgen navigate engage` derives deterministic behavioral indicators from sessions/playthroughs/goals/hypotheses/overlays; Goal records are participant-owned append-only objectives with rationale. The si-009 consumption loop is closed externally: the Hermes zachs-assistant profile runs `worldgen mcp` against the home-network world as a stdio MCP server, and the in-repo `bootstrap` surface (`worldgen navigate bootstrap`, MCP `bootstrap` tool) is the wake-up document for session bootstrap and recall. Current objective is to evolve implementation safely while preserving local-first determinism, provenance boundaries, and recipe/contract integrity; next roadmap items are the remaining next-steps below.

## Current implementation state

- World package initialization, source ingestion, validation, indexing, and proposal generation are implemented.
- Recipe system is implemented for catalog/contract/composition. Implemented recipes: `seed-foundation`, `ingest-source`, `discover-domains`, `characterize-world`, `apply-template`, `discover-constructs`, `compile-context`, `reconcile-claims`, `prepare-context`, `navigate-context`. The rest (for example `identify-gaps`, `resolve-identities`, `discover-relationships`) are planned placeholders.
- Recipe mutations are staged: `src/worldgen/staging.py` buffers writes in an overlay, validates against the World contract, then commits; failures roll back to a byte snapshot (`staged_operation`, `StagedWrite`, `snapshot_world`, `restore_snapshot`).
- `reconcile-claims` (`src/worldgen/reconcile.py`) groups assertions by (subject, predicate) and emits `evidence_review` proposals for exact-object conflicts and temporal supersessions (expired `valid_until` with a newer valid assertion). Accepting a supersession proposal is the human-governed step that marks the older assertion `superseded` with lineage; conflict proposals carry no canonical side effect.
- Real KV cache backends (`src/worldgen/kv_backends.py`): `openai-prefix` (liveness via `GET /v1/models`; residency only via an explicit probe hook, otherwise `cached=False`) and `lmcache` (stores and probes the LMCache block reference). Probe-only; metadata-only remains the default. `register_backend` accepts named instances. Chronos-driven revalidation: `revalidate_world` + `worldgen registry revalidate` probe every manifest read-only and persist changed live fields.
- Token estimates are grounded in a resolved tokenizer (`src/worldgen/tokens.py`: explicit → tiktoken → calibrated fallback, labeled with method/estimated). Used by `navigate-context`, the navigation engine's budget fitting, and `context_package.token_estimate`.
- Session bootstrap: `bootstrap()` / `worldgen navigate bootstrap` / MCP `bootstrap` tool produce the wake-up document — session position, bounded context package (with token estimate), outstanding questions, discoveries, registry revalidation signals, and planned temporal actions. `session_changes` folds registry staleness and expiry into the change report.
- World characterization (`world.json` `definition`), bundled/local templates (`home-infrastructure`), semantic construct discovery, typed `review accept|reject`, and deterministic Context compilation (`contexts/<id>.json` + `.md`) are implemented and covered by an offline home-infrastructure end-to-end test. See `docs/characterization-and-context.md`.
- Click CLI supports world operations, recipe lifecycle commands, and `explore-ui` (local World Explorer; optional `explorer` extra).
- World scaffolding convention: `init_world` writes a convention `.gitignore` (tracks `sources/raw/`, ignores the regenerable corpus) and an executable `rebuild.sh` that wipes corpus + manifests + ingest log, re-ingests every recorded raw source deterministically, rebuilds the index, and validates. See `src/worldgen/scaffold.py`.
- The project builds and installs with uv (`uv sync`, `uv build`) using hatchling. The package version comes from git tags through hatch-vcs.
- GitHub Actions runs unit tests, ruff, pip-audit, bandit, and `uv build`. Pushes to `main` cut a semver tag from commit-subject prefixes.
- SecretZero skills are installed under `.agents/skills` and `.cursor/skills`. `Secretfile.yml` declares `pat_token` for the `zloeber/worldgen` Actions secret `PAT_TOKEN`. That secret is seeded with a fine-grained PAT owned by `zloeber`.
- ChatGPT ingestion accepts a directory, conversation JSON, split conversation files, or a zip export and validates afterwards.
- Optional LiteLLM interpretation can target an Ollama server. It is off unless a model is configured.
- Context Registry manifests live in `context_registry/` and are not canonical records. `worldgen registry` prepares, renders, inspects, restores, refreshes, extends, versions, branches, invalidates, and retires them. Previous heads are copied to `context_registry/versions/` when the semantic fingerprint changes or the composition is extended. Inspect, restore, and cache-status are read-only; refresh persists cache fields. The shipped KV backend is metadata-only, so a prepared context is never reported as cached. See `docs/context-registry.md` and ADR 0006.
- World navigation addresses existing records (`was/1`) and walks them with locate, traverse, expand, focus, compare, simulate, and reflect. Sessions under `navigation/` are append-only operational history, excluded from validation, the index, and JSON-LD. `worldgen navigate` is the CLI. The Explorer page `/navigate` is read-only. See `docs/navigation.md` and ADR 0007.
- Narrative records are first-class World kinds: `Story`, `Passage`, and `Playthrough` (branch `feat/story-records`). Stories nest under `stories/` (optional directory, scaffolded by `init_world`). Referential integrity enforced for `world_entity_ids`, `story_id`, `world_refs` (record + per-choice), and `evidence_ids`. Playthroughs record append-only event logs with per-choice rationale. Indexed automatically by the generic `rglob` indexer. Navigation-addressable: `story/`, `passage/`, `playthrough/` address types in `ADDRESS_TYPES`/`KIND_TYPE`/`TYPE_KIND`, catalog `KIND_FOLDERS`, and locate ranking pools. Consumer: [storygen](https://github.com/zloeber/storygen). See `docs/data-contract-v1.md` and `tests/test_story_records.py`.
- Graph abstraction seam (ADR 0008): `worldgen.graph` exposes a `GraphBackend` protocol. `FilesystemGraph` (default) builds adjacency in memory from the catalog; `SqliteGraph` reads the `edges` table materialized by `rebuild_index`. Both produce identical edge sets (tested). `navigate traverse --backend {filesystem,sqlite}` selects the backend; sqlite falls back to filesystem when the index is absent. Filesystem stays canonical; the graph is a derived projection. See `docs/development/adr-0008-graph-abstraction-seam.md`.
- Context-package mode (G3): `traverse --format package` returns a `context_package` document (`anchor`, `world_slice`, `budget_used`, `exclusions`/`dropped`, `state_fingerprint`) — the generalized, address-anchored form of compiled Contexts. `--max-entities`/`--max-assertions` budget the walk with explicit drop accounting; seeds are always kept. `state_fingerprint` is the catalog digest for staleness detection. See `docs/navigation.md` and `tests/test_context_package.py`.
- MCP exposure (G4): `worldgen mcp PATH` serves navigate operations as MCP tools (`locate`, `traverse` incl. package mode/participant/budgets, `focus`, `compare`, `reflect`, `simulate`) over stdio or HTTP via the `mcp` optional extra (SDK 2.x `MCPServer`). Read-only tools are annotated; `focus --apply`/`simulate` are the only writers. See `docs/navigation.md` and `src/worldgen/mcp_server.py`.

## Recently completed work

- G4 MCP exposure of navigate (PR #47, merged): `worldgen mcp PATH` serves locate/traverse (incl. package mode, participant filter, budgets, backend)/focus/compare/reflect/simulate as MCP tools over stdio or HTTP. `src/worldgen/mcp_server.py` (WorldSession, build_server on mcp SDK 2.x MCPServer), `worldgen mcp` CLI command, `mcp` optional extra (also in dev group for CI), `docs/navigation.md` MCP section, `tests/test_mcp_server.py` (10 tests). 407 tests pass.
- G3 context-package mode (PR #46, merged): `traverse --format package` emits a bounded `context_package` document (`anchor`, `world_slice`, `budget_used`, `exclusions`/`dropped`, `state_fingerprint`); `--max-entities`/`--max-assertions` budgets with explicit drop accounting (seeds always kept); `state_fingerprint` from catalog digests for staleness. `src/worldgen/navigation/engine.py` (`_fit_traverse_budget`, `_context_package`, `_budget_used`), CLI flags, `docs/navigation.md`, `tests/test_context_package.py` (8 tests). 397 tests pass.
- G1 graph abstraction seam (branch `feat/graph-backend`, PR #44): `src/worldgen/graph.py` (GraphBackend protocol, FilesystemGraph, SqliteGraph, open_graph), `edges` table in the SQLite index, `traverse(graph=...)` injection, `navigate traverse --backend`, `tests/test_graph.py` (8 tests incl. cross-backend edge-set and traverse equality), ADR 0008. Demo world index regenerated.
- G2 participant epistemics (branch `feat/participant-epistemics`): `Participant` and `Knowledge` record kinds (`participants/`, `knowledge/`), referential integrity for `participant_id`/`target_id`/`via_evidence_ids`/`contradicted_by`, `src/worldgen/epistemics.py` (`known_subgraph`, `knowledge_for`), `traverse --participant` restricting to the known subgraph with `not known to participant` exclusions, `participant`/`knowledge` address types, `tests/test_epistemics.py` (8 tests). Contract doc updated. 389 tests pass.

- Exploration report `docs/development/exploration-graph-aware-world-engine.md` (branch `docs/graph-aware-world-engine`, PR #43): graph-aware world engine direction per the 2026-12-22 Zach+Forge mission brief. Proposes a `GraphBackend` seam (filesystem+SQLite default, LadybugDB optional — Kuzu excluded as archived), participant epistemics (`knows`/`believes` overlay separating world truth from character knowledge), `traverse --participant` + context-package mode for bounded agent context, and The Last Observatory PoC. Builds on the shipped story records (PR #42) and downstream storygen (Salt Marsh).

- Registered contexts can be resumed and versioned: `restore` and `render` return the prompt, semantic changes and `extend` snapshot the previous head, and inspect/restore/cache-status do not write. `refresh` persists cache fields. See `docs/context-registry.md`.
- Added light/dark mode to the World Explorer: OS preference by default, header toggle persisted in `localStorage`, palettes as CSS variables, content-hashed asset URLs. See `docs/world-explorer.md`.
- Added a checked-in, deterministic demo World at `examples/demo-world/` built from the home-lab fixture by `scripts/build_demo_world.py`. `task demo:rebuild` regenerates it and `task demo:check` (also in `task prepush`) fails on drift. `WORLDGEN_FIXED_TIME` pins `utc_now()` for reproducible builds.
- Enforced local lint + tests before every push via `.githooks/pre-push`, `task prepush`, `task setup` (`core.hooksPath`), and Cursor `.cursor/hooks.json` push gate.
- Added repository-native development scaffold: root `AGENTS.md`, `.pattern` router/context/patterns/continuity, and `worldgen-development` skill.
- Added ADR 0002 documenting development-context governance and recipe-system boundary decision.
- Delivered World Explorer MVP on `feat/world-explorer-ui`: `worldgen explore-ui`, read-only query facade, bounded graph, constructs/sources, proposal accept/reject, Context compile, and read-only recipes page. See `docs/world-explorer.md`.
- Delivered characterization, templates, constructs, review accept/reject, and context compilation (Phases 1-3 of `docs/superpowers/specs/2026-11-29-world-characterization-context-design.md`), with docs, fixture, and ADR 0005.
- Added `kubernetes_cluster`, `ansible_facts`, and `argocd_applications` ingestion adapters with layered Ansible fixture coverage and idempotent ingest tests.
- **ChatGPT ingestion now extracts fenced code blocks** (`src/worldgen/adapters.py`): `_extract_code_blocks()` strips ```language\ncode\n``` blocks from observation content before entity extraction, stores them in `ExtractedObservation.code_blocks` (language, code, positions), and replaces with `[code block: <lang>]` placeholder. Reduces false entities from syntax (`def`, `class`, `import`, etc.) while preserving code for future AST-based extraction.

## Active architectural decisions

- ADR 0001: Milestone 1 foundation decisions (canonical format, idempotent ingest, derived index, proposal boundaries).
- ADR 0002: Lightweight development memory scaffold; no Patternmaker runtime dependency; development bootstrap remains a skill/workflow concern.
- ADR 0003: Click CLI, uv packaging, real ChatGPT export layouts, and optional LiteLLM interpretation. Default ingest stays deterministic.
- ADR 0004: CI checks and git-tag semantic versions driven by commit-subject prefixes.
- ADR 0005: Additive contracts for `world_characterization`, `template_application`, and `semantic_construct` proposals, the `definition` block, and Context fields. `contract_version` stays `1.0.0`.
- ADR 0006: Context Registry metadata is separate from compiled Contexts. Cache status comes only from a backend. No Chronos dependency and no live inference-engine client in the first slice.
- ADR 0007: Navigation is a projection over canonical records and registry manifests. Addresses do not become identities. Sessions store references and decisions under `navigation/`. No model is required.
- ADR 0008 (Graph abstraction seam): `worldgen.graph` defines a `GraphBackend` protocol with `FilesystemGraph` (default, in-memory from catalog) and `SqliteGraph` (reads the new `edges` table materialized by `rebuild_index`). Backends must produce identical edge sets (tested). `navigate traverse --backend` selects; sqlite falls back to filesystem when the index is absent. Filesystem stays canonical; the graph is a derived projection. See `docs/development/adr-0008-graph-abstraction-seam.md`.

## Known limitations

- Multi-file recipe mutations are staged at the recipe boundary (`src/worldgen/staging.py`); external-service failures mid-flight (LiteLLM) can still leave partial state before the commit.
- Identity resolution remains heuristic and conservative.
- Planned model-assisted recipes other than optional ingest interpretation, characterization wording, and construct discovery are not implemented. Context compilation is deterministic only.
- The Context Registry has no Explorer page. Scope labels are not an access-control policy. `openai-prefix` cannot confirm prefix residency without a deployment probe hook; LMCache residency depends on the store.
- Conflicting assertions are surfaced in Contexts; `reconcile-claims` proposes resolutions but acceptance remains human-governed.
- Task matching is lexical plus graph proximity; there is no semantic search.
- Explorer is local-only with no authentication; it defaults to `127.0.0.1`. Binding a public interface exposes accept/reject and compile actions.
- The Explorer has no recipe-run UI and no whole-World graph by design.

## Open questions

- Which reconciliation improvements come next: `identify-gaps` consuming reconciliation output, identity resolution, or relationship discovery?
- Should the LMCache/OpenAI-prefix probes grow a shared deployment probe spec (header vs. path convention) so more engines report true residency?

## Immediate next steps

1. G5: The Last Observatory PoC (exploration doc §9) — done, PR #49 merged.
2. G6 (optional): LadybugDB graph backend — done, PR #50 merged (`LadybugGraph`, `worldgen[graph]` extra, `--backend ladybug`).
3. G7: Engagement indicators + self-directed goals — implemented on `feat/g7-engagement-indicators` (`navigate engage`, Goal records, observatory harness integration).
4. `prepare-context` recipe — done: calls the registry services (`create_context` + `prepare_context` with a configurable KV backend) and writes a normal recipe execution record.
5. Real `KVCacheBackend` — done: `openai-prefix` and `lmcache` probeable backends (`src/worldgen/kv_backends.py`), metadata-only stays the default.
6. `reconcile-claims` recipe — done: explicit conflict + temporal-supersession `evidence_review` proposals; acceptance is the human-governed supersession step.
7. Staged-write strategy — done: `src/worldgen/staging.py` overlay + contract validation + byte-snapshot rollback; failed recipes leave canonical files untouched.
8. Navigation follow-ups — done: `navigate-context` recipe, tokenizer-grounded token estimates (`src/worldgen/tokens.py`, used by budget fitting and `context_package.token_estimate`), Chronos-driven revalidation (`revalidate_world`, `worldgen registry revalidate`, `revalidate` temporal action).
9. Session-bootstrap consumption wiring — done: `bootstrap()` / `worldgen navigate bootstrap` / MCP `bootstrap` tool; session change reports fold registry staleness/expiry and planned temporal actions. Consumer-side adoption (Hermes profile session bootstrap calling `bootstrap`) is the remaining external step.

Development delivery convention: substantive work always goes through a feature branch + PR to `main` (`AGENTS.md`, `.pattern/context/conventions.md`).

## Reference links

- Source: `src/worldgen/`
- Tests: `tests/`
- ADRs: `docs/development/`
- Recipes: `docs/world-development-recipes.md`
- Characterization, constructs, context: `docs/characterization-and-context.md`
- Context Registry: `docs/context-registry.md`, ADR 0006
- Explorer UI: `docs/world-explorer.md`
- Fixture: `tests/home_infra.py`, `tests/fixtures/home_infra_world/`
- Charter: `docs/charter.md`
