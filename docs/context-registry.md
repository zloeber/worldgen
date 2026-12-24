# Context Registry

The Context Registry tracks reusable model contexts for a World. It is not the compiled task Context.

| | Compiled Context | Context Registry |
| --- | --- | --- |
| Command | `worldgen context compile` / `context show` | `worldgen registry …` |
| Files | `contexts/<id>.json` and `.md` | `context_registry/<id>.json`, previous heads under `context_registry/versions/` |
| Role | Bounded view of World records for an agent to read | Metadata for preparing, restoring, branching, and invalidating a model prefix |
| Contract | Canonical `Context` record, `contract_version` 1.0.0 | `schema_version` 1.0.0, not a canonical record |

A registered context points at World inputs. The KV cache, when a backend has one, is a performance cache. If it disappears, `restore` rebuilds the prompt from those inputs. Decision: `docs/development/adr-0006-context-registry.md`.

## States

These are independent:

| Field | Values | Meaning |
| --- | --- | --- |
| `registry_status` | `registered`, `retired` | The manifest exists and is or is not operational |
| `preparation_status` | `unprepared`, `prepared`, `stale`, `invalidated` | Whether the fingerprinted assembly is current |
| `inference.cache_status` | `absent`, `present`, `incompatible` | What the backend reported the last time a command wrote it (`prepare`, `refresh`, `invalidate`, `retire`) |

`show` prints a manifest as recorded. `inspect`, `restore`, and `cache-status` ask the backend and do not write. `refresh` persists the live preparation status and cache fields without changing fingerprints, composition, scope, or lineage. A manifest is never treated as a cache hit. `reusable` is true only when the context is registered, prepared, reconstructable, unexpired, and the backend reports a compatible resident cache. An inspect report includes `observed_at`. On a cache miss the report says `cache_reference: null` while the stored reference stays until refresh, invalidate, or retire.

The shipped backend is `metadata-only`. It can prepare and restore the semantic context and will always report the cache absent.

## Fingerprints

- **Semantic.** Scope, composition, lineage, and hashes of the referenced inputs (World definition projection when included, compiled Context JSON and Markdown, entity files, construct proposals). A change to an unreferenced entity does not change it.
- **Rendered.** Hash of the canonical prompt text. A renderer change updates this without changing the semantic fingerprint.
- **Cache compatibility.** Rendered fingerprint plus model fingerprint, tokenizer fingerprint, and a flat inference config. A model or tokenizer change updates this without changing the other two.

Worldgen has no monotonic World revision counter. Input hashes are the revision.

The rendered prompt is not stored in the manifest. Entity and assertion bodies stay in their own files.

The head file stays `context_registry/<id>.json`. New manifests record `lineage.version` (starting at 1) and `lineage.extended_from_version`. A missing `lineage.version` is read as 1; existing manifests are not rewritten just to add the field. The first `prepare` does not snapshot. A later `prepare` copies the current head to `context_registry/versions/<id>/<version>.json` only when the semantic fingerprint changes, then increments `lineage.version`. A model, tokenizer, or inference-config change updates the head in place. `prepare` does not write at all when the semantic, rendered, and cache-compatibility fingerprints are unchanged. `extend` always snapshots, then replaces the composition and clears fingerprints. `create` still returns the same head for the same composition and still rejects a different composition.

## Scope

Scope labels are `world_id` plus any of `domain`, `project`, `agent`, `task`, and `compiled_context_id`. They are not new graph nodes. Composition references records that already exist. Including a construct does not accept it.

## Commands

```bash
worldgen registry create ./lab --name "Ops" --agent jax --entity-id e-nas
worldgen registry list ./lab
worldgen registry show ./lab <id>
worldgen registry show ./lab <id> --version 1
worldgen registry versions ./lab <id>
worldgen registry prepare ./lab <id> --model provider/model/rev --tokenizer tokenizer/rev
worldgen registry render ./lab <id>
worldgen registry inspect ./lab <id>
worldgen registry restore ./lab <id>
worldgen registry refresh ./lab <id>
worldgen registry extend ./lab <id> --entity-id e-nas --entity-id e-other
worldgen registry branch ./lab <id> --name "Deployment failure" --scenario "The rollout fails closed."
worldgen registry invalidate ./lab <id>
worldgen registry retire ./lab <id>
worldgen registry cache-status ./lab
```

