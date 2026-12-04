# ADR 0007: World navigation is a projection, not a second graph

## Status

Accepted for WNAS v1.

## Context

Worldgen can ingest sources, compile a task Context, and register that Context for later preparation. An agent can ask for a Context, but it cannot name where it is in the World, walk to a neighbor, narrow that walk, or resume the walk from durable records.

The World already has stable record identities. Entities, relationships, assertions, evidence, sources, observations, compiled Contexts, and proposals are canonical. Semantic constructs are accepted `semantic_construct` proposals, not a separate kind. The Context Registry stores operational manifests under `context_registry/` and is not part of the knowledge graph (ADR 0006). There is no Domain or Project record kind, and ADR 0006 forbids inventing one just to label scope.

## Decision

### Address grammar

Addresses use grammar `was/1`:

```text
world://<world-id>/<type>/<ident>[?via=<type>/<ident>][&focus=<token>]
<type>/<ident>
```

Types are `world`, `domain`, `construct`, `entity`, `relationship`, `assertion`, `evidence`, `source`, `observation`, `context`, `proposal`, `path`, `scenario`, and `query`. `observation` is included because agents enter through observations even though it was not in the first illustrative table. Identifiers may be percent-encoded. A space is allowed in an ident so an alias such as `storage box` can be written down. `..` and unknown query keys are rejected.

The canonical reference is the existing record id and kind. `via` and `focus` are perspective. They do not change identity. A relative address inherits the opened World's id and is marked `navigational_context.scoped`. It does not treat the current record as a parent. An address whose world id differs from the opened World resolves as `cross_world` unless the caller explicitly allows it. Ambiguous matches return every alternative and select none.

`domain` does not create a Domain record. It resolves to an accepted construct or a declared terminology entry with the same name. `construct` resolves to a `semantic_construct` proposal. `scenario` resolves to a hypothetical Context Registry manifest. `path` resolves to a navigation event that recorded that path. `query` is dynamic: it runs deterministic locate and stays ambiguous when scores tie.

Resolution methods are `exact`, `alias`, `semantic`, `ambiguous`, `unresolved`, and `cross_world`. Relative use is reported separately as scoped, so an exact id inside the opened World is still exact.

### Navigation results

`locate`, `traverse`, `expand`, `focus`, `compare`, `simulate`, and `reflect` return a `navigation_result`. The result carries the world id, start, destination, scope, paths, visited and discovered references, evidence ids, exclusions and their reasons, uncertainty, suggestions, and execution metadata. Suggestions are `navigation_recommendation` records. They are not accepted knowledge.

Ranking is explainable and deterministic: exact id, label or alias phrase, term overlap, a capped boost from an explicit neighbor, and a small accepted-status bonus. Embedding similarity is not a ranking signal. A model may suggest destinations only when a completer is supplied. Every suggested id is checked against the current catalog. Unknown ids are excluded. A model failure falls back to the deterministic ranking and says so. Model output never writes a canonical record.

Traversal returns paths, not a flat neighborhood. Each step records the relationship, the direction it was followed, and why it was kept. Cycles, depth, relationship type, basis, status, evidence, construct boundary, and entity class (an `is` assertion, because entities have no type field) are filters. Rejected relationships are excluded with a reason.

`expand` and `focus` propose a composition change. They compile a new Context when asked to apply. They do not overwrite the previous compiled Context. If the target is a registered context, apply calls the registry `extend`, which snapshots the previous head. `compare` reports shared records, one-sided omissions, and declared `conflicts_with` links as different things. `simulate` calls registry `branch` and writes no entity, assertion, or evidence. `reflect` returns prioritized recommendations and stops there.

A rough token budget may drop lower-ranked entity additions. It does not drop uncertainty notes to make a scope look cleaner.

### Sessions

Sessions live under `navigation/sessions/<id>/`. The head is `session.json`. Events are individual JSON files and are not rewritten. A checkpoint stores digests of canonical records, not copies of them. Resume replays events for the current address, discoveries, and questions, then diffs the checkpoint against the World. A new assertion that the compiled Context never included sets `needs_refresh`. That is an omission. The registry semantic fingerprint becomes `stale` only when the registry's own inputs changed. `plan_temporal_actions` may name a registry action; this feature does not add a scheduler.

Sessions record an agent id. They do not share a mutable working scope. Accepted World knowledge remains the only thing another agent can see without reading that session.

### What stays canonical

`navigation/` and `context_registry/` are operational metadata. Validation, the SQLite index, JSON-LD export, and Explorer record scans skip both. The default KV backend remains metadata-only, so a prepared context is not reported as cached.

The Explorer page `/navigate` only reads: resolve, locate, traverse, and reflect. Record pages show the address. Session writes stay on the CLI.

## Consequences

- A World is navigable with no model configured.
- Adding a construct does not change an entity's id or its address.
- Hypothetical branches cannot leak into observed records through this API.
- `worldgen navigate demo PATH` runs the backup-investigation story and writes into that World. Use a disposable copy of the home-infrastructure fixture, or `scripts/demo_navigation.py`.
- Domain addresses are names for constructs or terminology, not a new hierarchy. A World with neither simply leaves a domain address unresolved.
- Chronos, a live KV backend, and a graph as the only Explorer view remain out of scope.
