# Context Registry Resume: Design

Date: 2026-12-03
Status: Ready for implementation
Depends on: ADR 0006 and `docs/context-registry.md` (merged in PR #22, `d3614de`)

## Goal

Make a registered context something an agent can actually resume, version, and inspect without surprising writes.

This session implements three behaviors on the existing registry. It does not add a recipe, a live KV backend, Explorer UI, access control, or a temporal runner.

## Current behavior

Implemented in `src/worldgen/context_registry.py`:

- `render_context` builds the canonical prompt in memory. Nothing in the CLI or in `restore_context` returns that text.
- `restore_context` returns the inspect report plus `cache_hit` and `reconstructed`. `reconstructed: true` means the inputs still exist. It does not mean the caller received the prompt.
- Context identity is `stable_id("pctx", world_id, name, canonical scope)`. `create_context` rejects a second call whose composition differs. `prepare_context` then overwrites `fingerprints` on that same file, so the previous prepared snapshot is gone.
- `inspect_context` and `cache_status` call `_write`. A status check persists staleness, clears `cache_reference` on a miss, and bumps `lifecycle.updated_at`. `test_evicted_cache_keeps_the_registration_reconstructable` asserts that disk side effect.

`list_contexts` globs `context_registry/*.json` only. `is_context_registry_path` treats the whole `context_registry/` tree as non-canonical. Both stay as they are.

## Non-goals

- No `prepare-context` recipe and no recipe execution record.
- No vLLM, SGLang, LMCache, Ollama, or provider client. `metadata-only` stays the only backend.
- No Explorer page.
- No agent ACL. `sharing.mode` stays `isolated`. Scope labels stay labels.
- `plan_temporal_actions` stays a pure name-to-action map. It does not call inspect, restore, or prepare.
- No change to `schema_version` (`1.0.0`) or to canonical `contract_version`.
- The rendered prompt is still not stored in the manifest. Version snapshots store the manifest that existed before a replacement, including fingerprints, not a second copy of entity bodies.

## Decisions

1. **Stable head, immutable previous versions.** The head file remains `context_registry/<id>.json`. The id does not change when the World drifts or the composition grows. Previous heads are copied to `context_registry/versions/<id>/<version>.json` before the head is replaced. `<version>` is the integer on the snapshot, with no `sha256:` prefix in the filename.
2. **A version is a composition or semantic-input change.** The first `prepare` (stored semantic fingerprint is null) does not snapshot. A later `prepare` snapshots only when the new semantic fingerprint differs from the stored one. A model, tokenizer, or inference-config change updates the head in place and does not snapshot. `extend` always snapshots, then replaces the composition.
3. **`create` does not become `extend`.** A repeated `create` with the same name, scope, and composition still returns the head. A repeated `create` with a different composition still raises. The error text tells the caller to use `extend`.
4. **Probe commands are read-only.** `inspect_context`, `restore_context`, and `cache_status` do not write. `refresh_context` persists the live preparation and cache fields. Fingerprints are never modified by inspect or refresh.
5. **`restore` returns the prompt when it can build one.** The string is the return value of `render_context` on the head. It is not written to disk.

## 1. Read-only probe and explicit refresh

`inspect_context` computes the report from an in-memory copy of the head.

- On drift, missing inputs, or expiry it reports `preparation_status: stale` (and `expired` / `reconstructable` as it does today) without changing the file.
- On a cache miss it reports `cache_status: absent` and `cache_reference: null` in the report only. The stored reference stays until refresh, invalidate, or retire.
- The report gains `observed_at`, set to `utc_now()`, so the caller can see when the probe ran.
- Compare manifest bytes before and after. They must be equal.

`cache_status` keeps calling `inspect_context`. It therefore does not write either.

`refresh_context(world_path, context_id, *, backend=None)` performs today's write path:

- Load the head.
- Run the same staleness and backend inspection.
- Write `preparation_status`, `inference.cache_status`, `inference.cache_reference`, `inference.cache_backend`, `lifecycle.cache_verified_at`, and `lifecycle.updated_at`.
- Leave `fingerprints`, `source_revisions`, `composition`, `scope`, and `lineage` unchanged.
- Return the same report shape as `inspect_context`.

CLI:

- `worldgen registry inspect` and `worldgen registry cache-status` stay read-only.
- `worldgen registry refresh PATH ID` calls `refresh_context`.

`invalidate_context` and `retire_context` still write. They are not probes.

Update `test_evicted_cache_keeps_the_registration_reconstructable`: after `inspect_context`, the file bytes are unchanged and the report says `cache_status: absent`. After `refresh_context`, the stored `cache_reference` is null.

## 2. Return the rendered prompt

`restore_context` stays read-only. Its JSON gains:

| Field | When inputs load | When an input file is missing |
| --- | --- | --- |
| `reconstructed` | `true` | `false` |
| `rendered` | the `render_context` string | `null` |
| `rendered_fingerprint` | that string's `sha256:` digest | `null` |
| `cache_hit` | `reusable` from the read-only inspect | `false` |

`rendered_fingerprint` must equal `fingerprints_for(...)["rendered"]` when reconstruction succeeds. Do not add the prompt to the manifest.

CLI:

- `worldgen registry restore` prints the restore JSON, including `rendered`.
- `worldgen registry render PATH ID` prints `render_context` as raw text, not JSON. Exit non-zero with a Click error when an input file is missing. `restore` does not fail in that case; it returns `rendered: null`.

## 3. Versions and extend

### Manifest fields

Add these to new heads. Readers treat a missing `lineage.version` as `1`. Do not rewrite existing manifests just to backfill the field.

- `lineage.version`: positive integer. The head's current version.
- `lineage.extended_from_version`: integer or null. Set by `extend` to the version that was snapshotted. Left null by `prepare`.

`schema_version` stays `"1.0.0"`.

### Snapshot rule

`_snapshot_head(world_path, record)` writes the current head, unchanged, to `context_registry/versions/<id>/<version>.json`. `<version>` is `lineage.version` or `1`. The write is the full manifest JSON. It refuses to overwrite an existing snapshot file.

Call it from `prepare_context` only when `fingerprints.semantic` is a string and the newly computed semantic fingerprint differs. Then increment `lineage.version` on the head and continue the existing prepare write.

Call it from `extend_context` before replacing the composition. Then increment `lineage.version` and set `lineage.extended_from_version` to the snapshotted version.

A model-only `prepare` (same semantic fingerprint, different `model` or `tokenizer`) does not snapshot and does not increment the version. It updates inference fields and cache status on the head.

When semantic, rendered, and cache-compatibility fingerprints are all unchanged, `prepare_context` returns the existing head and does not write. That keeps `prepared_at` stable.

### extend

```text
extend_context(world_path, context_id, *, compiled_context_id, entity_ids, construct_ids, include_world_definition, note)
```

- The head must be `registry_status: registered`. Retired and invalidated heads raise `ValueError`.
- Service arguments default to `None`, which means keep that field. A passed list replaces the field. An empty list clears it. `include_world_definition` passed as true or false replaces that boolean. `note` passed as a string replaces it; there is no clear-note operation in this slice.
- CLI applies only options the user actually passed. `--entity-id` and `--construct-id` are repeatable: absent keeps the list, one or more values replaces it. `--compiled-context` and `--note` replace when passed. `--include-world-definition` and `--no-world-definition` are separate flags, each defaulting to unset; passing both is an error; passing neither keeps the head's boolean. Use Click's parameter source so a default is not mistaken for an explicit value.
- If the resulting composition equals the head, raise `ValueError` matching `composition unchanged`.
- Snapshot, then write the head: new composition, `preparation_status: unprepared`, fingerprints cleared to null, `source_revisions` empty, inference cache fields cleared (`cache_status: absent`, `cache_reference: null`, model and tokenizer fingerprints null).
- `reality`, `scope`, `name`, and an existing `lineage.scenario` stay. Extending a hypothetical branch does not make it observed and does not write canonical World files.
- Do not call the KV backend.
- The head id is unchanged. `create_context` with the new composition still raises the different-composition error.

CLI `worldgen registry extend` accepts the same composition options as `registry create` (`--compiled-context`, `--entity-id`, `--construct-id`, `--note`, `--include-world-definition/--no-world-definition`). It does not accept `--name` or scope options.

### Reading versions

- `list_versions(world_path, context_id)` returns summaries sorted by version: every snapshot plus the head. Each summary has `version`, `semantic` fingerprint, `preparation_status`, and `path` relative to the World.
- `get_context_record` continues to return the head only.
- `get_context_version(world_path, context_id, version: int)` returns the snapshot for an older version and the head when `version` is the head version. Unknown versions raise `FileNotFoundError`.
- CLI `worldgen registry versions PATH ID` prints the summaries.
- CLI `worldgen registry show PATH ID --version N` prints that version's manifest. Omitting `--version` prints the head.

`list_contexts` does not recurse into `versions/`. A version file must not appear as its own registered context. `validate_world` and `rebuild_index` stay clean with version files present because those paths remain under `context_registry/`.

Preparing, extending, inspecting, or refreshing a snapshot path is out of scope. Those commands address the head id only.

## Errors

- `render` of a missing input: `FileNotFoundError` in the service, Click error in the CLI.
- `restore` of a missing input: success JSON with `rendered: null` and `reconstructed: false`.
- `extend` of an unknown id: `FileNotFoundError`.
- `extend` of a retired or invalidated head, or an unchanged composition: `ValueError`.
- `show --version` for a version that was never snapshotted and is not the head: Click error.
- Snapshot write when the target file already exists: `ValueError`. That indicates a version number was reused.

## Tests

Extend `tests/test_context_registry.py`. Keep the existing branch test: branching still does not modify files outside `context_registry/` and does not modify the parent head bytes.

Add:

- `restore_context` on a prepared head returns `rendered` equal to `render_context` and a matching `rendered_fingerprint`.
- After deleting a referenced entity file, `restore_context` returns `rendered: null` and `reconstructed: false`.
- CLI `registry render` prints text starting with `worldgen-prepared-context` and does not print a JSON object.
- CLI `registry render` exits non-zero when an input is missing.
- `inspect_context` and `cache_status` leave the head bytes unchanged after an entity edit and after a backend eviction.
- `refresh_context` after that eviction stores `cache_reference: null` and does not change `fingerprints`.
- Second `prepare` after an entity edit writes `context_registry/versions/<id>/1.json` with the old semantic fingerprint, and the head semantic fingerprint changes. Head `lineage.version` is `2`.
- Second `prepare` with the same inputs and same model does not create a version file. Make the head file read-only before that call and assert the call still succeeds, so the test fails if prepare tries to rewrite an unchanged head.
- `prepare` with a different `--model` and the same inputs updates `model_fingerprint` and does not create a version file.
- `extend` adding an entity snapshots version 1, leaves that snapshot's composition unchanged, sets the head composition to the new entity list, and sets the head `preparation_status` to `unprepared`.
- `extend` with no composition change raises.
- `create` after `extend` still raises `different composition`.
- `list_contexts` returns one row for the head. `validate_world` is empty. The version id is absent from the SQLite index.
- `show --version 1` via `get_context_version` returns the snapshot.

## Docs

Update `docs/context-registry.md` so `render`, `extend`, `versions`, `show --version`, and `refresh` match the commands above, and so it states that `inspect`, `restore`, and `cache-status` do not write. Update `.pattern/continuity/CURRENT.md` next steps when the implementation lands. This spec does not by itself change runtime behavior.

## Implementation order

1. Make inspect and cache-status read-only. Add `refresh_context` and fix the eviction test.
2. Add `rendered` to `restore_context` and the `registry render` command.
3. Add snapshots, `lineage.version`, and `extend_context`.
4. Update `docs/context-registry.md` and continuity.
