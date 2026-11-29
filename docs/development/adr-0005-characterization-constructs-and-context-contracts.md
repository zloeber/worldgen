# ADR 0005: Characterization, Constructs, and Context Contracts

## Status

Accepted.

## Context

Worldgen needed a way to describe what a World is for, group existing knowledge into reviewable higher-level constructs, and compile task-specific Contexts for agents. This had to preserve the existing invariants: filesystem-native records, provenance and epistemic boundaries, and human acceptance of interpretation. See `docs/superpowers/specs/2026-11-29-world-characterization-context-design.md`.

## Decision

- Extend contracts additively and keep `contract_version` at `1.0.0`. Existing records stay valid.
- Add three `Proposal.proposal_type` values: `world_characterization`, `template_application`, `semantic_construct`.
- Store accepted characterization as an optional `definition` block on `world.json`, written only by accepting a `world_characterization` proposal. Template applications are appended to `definition.template_applications` with id, version, content hash, and source. `seed-foundation` and its `foundation` data are untouched.
- Register typed acceptance handlers per proposal type in `review.py`. Reject never applies side effects. Proposal types without a handler only change status.
- Constructs are proposals over existing entities. Accepting one creates no entities, relationships, or assertions.
- Compile Contexts deterministically from the filesystem, with no model and no vector store. Add optional fields to `Context` and write a sibling Markdown file. `compile-context` depends on `ingest-source` only, not on the unimplemented `reconcile-claims`.
- Services (`characterize.py`, `templates.py`, `constructs.py`, `context.py`) do not depend on the CLI or recipe runner. Recipes and CLI are thin wrappers.

## Consequences

- Characterization answers and constructs remain interpretations with explicit provenance. They are not promoted to accepted environment facts.
- Older consumers that ignore unknown proposal types, `definition`, or Context fields keep working.
- Validators that enumerate proposal types must include the three new values.
- Conflicts are surfaced in Contexts, not resolved. Resolution waits for `reconcile-claims`.
- The World Explorer UI, model-assisted context refinement, and transactional recipe writes remain deferred.
