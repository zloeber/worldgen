# Context Registry

The Context Registry tracks reusable model contexts for a World. It is not the compiled task Context.

| | Compiled Context | Context Registry |
| --- | --- | --- |
| Command | `worldgen context compile` / `context show` | `worldgen registry …` |
| Files | `contexts/<id>.json` and `.md` | `context_registry/<id>.json` |
| Role | Bounded view of World records for an agent to read | Metadata for preparing, restoring, branching, and invalidating a model prefix |
| Contract | Canonical `Context` record, `contract_version` 1.0.0 | `schema_version` 1.0.0, not a canonical record |

A registered context points at World inputs. The KV cache, when a backend has one, is a performance cache. If it disappears, `restore` rebuilds the prompt from those inputs. Decision: `docs/development/adr-0006-context-registry.md`.

## States

These are independent:

| Field | Values | Meaning |
| --- | --- | --- |
| `registry_status` | `registered`, `retired` | The manifest exists and is or is not operational |
| `preparation_status` | `unprepared`, `prepared`, `stale`, `invalidated` | Whether the fingerprinted assembly is current |
| `inference.cache_status` | `absent`, `present`, `incompatible` | What the backend reported at the last prepare or inspect |

`show` prints the manifest as recorded. `inspect`, `restore`, and `cache-status` ask the backend. A manifest is never treated as a cache hit. `reusable` is true only when the context is registered, prepared, reconstructable, unexpired, and the backend reports a compatible resident cache.

The shipped backend is `metadata-only`. It can prepare and restore the semantic context and will always report the cache absent.

## Fingerprints

- **Semantic.** Scope, composition, lineage, and hashes of the referenced inputs (World definition projection when included, compiled Context JSON and Markdown, entity files, construct proposals). A change to an unreferenced entity does not change it.
- **Rendered.** Hash of the canonical prompt text. A renderer change updates this without changing the semantic fingerprint.
- **Cache compatibility.** Rendered fingerprint plus model fingerprint, tokenizer fingerprint, and a flat inference config. A model or tokenizer change updates this without changing the other two.

Worldgen has no monotonic World revision counter. Input hashes are the revision.

The rendered prompt is not stored in the manifest. Entity and assertion bodies stay in their own files.

## Scope

Scope labels are `world_id` plus any of `domain`, `project`, `agent`, `task`, and `compiled_context_id`. They are not new graph nodes. Composition references records that already exist. Including a construct does not accept it.

## Commands

```bash
worldgen registry create ./lab --name "Ops" --agent jax --entity-id e-nas
worldgen registry list ./lab
worldgen registry show ./lab <id>
worldgen registry prepare ./lab <id> --model provider/model/rev --tokenizer tokenizer/rev
worldgen registry inspect ./lab <id>
worldgen registry restore ./lab <id>
worldgen registry branch ./lab <id> --name "Deployment failure" --scenario "The rollout fails closed."
worldgen registry invalidate ./lab <id>
worldgen registry retire ./lab <id>
worldgen registry cache-status ./lab
```

`restore` returns `reconstructed: true` when the World inputs still exist, and `cache_hit: true` only when `reusable` is true. With the metadata-only backend, `cache_hit` is false.

`branch` writes a new manifest with `reality: hypothetical`. It does not modify the parent manifest, entities, assertions, or any other canonical file. The scenario is speculative. An expired branch can still be inspected; it is not reusable.

Notes and scenarios that contain `api_key`, `secret`, `password`, or `token` assignments are rejected. Sharing mode is `isolated`. A cache reference is an opaque backend handle. Holding one does not reveal the prompt that produced it.

## Backends

`KVCacheBackend` is synchronous: `capabilities`, `prepare`, `inspect`, `invalidate`, `release`. Only `metadata-only` is implemented. The others are a documentation survey (`probed: false` in `worldgen.kv_cache.CAPABILITY_MATRIX`). Every surveyed engine that can reuse KV state still requires an exact token prefix. None of them accepts an arbitrary KV fragment, and none of them should be treated as the owner of World knowledge.

| Backend | Cross-request | Cross-session | Survives restart | Explicit cache id | Shared prefix | Exact prefix |
| --- | --- | --- | --- | --- | --- | --- |
| metadata-only | no | no | no | no | no | n/a |
| vLLM automatic prefix caching | yes, in-process | no | no | no | yes | yes |
| SGLang RadixAttention | yes, in-process | no | no | no | yes | yes |
| LMCache, when storage is configured | yes | deployment-dependent | yes, if the store retains blocks | token and model key, not a Worldgen id | yes | yes |
| Ollama | while the model stays loaded | no addressable cache | no | no | indirect | yes |
| Provider prompt caching | yes, inside the provider TTL | yes, inside the TTL | provider-owned | no portable handle | at a breakpoint or prefix | yes |

## Temporal events

`plan_temporal_actions` accepts a plain event and returns action names (`inspect`, `restore`, `prepare`, `branch`). It does not import a scheduler. Recognized types: `agent_waking`, `agent_dormant`, `world_changed`, `context_expiring`, `simulation_created`, `prewarm`. Dormancy inspects; it does not delete the manifest.

## Not in this slice

- No recipe. Call the service or the CLI. A later recipe should record an execution through the existing recipe runner.
- No live vLLM, SGLang, LMCache, Ollama, or provider client.
- No Explorer page.
- No agent ACL beyond the World directory. Scope labels do not grant access.
