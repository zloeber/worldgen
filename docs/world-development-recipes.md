# World Development Recipes (Milestone Contract)

World Development Recipes are now a first-class, filesystem-native capability in Worldgen.

- **Recipe definitions:** `recipes/definitions/<recipe-id>@1.0.0.json`
- **Execution history:** `recipes/executions/recipe-exec-<id>.json`

Recipe definitions and recipe executions are distinct artifacts so the capability contract and each run can be inspected independently.

## 1) Recipe contract (`version: 1.0.0`)

Each recipe definition includes:

- Stable identifier and version (`id`, `version`)
- Name and purpose (`name`, `purpose`)
- Inputs and prerequisites (`inputs.required`, `inputs.optional`, `prerequisites`)
- Expected outputs (`outputs`)
- Applicable record kinds (`applicable_record_kinds`)
- Deterministic operations (`deterministic_operations`)
- Model-assisted operations (`model_assisted_operations`)
- Validation requirements (`validation_requirements`)
- Evidence and provenance requirements (`evidence_and_provenance_requirements`)
- Side effects and mutations (`side_effects_and_mutations`)
- Human review governance (`human_review_requirements`)
- Execution metadata requirements (`execution_metadata_requirements`)
- Reproducibility expectations (`reproducibility`)
- Composition dependencies (`depends_on`)
- Implementation status (`implemented` or `planned`)

## 2) Recipe execution record contract (`execution_contract_version: 1.0.0`)

Each execution record includes:

- Execution identity and resolved recipe version (`execution_id`, `recipe_id`, `recipe_version`)
- Link to definition (`recipe_definition_path`)
- Lifecycle status and timestamps (`status`, `started_at`, `completed_at`)
- Input snapshot (`inputs`)
- Outputs (`outputs`)
- Lifecycle step statuses (`lifecycle`)
- Side effects as proposed/observed file mutations (`proposed_mutations`)
- Failure and unresolved data (`failure`, `warnings`, `unresolved_questions`)
- Runtime metadata (`runtime.deterministic_operations`, `runtime.model_assisted_operations`, `runtime.model_metadata`)
- Reproducibility metadata (`reproducibility.input_fingerprint`, contract versions, deterministic flag)

Lifecycle steps follow:

1. resolve recipe version
2. inspect prerequisites and state
3. gather inputs
4. execute operations
5. validate outputs
6. record results and provenance
7. generate proposals or changes
8. report warnings and opportunities

Failed executions record the failure and skipped steps; they do not silently promote inferred outputs.

## 3) Initial recipe catalog

The catalog includes:

- `seed-foundation` (**implemented**) - minimal deterministic foundation; unchanged
- `characterize-world` (**implemented**) - answers to a `world_characterization` proposal; accept writes `world.json` `definition`
- `apply-template` (**implemented**) - `template_application` proposal; accept records a hashed application in the definition
- `evaluate-foundation` (planned)
- `ingest-source` (**implemented**)
- `reconcile-source` (planned)
- `resolve-identities` (planned)
- `discover-relationships` (planned)
- `reconcile-claims` (**implemented**) - deterministic conflict and supersession proposals; acceptance is the human-governed step that marks assertions `superseded`
- `discover-domains` (**implemented**)
- `discover-constructs` (**implemented**) - evidence-backed `semantic_construct` proposals, deterministic with an optional model
- `identify-gaps` (planned)
- `compile-context` (**implemented**) - deterministic Context JSON + Markdown; depends only on `ingest-source`, not on `reconcile-claims`
- `prepare-context` (**implemented**) - wraps the Context Registry services: registers a context and prepares it against a KV cache backend (metadata-only default; `openai-prefix`/`lmcache` when configured)
- `navigate-context` (**implemented**) - locate + bounded traverse for a query; emits a context package with a tokenizer-grounded token estimate
- `evaluate-world` (planned)

See `docs/characterization-and-context.md` for the characterization, template, construct, and context workflows.

## 4) Mapping current POC functionality to recipes

| Existing capability | Current command/function | Recipe mapping |
|---|---|---|
| World initialization | `worldgen init` / `init_world` | Enables recipe substrate; seeds recipe catalog |
| Foundation seeding | `worldgen recipe run ... seed-foundation` | `seed-foundation` |
| Source registration + ingest | `worldgen ingest` / `ingest_source` | `ingest-source` |
| Candidate domain proposals | `worldgen propose` / `generate_domain_proposals` | `discover-domains` |
| World characterization | `worldgen characterize`, `definition show`, `review accept` | `characterize-world` |
| Template application | `worldgen template list`, `show`, `apply` | `apply-template` |
| Semantic constructs | `worldgen constructs discover`, `list`, `show` | `discover-constructs` |
| Task context for agents | `worldgen context compile`, `show` | `compile-context` |
| Contract validation | `worldgen validate` / `validate_world` | deterministic validation stage for all recipes |
| Index rebuild + inspection | `worldgen index`, `explore`, `review` | post-recipe inspection and review surfaces |

## 5) Composition and discovery

- Recipe discovery: `worldgen recipe list <world-path>`
- Dependency composition: `worldgen recipe compose <world-path> <recipe-id>...`
- Execution with dependency inclusion: `worldgen recipe run <world-path> <recipe-id> --include-dependencies`

