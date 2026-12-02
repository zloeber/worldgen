# Checked-in Demo World: Design

Date: 2026-12-02
Status: Accepted (plan: `docs/superpowers/plans/2026-12-02-demo-world.md`)

## Revision (2026-12-02): timestamps

The first draft said records use the fixed `NOW` from the fixture. That holds only for fixture records. Characterization, templates, constructs, review, context compilation, recipes, and world init all call `utc_now()` in `src/worldgen/utils.py`, so a rebuild would change timestamps and `demo:check` would fail on every run.

Decision: `utc_now()` honors `WORLDGEN_FIXED_TIME` when set, and the builder sets it to the fixture `NOW`. Unset behavior is unchanged. This is the one production-code change the demo needs, and it is additive.

## Revision (2026-12-02): determinism and git layout

- **Determinism result:** two independent builds were byte-identical across all 78 files, including `indexes/sqlite/world.db`. `demo:check` still compares the SQLite index by logical dump, so it tolerates a future non-deterministic index without a spec change.
- **Empty directories:** `validate_world` requires `sources/raw`, `sources/excerpts`, and `recipes/executions`. Git does not track empty directories, so a clone would fail validation. The builder writes `.gitkeep` into every empty directory and rewrites the demo `.gitignore` to `sources/raw/*` plus `!sources/raw/.gitkeep`, so the raw-source ignore still applies to real raw sources.
- **Stacking:** this branch depends on the `task prepush` work in PR [#19](https://github.com/zloeber/worldgen/pull/19), so it is stacked on `chore/pre-push-lint-test`.

## Goal

Give a new clone of the repository a demo-ready World Package they can open in the World Explorer with no hand-built setup. The demo is the synthetic home-lab story already exercised by the tests, so the committed demo cannot drift from tested behavior.

## Non-goals

- No new ingest adapters, contract changes, or business logic. The builder only calls existing services.
- No real or personal data. Everything stays synthetic (`tests/fixtures/` policy).
- No model-assisted steps. The demo must be deterministic.
- Not a replacement for the tests. `tests/home_infra.py` remains the fixture of record.

## Decisions

1. **Committed artifact:** a complete World Package at `examples/demo-world/`, including canonical JSON and `indexes/sqlite/world.db`. A clone is usable immediately.
2. **Source of truth:** `tests/fixtures/home_infra_world/` and `tests/home_infra.py`. Changes to the demo come from changing the fixture and rebuilding, never from hand-editing the committed World.
3. **Demo content:** the state the e2e test reaches. That is a characterized and accepted definition, an accepted `home-infrastructure` template application, an accepted "Plex group" construct, and one compiled Context for the Plex/NAS restore task. Conflicting backup claims remain visible.
4. **Atomic replacement:** the committed demo is replaced only after every build step succeeds.

## Layout

```
examples/demo-world/          committed World Package (generated)
tests/home_infra.py           fixture builder (unchanged role)
tests/fixtures/home_infra_world/   seed.json, answers.json (unchanged role)
scripts/build_demo_world.py   thin driver: fixture -> service calls -> index -> replace
```

`scripts/build_demo_world.py` is the only new code. It orchestrates existing functions and adds no domain logic.

## Build flow

1. Build the fixture into a staging directory under a temp path with `build_home_infra_world`.
2. Run the same service calls as `test_characterize_template_constructs_context_end_to_end`, in order:
   - characterize, then accept the proposal
   - apply the `home-infrastructure` template, then accept it
   - discover constructs, then accept the "Plex group" construct
   - compile the Context for "Plex is down: restore the media library from the NAS backup"
3. Rebuild the derived index with `rebuild_index` (`src/worldgen/indexer.py`).
4. Run `validate_world` on the staging directory. It must pass.
5. Replace `examples/demo-world/` with the staging directory.

## Errors

- Any failing step aborts the build with a non-zero exit. The committed demo is untouched.
- The driver refuses to run when a model is configured (`WORLDGEN_MODEL` or related API base set). This keeps output deterministic.
- Staging uses a temp directory, so a crash leaves no partial output in the repository.

## Tasks

- `task demo:rebuild`: runs the build flow and replaces `examples/demo-world/`.
- `task demo:check`: runs the build flow into a temp directory and compares the result to `examples/demo-world/`. It exits non-zero on any difference. Comparison covers the canonical JSON tree and index contents (see Open questions for why not raw `world.db` bytes).
- `task prepush` runs `demo:check` after lint and tests, so a fixture change without a rebuild fails locally before push. CI runs the same check.

## Tests

- Existing `tests/test_home_infra_e2e.py` is unchanged.
- New test: the build flow into a temp directory matches the committed `examples/demo-world/`.
- New test: `validate_world` passes on the committed demo, and `create_app` in `src/worldgen/explorer_app.py` loads it.

## Documentation

- README quickstart gains a short path: `uv sync --extra explorer` then `task explore-ui WORLD=examples/demo-world OPEN=1`. The hand-built `./demo-world` path stays for users who want to ingest their own data.
- `docs/examples/agent-prompts.md` section 8 can point at the committed demo instead of only the test fixture.
- Continuity: update `.pattern/continuity/CURRENT.md` and `DEVELOPMENT.md` when the work lands.

## Open questions and risks

- **SQLite byte determinism.** `world.db` may not be byte-identical across rebuilds because of page layout or timestamps. Before relying on it, verify with two consecutive builds. If it is not stable, `demo:check` compares index row contents, and the committed index is regenerated but not byte-compared.
- **Binary churn.** Each rebuild that changes `world.db` adds a binary diff to git. Keep the fixture stable and rebuild only when the fixture or contracts change.
- **Ordering and timestamps.** Resolved by the revision above: the builder pins `utc_now()` through `WORLDGEN_FIXED_TIME`. Any new clock or random source in the flow (for example `uuid` in `recipes.py`) breaks `demo:check` and must be fixed at the source.
- **Scope of `prepush`.** Adding `demo:check` makes every push depend on the demo build. If the build becomes slow, split it out of `prepush` and keep it in CI only.

## Self-review

- Placeholders: none. Open questions are listed explicitly.
- Consistency: layout, flow, and tests describe the same committed paths and tasks.
- Scope: one implementation plan. The only new code is the driver script, two Taskfile tasks, and tests.
- Ambiguity: "matches" in `demo:check` is defined as canonical JSON plus index row contents, with raw `world.db` bytes as an open question.
