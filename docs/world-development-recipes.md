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
- `reconcile-claims` (planned)
- `discover-domains` (**implemented**)
- `discover-constructs` (**implemented**) - evidence-backed `semantic_construct` proposals, deterministic with an optional model
- `identify-gaps` (planned)
- `compile-context` (**implemented**) - deterministic Context JSON + Markdown; depends only on `ingest-source`, not on `reconcile-claims`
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
  - implemented runners for `seed-foundation`, `ingest-source`, `discover-domains`, `characterize-world`, `apply-template`, `discover-constructs`, and `compile-context`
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
- Added characterization and context services and CLI (see `docs/characterization-and-context.md`):
  - `worldgen characterize`, `definition show`, `template list|show|apply`, `constructs discover|list|show`, `context compile|show`
  - `worldgen review accept|reject` with typed acceptance side effects (`world_characterization`, `template_application`, `semantic_construct`)
  - `ensure_recipe_catalog` promotes recipes that are `planned` on disk once they are implemented in code

## 8) Architectural conflicts and unresolved decisions

- **Atomicity for multi-file recipe mutations:** current implementation records failures and mutation paths, but does not implement transactional rollback for partially written files. A next step is staged writes with commit/abort semantics.
- **Execution ordering visibility:** history is persisted per execution record, but not additionally indexed; this is acceptable for filesystem-native scope, but could later use a derived index table.
- **Model metadata policy:** `ingest-source` can optionally call LiteLLM when `model` is supplied. That output stays at `interpretation_level=interpretation` and is not auto-accepted. `characterize-world` and `discover-constructs` can also take an optional model; their output remains a proposal. `compile-context` never calls a model. Other model-assisted recipes remain planned.

## 9) Recommendation for next recipe implementation

Implement **`reconcile-claims`** next. It is still planned and is not a dependency of `compile-context`, which surfaces conflicting assertions side by side instead of resolving them.

It directly builds on already-ingested assertions and evidence, strengthens conflict/supersession lineage, and provides high leverage for both `identify-gaps` and `evaluate-world`. Staged multi-file writes and the World Explorer UI are also deferred.