Composition is dependency-ordered and intentionally simple (no workflow engine).

## 6) Canonical records vs proposals

- Recipes may update canonical records when the input is explicit and deterministic (for example `seed-foundation`).
- Recipes generating interpretive or organizational outcomes should prefer proposals (`Proposal`) and candidate statuses over silent promotion.
- Existing ingestion behavior remains aligned with this principle: assertions/relationships/entities are created as `candidate`/`conflicting` states, not auto-accepted.

## 7) Implemented milestone changes

- Added `src/worldgen/recipes.py`:
  - recipe catalog definition
  - contract validation
  - composition helper
  - execution lifecycle recording
  - implemented runners for `seed-foundation`, `ingest-source`, `discover-domains`, `characterize-world`, `apply-template`, `discover-constructs`, `compile-context`, `reconcile-claims`, `prepare-context`, and `navigate-context`
- Added `src/worldgen/staging.py` — staged-write strategy for recipe mutation safety:
  - `StagedWrite` buffers record writes in an overlay until commit
  - `staged_operation` validates the overlay against the World contract, then commits atomically; any failure (mutation exception or validation errors) rolls back to a byte snapshot of every `*.json` file
  - recipe executions that fail now leave canonical files untouched (execution records are the only durable trace)
- Added `src/worldgen/reconcile.py` — `reconcile_claims` groups assertions by (subject, predicate):
  - exact-object conflicts become `evidence_review` proposals citing all conflicting assertions and evidence
  - temporal supersessions (expired `valid_until` with a newer valid assertion) become proposals too
  - accepting a supersession proposal is the human-governed step that marks the older assertion `superseded` with `superseded_by` lineage; conflict proposals carry no canonical side effect on acceptance
- Added `src/worldgen/tokens.py` — tokenizer resolution (explicit tokenizer → `tiktoken` when installed → calibrated whitespace/punctuation fallback) used by `navigate-context` and the navigation engine's budget fitting; estimates are labeled with their method
- Added `src/worldgen/kv_backends.py` — real probeable KV cache backends (ADR 0006):
  - `openai-prefix`: liveness via `GET /v1/models`; cache residency only through an explicit probe hook, otherwise `cached=False` (a live server is not a cache hit)
  - `lmcache`: stores the block reference LMCache returns and probes it; never stores KV bytes
  - metadata-only remains the default; `register_backend` accepts named instances (test doubles, caller-provided engines)
- Added Chronos-driven revalidation (`revalidate_world` + `worldgen registry revalidate`): probes every registered manifest read-only, persists changed live fields, and reports staleness/expiry with planned temporal actions
- Added `bootstrap` (session.py + `worldgen navigate bootstrap` + MCP `bootstrap` tool): the session-bootstrap consumption surface — resumes a session (folding its change report, including registry staleness and expiry signals) or starts one from a task, emitting position, a bounded context package, outstanding questions, discoveries, and suggested temporal actions
- Updated world initialization:
  - creates `recipes/definitions` and `recipes/executions`
  - seeds catalog definitions on init
- Updated world validation:
  - requires recipe directories
  - validates recipe catalog definitions and dependencies
- Extended CLI:
  - `worldgen recipe list`
  - `worldgen recipe compose`
  - `worldgen recipe run`
  - `worldgen recipe history`
  - `worldgen registry revalidate`
  - `worldgen navigate bootstrap`
- Added characterization and context services and CLI (see `docs/characterization-and-context.md`):
  - `worldgen characterize`, `definition show`, `template list|show|apply`, `constructs discover|list|show`, `context compile|show`
  - `worldgen review accept|reject` with typed acceptance side effects (`world_characterization`, `template_application`, `semantic_construct`, `evidence_review`)
  - `ensure_recipe_catalog` promotes recipes that are `planned` on disk once they are implemented in code

## 8) Architectural conflicts and unresolved decisions

- **Atomicity for multi-file recipe mutations:** resolved with staged writes (`src/worldgen/staging.py`). Recipe mutations run through an overlay validated against the World contract before commit; failures roll back to a byte snapshot. Remaining gap: recipes that call external services mid-flight (LiteLLM ingestion) can still leave partial state if the service fails after writes — staged commit happens at the recipe boundary, not per external call.
- **Execution ordering visibility:** history is persisted per execution record, but not additionally indexed; this is acceptable for filesystem-native scope, but could later use a derived index table.
- **Model metadata policy:** `ingest-source` can optionally call LiteLLM when `model` is supplied. That output stays at `interpretation_level=interpretation` and is not auto-accepted. `characterize-world` and `discover-constructs` can also take an optional model; their output remains a proposal. `compile-context` never calls a model. Other model-assisted recipes remain planned.
- **KV cache probe coverage:** `openai-prefix` cannot confirm prefix residency on vanilla vLLM/SGLang deployments without a probe hook; it reports `cached=False` rather than guessing. A deployment-specific probe endpoint (or an engine-side cache-stats API) is the path to true residency reporting.

## 9) Recommendation for next recipe implementation

`reconcile-claims` is implemented; the next-highest-leverage planned recipe is **`identify-gaps`**, which can consume reconciliation output (unresolved conflicts, superseded claims without successors) and construct coverage to propose evidence targets. `resolve-identities` and `discover-relationships` remain the other near-term candidates; both would benefit from the staged-write infrastructure now in place.

