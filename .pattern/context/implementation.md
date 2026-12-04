# Worldgen Implementation Context

## Current technical structure

- `src/worldgen/world.py`: world package initialization and required directory scaffold.
- `src/worldgen/ingest.py`: source registration, idempotent ingestion, record creation pipeline.
- `src/worldgen/adapters.py`: source-specific extractors for ChatGPT export (directory, JSON file, or zip, including split conversation files) and markdown repositories.
- `src/worldgen/models.py`: optional LiteLLM client for model-assisted interpretation. No model is contacted unless one is configured.
- `src/worldgen/contracts.py` + `src/worldgen/schemas.py`: contract validation and referential integrity checks.
- `src/worldgen/indexer.py`: deterministic rebuild of derived SQLite index.
- `src/worldgen/proposals.py`: deterministic proposal generation for organizational domains.
- `src/worldgen/recipes.py`: recipe contract/catalog, dependency composition, execution lifecycle records.
- `src/worldgen/characterize.py`: guided answers to a `world_characterization` proposal; acceptance writes `world.json` `definition`.
- `src/worldgen/templates.py` + `src/worldgen/bundled_templates/`: bundled/local template resolution (local overrides bundled), hashed `template_application` proposals.
- `src/worldgen/constructs.py`: deterministic and optional model-assisted `semantic_construct` proposals; incremental and idempotent.
- `src/worldgen/context.py`: deterministic `Context` compilation to `contexts/<id>.json` and `.md` from filesystem records.
- `src/worldgen/context_registry.py` + `kv_cache.py`: non-canonical prepared-context manifests in `context_registry/`, three-way fingerprinting, read-only inspect/restore, version snapshots, and a metadata-only KV backend. CLI group `worldgen registry`. Excluded from contract validation, the index, JSON-LD, and Explorer record scans. See `docs/context-registry.md` and ADR 0006.
- `src/worldgen/navigation/`: WAS/1 addresses, deterministic navigation operations, optional validated model suggestions, and append-only sessions in `navigation/`. CLI group `worldgen navigate`. Same operational-metadata exclusion as the registry. See `docs/navigation.md` and ADR 0007.
- `src/worldgen/review.py`: typed accept/reject; per-proposal-type acceptance handlers registered by the services above.
- `src/worldgen/cli.py`: Click CLI for init/ingest/validate/index/propose/explore, review show/accept/reject, characterize/definition, template, constructs, context, recipe, registry, and navigate commands, plus `explore-ui PATH [--host 127.0.0.1] [--port 8765] [--open/--no-open]` which serves the Explorer via uvicorn (lazy import; clear error when the `explorer` extra is missing). Ingest, characterize, constructs, and navigate locate accept an optional LiteLLM model and API base.
- `src/worldgen/explorer_query.py`: read-only Explorer query facade (overview, search, get_record, bounded neighborhood, list_* helpers, recipe history, and a non-seeding `list_recipe_catalog`). Optional deps via `worldgen[explorer]`.
- `src/worldgen/explorer_app.py` + `explorer_templates/` + `explorer_static/`: Starlette/Jinja2/HTMX Explorer. GET pages are read-only; the only writes are same-origin POSTs for proposal accept/reject and Context compile through `review.py`/`context.py`. `/recipes` is read-only (no recipe runs from the UI).

## Boundary notes

- Canonical record writes happen through deterministic helpers (`stable_id`, `write_json`) in `src/worldgen/utils.py`.
- Recipe definitions/executions are separate from canonical world records and live under `recipes/`.
- Validation intentionally excludes derived and raw-source directories where appropriate.

## Test anchors

- `tests/test_world_foundation.py`: world lifecycle, ingestion behavior, conflict/provenance, index, JSON-LD round-trip.
- `tests/test_recipes.py`: recipe catalog, contract checks, composition, execution metadata and failure behavior.
- `tests/test_characterize*.py`, `test_templates.py`, `test_template_cli.py`, `test_review.py`, `test_constructs*.py`, `test_context.py`: service, recipe, and CLI coverage for characterization, templates, review, constructs, and context.
- `tests/test_explorer_query.py`, `test_explorer_app.py`, `test_explorer_review.py`, `test_explore_ui_cli.py`: Explorer query facade, HTTP pages (including no-mutation guarantees), review/compile POSTs, and the `explore-ui` CLI (uvicorn mocked).
- `tests/home_infra.py` + `tests/fixtures/home_infra_world/`: offline home-infrastructure fixture builder; `tests/test_home_infra_e2e.py` runs characterize, template, constructs, and compile-context end to end with model calls blocked.
- `tests/test_navigation.py`: addressing, traversal, scope changes, simulation, sessions, model fallback, canonical-index isolation, the backup-investigation scenario, and the navigate CLI.
