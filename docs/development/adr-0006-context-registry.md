# ADR 0006: Context Registry separate from compiled Contexts

## Status

Accepted for the first registry slice.

## Context

Worldgen already compiles a task Context into `contexts/<id>.json` and `contexts/<id>.md` (`context.py`, ADR 0005). That record is a bounded view of canonical knowledge for an agent to read.

A second need is persistent, reusable *computational* context: remember which World inputs were assembled for a model, whether that assembly is still current, and whether an inference backend still holds a KV cache for it. Those are different jobs. A KV cache is disposable. The compiled Context and the rest of the World remain the semantic source of truth.

Worldgen has no Domain, Project, Agent, or Task record kinds. Scope labels that pretend to be a new graph would duplicate knowledge the World does not have.

## Decision

- Keep compiled Contexts as the only `Context` record kind. Do not add inference manifests to `contract_version` 1.0.0.
- Store registry manifests under `context_registry/<id>.json` with `schema_version` `1.0.0` and `record_type` `context_registry`. They have no `kind` and are excluded from contract validation, the SQLite index, JSON-LD export, and Explorer record scans.
- The manifest stores references (compiled Context id, entity ids, construct ids, optional World definition projection) plus fingerprints and cache status. It does not copy entity or assertion bodies.
- Distinguish three identities: semantic (scope, composition, lineage, input hashes), rendered (canonical prompt text), and cache compatibility (rendered fingerprint plus model, tokenizer, and flat inference config). A renderer or model change must not be mistaken for a World change, and a World change must not be mistaken for a reusable cache.
- Distinguish recorded lifecycle from live cache state. `cache_status` is `present` only when a backend reports a resident, compatible representation. The default backend is metadata-only and always reports the cache absent.
- Survey vLLM prefix caching, SGLang RadixAttention, LMCache, Ollama, and provider prompt caches as a capability matrix. Do not wrap them in a fake universal KV API. The backend interface is synchronous because the rest of the Worldgen services are synchronous.
- Hypothetical branches are new manifests (`reality: hypothetical`) with a parent id and scenario text. Branching does not write canonical records and does not modify the parent manifest.
- Scope is a label set (`world_id` plus optional domain, project, agent, task, compiled context id), not new entity types.
- Isolation is the World package boundary. `sharing.mode` is `isolated`. There is no agent ACL in Worldgen yet, so a scope label is not an authorization decision. Notes and scenarios that look like secrets are rejected. Cache references must be opaque backend handles, not prompt text.
- Chronos is not a dependency. `plan_temporal_actions` maps a plain event dict to registry action names and performs no I/O.
- The CLI group is `worldgen registry`. `worldgen context` stays the compiled-Context command.

## Consequences

- Worldgen still works with no inference server and no Chronos. Prepare and restore rebuild from World inputs; a cache hit is optional.
- `worldgen registry show` prints the manifest. `inspect`, `restore`, and `cache-status` are the live probe.
- Stale, expired, invalidated, and retired contexts stay on disk for inspection and are not reusable.
- A later recipe should call this service. It should not grow a second workflow engine.
- A later backend may implement the same protocol for one real engine. Until then the capability matrix is documentation, marked `probed: false`.
- Filesystem readers of the World can read manifests. That is the current access boundary.