`render` prints the prompt as text. It exits non-zero when an input file is missing. `restore` does not fail in that case: it returns `rendered: null` and `reconstructed: false`. When the inputs load, `restore` returns `rendered` (the same text as `render`) and `rendered_fingerprint`. `cache_hit` is true only when `reusable` is true. With the metadata-only backend, `cache_hit` is false. `restore` does not write the prompt or the manifest.

`extend` takes the same composition options as `create` and no name or scope options. Omitted options keep the current value. Repeatable id options replace the list when passed. `--include-world-definition` and `--no-world-definition` cannot be passed together. An unchanged composition is rejected. Retired and invalidated heads are rejected. The head id does not change, and extending a hypothetical branch does not write canonical World files.

`versions` lists every snapshot plus the head. `show --version` prints that manifest. Commands other than `show` address the head id only.

`branch` writes a new manifest with `reality: hypothetical`. It does not modify the parent manifest, entities, assertions, or any other canonical file. The scenario is speculative. An expired branch can still be inspected; it is not reusable.

Notes and scenarios that contain `api_key`, `secret`, `password`, or `token` assignments are rejected. Sharing mode is `isolated`. A cache reference is an opaque backend handle. Holding one does not reveal the prompt that produced it.

## Backends

`KVCacheBackend` is synchronous: `capabilities`, `prepare`, `inspect`, `invalidate`, `release`. `metadata-only` is the default and always reports the cache absent. `openai-prefix` and `lmcache` are real probeable backends (`src/worldgen/kv_backends.py`), selected explicitly by name or registered via `register_backend` (test doubles, caller-provided engines). They are probe-only: Worldgen never stores KV bytes, only the engine's own handle. `prepare` never uploads prompt bytes.

- `openai-prefix` probes liveness through `GET /v1/models` (endpoint from `WORLDGEN_KV_BASE_URL`). Cache residency is reported only through an explicit deployment probe hook; without one it reports `cached=False` with `compatible=None` — a live server is not a cache hit.
- `lmcache` probes an LMCache store (endpoint from `WORLDGEN_LMCACHE_URL` or `LMCACHE_URL`), stores the block reference LMCache returns, and reports `cached=True` only when the live store confirms the reference is resident.

Every surveyed engine that can reuse KV state still requires an exact token prefix. None of them accepts an arbitrary KV fragment, and none of them should be treated as the owner of World knowledge.

| Backend | Cross-request | Cross-session | Survives restart | Explicit cache id | Shared prefix | Exact prefix |
| --- | --- | --- | --- | --- | --- | --- |
| metadata-only (default) | no | no | no | no | no | n/a |
| openai-prefix (probed) | deployment-dependent | no | no | engine handle | yes | yes |
| lmcache (probed) | yes | yes, if the store retains blocks | yes, if the store retains blocks | LMCache block reference | yes | yes |
| vLLM automatic prefix caching | yes, in-process | no | no | no | yes | yes |
| SGLang RadixAttention | yes, in-process | no | no | no | yes | yes |
| Ollama | while the model stays loaded | no addressable cache | no | no | indirect | yes |
| Provider prompt caching | yes, inside the provider TTL | yes, inside the TTL | provider-owned | no portable handle | at a breakpoint or prefix | yes |

## Revalidation

`worldgen registry revalidate PATH` (service: `revalidate_world`) is the Chronos-driven revalidation pass: it probes every registered manifest read-only for drift, staleness, and expiry, persists changed live fields (`preparation_status`, cache fields, verification timestamp), and reports a per-context result plus planned actions. It never changes fingerprints, composition, scope, or lineage. `session_changes` folds the same signals into a resumed session's change report, and `plan_temporal_actions` maps a `revalidate` event to `inspect` + `refresh`.

## Temporal events

`plan_temporal_actions` accepts a plain event and returns action names (`inspect`, `restore`, `prepare`, `branch`, `refresh`). It does not import a scheduler. Recognized types: `agent_waking`, `agent_dormant`, `world_changed`, `context_expiring`, `simulation_created`, `prewarm`, `revalidate`. Dormancy inspects; it does not delete the manifest.

## Not in this slice

- ~~No recipe.~~ The `prepare-context` recipe now registers and prepares a context through the same services, recording a normal recipe execution.
- No live vLLM, SGLang, Ollama, or provider client beyond the probeable `openai-prefix` and `lmcache` backends.
- No Explorer page.
- No agent ACL beyond the World directory. Scope labels do not grant access.
