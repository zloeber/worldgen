# World Characterization, Construct Discovery, and Context Compilation

**Date:** 2026-11-29  
**Status:** Approved for implementation planning (Phases 1–3)  
**Scope:** Characterization, templates, semantic construct discovery, context compilation, CLI/recipe integration, tests, docs  
**Deferred:** World Explorer web UI (Phase 4), model-assisted context refinement, `reconcile-claims`, transactional multi-file recipe writes

## 1. Goal

Extend Worldgen so a user can characterize a World, optionally apply templates, discover overlapping semantic constructs as reviewable proposals, and compile task-specific Contexts—without cloud services, vector databases, or a parallel persistence model.

Preserve existing invariants: local-first filesystem-native packages, entities/relationships as primary records, provenance and epistemic boundaries, human-governed acceptance, recipe/execution-record architecture, model-provider independence.

## 2. Decisions locked in design review

| Topic | Decision |
|---|---|
| Delivery scope | Phases 1–3 now; Explorer later |
| Foundation vs characterization | Keep `seed-foundation` as a real minimal deterministic recipe; add separate `characterize-world` |
| Definition storage | Additive `definition` block on `world.json` |
| Characterization governance | Proposal → human accept/reject → write `definition` |
| Construct discovery | New `discover-constructs`; keep `discover-domains` intact; share reusable deterministic candidate generation internally |
| Templates | Bundled + world-local; local overrides bundled; optional and additive |
| Implementation shape | Shared services + thin recipes/CLI; no premature service framework |
| Build order | Vertical slices: characterize → templates → constructs → context → (later) Explorer |

## 3. Architecture

### 3.1 Approach

Implement concrete service modules with clear responsibilities. Recipes and CLI call services. Services must not depend on CLI or the recipe runner. Recipe execution records are created only when a recipe runs—not on every direct service call.

Do not create modules for their own sake. Extract shared abstractions only when real duplication appears.

### 3.2 Vertical slices

1. Characterization service → recipe → CLI → tests  
2. Template resolution/application → recipe/CLI integration → tests  
3. Construct discovery service → recipe integration → tests  
4. Context compilation service → recipe integration → tests  
5. Explorer consumes the same services (out of scope for this plan)

### 3.3 Contract policy

- Preserve existing contracts; extend additively.
- Avoid a broad contract-version migration for these features.
- Existing schemas already allow `additionalProperties: true`; prefer additive required/optional fields and additive proposal-type enum values where validation needs them.
- Keep filesystem reads/mutations explicit and testable.

### 3.4 Planned modules (only if each earns its keep)

| Module | Responsibility |
|---|---|
| `characterize.py` | Guided/manual characterization, proposal creation, acceptance into `world.json.definition` |
| `templates.py` | Discover/load/resolve templates, propose applications, record accepted applications |
| `constructs.py` | Deterministic candidates + optional model abstraction, incremental construct proposals |
| `context.py` | Deterministic context selection, Context record + agent-facing markdown |
| `review.py` (optional extract) | Typed proposal accept/reject side effects—only if not cleaner inside the owning services |

Reuse existing: `models.py`, `proposals.py` (domain discovery), `recipes.py`, `contracts.py`/`schemas.py`, `indexer.py`, `cli.py`, `world.py`.

## 4. Characterization and World definition

### 4.1 Recipe roles

| Recipe | Purpose | Interaction | Output |
|---|---|---|---|
| `seed-foundation` | Create a valid minimal World foundation | Deterministic, non-interactive | Minimal foundation metadata on `world.json` |
| `characterize-world` | Establish initial understanding of the World | Guided, optionally model-assisted | Characterization proposal; on accept, enriched `definition` |

Characterization is not a prerequisite for ingestion. Existing ingest workflows remain usable without it.

### 4.2 Persisted `world.json` shape (additive)

```text
foundation     # seed-foundation (unchanged conceptually)
definition     # accepted characterization
  version
  purpose
  scope
  boundaries
  intended_uses
  terminology          # terms and aliases
  source_expectations
  agent_constraints
  assumptions
  open_questions
  template_applications[]   # see Templates
  provenance
    proposal_id
    accepted_at
    answer_origins / epistemic notes
  updated_at
```

Characterization answers are user-provided assertions / proposed understanding—not independently verified environment facts. Do not auto-create accepted Entity/Assertion records from characterization alone.

### 4.3 Workflow

1. User starts characterization for a new or existing World.  
2. System gathers purpose/scope (adaptive questions; skip / uncertain / defer allowed).  
3. Optional model: follow-ups, gap identification, template suggestions, structuring—never invents user facts.  
4. Deterministic fallback when no model: fixed question set → draft from answers only.  
5. System writes a reviewable Proposal with `proposal_type` exactly `world_characterization`.  
6. User accepts or rejects (optionally after edits).  
7. Acceptance merges validated body into `world.json.definition`.  
8. Session is resumable where practical (draft/proposal artifacts under the World filesystem).

### 4.4 Service / CLI

- Service APIs callable without recipe execution records.  
- Recipe `characterize-world` records inputs/outputs/warnings/mutations/model metadata when run as a recipe.  
- CLI: characterize (interactive and `--answers-json`), show definition, accept/reject via review pathway.

## 5. Templates

### 5.1 Locations and resolution

- Bundled: `src/worldgen/templates/<id>/<version>/template.json` (+ optional assets)  
- World-local: `<world>/templates/<id>/<version>/template.json`  
- Same `(id, version)`: local overrides bundled  
- Resolution metadata must make override explicit: `source` (`bundled`|`local`), path, content hash

### 5.2 Semantics

- Optional: Worlds can be characterized with zero templates.  
- Additive: multiple templates may contribute to one World.  
- Suggestions, not schemas: no forced ontology or directory layout.  
- Application is inspectable: proposed contributions vs accepted contributions.  
- No continuous sync: updating a bundled template must not silently modify existing Worlds.  
- Provenance: record exact template `id`, `version`, and content hash on application.

### 5.3 Template contract (high level)

Versioned JSON including: name/description; suggested concepts; relationship types; characterization questions; source types; operational concerns; example agent tasks; context config hints; related recipes.

### 5.4 Application

- `apply` produces a Proposal (not silent mutation of accepted knowledge).  
- On accept, append to `definition.template_applications[]` with: template id/version/hash/source, applied_at, proposal_id, proposed vs accepted contribution snapshots.  
- Ship at least one bundled example: home infrastructure / sysadmin.

### 5.5 CLI / recipe

- `worldgen template list|show|apply`  
- Prefer service + CLI first. Add recipe `apply-template` in the same vertical slice if template application needs execution-history parity with other World-development steps; otherwise CLI-only apply that still writes a Proposal is acceptable for v1. Characterization may optionally consume template suggestions.
- Template-application proposals use `proposal_type` exactly `template_application`.

## 6. Semantic construct discovery

### 6.1 Recipes

- `discover-domains`: keep intact as deterministic domain proposals.  
- `discover-constructs`: higher-level recipe for semantic constructs.  
- Deterministic candidate generation is a reusable internal capability—not necessarily invoked by forcing `discover-domains` as a recipe dependency on every run.

### 6.2 Construct semantics

- A construct may represent a capability, system, concern, process, responsibility, or other meaningful grouping—not only topical domains.  
- Membership may overlap; do not force a partition of the World.  
- Constructs are organizational/interpretive aids, not automatically new environment entities.  
- Every proposed construct and membership cites supporting observations, entities, relationships, and/or claims.  
- Model-generated constructs remain proposals until reviewed.  
- Deterministic-only mode must remain useful without an LLM.  
- Model input is bounded: candidate evidence + relevant existing constructs—not the entire World.  
- Discovery is incremental: reuse existing constructs, detect duplicates, propose deltas/supersessions rather than regenerating a fresh taxonomy each run.

### 6.3 Two-stage process

**Stage A (always):** deterministic candidates from entities/aliases, relationship patterns (prefer `relationship_basis=explicit` over co-occurrence), assertions and epistemic status, observations, source distributions, existing accepted constructs, template suggestions.

**Stage B (optional):** model proposes higher-level labels, descriptions, members, alternatives, uncertainty, and reasons the grouping may be wrong. Validate against schema. Reject invented evidence or relationships.

### 6.4 Persistence

- Additive proposal type exactly `semantic_construct`.  
- Body includes kind/label/description, member entity ids, supporting refs, overlaps, alternatives, discovery method, optional model metadata.  
- Lifecycle: `proposed` → `accepted` | `rejected` | `superseded`.  
- Acceptance does not destroy evidence or convert interpretation into observation.

### 6.5 CLI

- Run via recipe and convenience commands; list/inspect proposed and accepted constructs.

## 7. Context compilation

### 7.1 Role

A Context is a purpose-driven view into a World. It is assembled from existing records—not a competing knowledge store. Agents consume Context without a Worldgen-specific agent runtime.

### 7.2 Selection

Deterministic selection first:

- Task terms, explicit entity refs, relationship proximity (prefer explicit), relevant constructs, source/temporal relevance, epistemic status, configurable size limits.  
- Each included record has a selection reason; exclude unrelated records.  
- Use filesystem + existing SQLite index; no vector database.  
- Model-assisted relevance refinement is optional/future and not required.  
- Recipe dependency: do **not** require unimplemented `reconcile-claims`.

### 7.3 Output

Extend existing `Context` kind additively under `contexts/`:

- Required fields retained (`title`, `entity_ids`, `assertion_ids`, …).  
- Add purpose/task, compilation metadata (world id, state fingerprint, compiled_at, recipe/version, limits), selection reasons, excluded/unresolved where practical, governance/constraints from World definition, epistemic notes.  
- Agent-facing Markdown artifact (sibling `.md` or embedded path) that is portable and inspectable.  
- Deterministic serialization (stable ordering).  
- Preserve provenance, interpretation levels, conflicts, and uncertainty—never flatten to accepted fact.

### 7.4 CLI / recipe

- Implement `compile-context` recipe.  
- CLI: compile from task; inspect compiled context (metadata, markdown, selection rationale).

## 8. Shared proposal review

- Typed accept/reject pathways for characterization, template application, and constructs.  
- Do not implement a generic approval mechanism that bypasses existing review contracts.  
- Accept/reject updates proposal status, records decision metadata, and applies only the side effects defined for that proposal type.  
- CLI `review` gains accept/reject actions; browse remains read-only by default.

## 9. CLI surface (Phases 1–3)

- Characterize / show definition  
- Template list / show / apply  
- Discover constructs / list / inspect constructs  
- Compile context / inspect context  
- Proposal accept/reject for supported types  
- Existing commands remain backward-compatible unless a change is demonstrably necessary

## 10. Testing

Use repository conventions (`uv run pytest`), small fixture Worlds, no live Ollama or real ChatGPT exports for ordinary unit tests.

Minimum coverage:

- Characterization: definition creation, schema validation, optional fields, model output validation (fakes), uncertain/contradictory answers, resume/update, deterministic fallback  
- Templates: load/validate, multi-template contribution, distinguishable suggestions, version/hash/override visibility  
- Constructs: deterministic candidates, model proposal validation, overlapping membership, invalid refs rejected, lifecycle, incremental/idempotent behavior  
- Context: task-specific selection, provenance/epistemic/temporal preservation, size limits, conflicts/missing knowledge, deterministic serialization, unrelated exclusion, agent constraints in output  
- Review: accept/reject side effects without unintended mutations  

Include a home-infrastructure fixture World rich enough for construct/context demos (Explorer later).

## 11. Documentation

Update user and architecture docs for:

- Characterization workflow and World definition contract  
- Template semantics and limitations  
- Construct discovery  
- Context compilation and how an agent consumes Context  
- Provenance / epistemic preservation  
- CLI workflows  
- Implemented vs planned (Explorer deferred)  
- End-to-end example through Phase 1–3 (init → characterize → template → ingest examples → discover constructs → review → compile context)

Update `.pattern/continuity` after substantial implementation. Add ADR(s) only when durable decisions need a permanent record beyond this spec.

## 12. Explicit non-goals (this delivery)

- World Explorer web UI  
- Mandatory universal ontology or forced domain templates  
- Treating co-occurrence as semantic relationship  
- Sending the entire World to an LLM per operation  
- Cloud model requirement or vector database  
- Multi-agent framework dependency  
- Second persistence system for UI  
- Silent promotion of inference to accepted knowledge  
- Continuous template synchronization  
- Making characterization a prerequisite for ingestion

## 13. Acceptance criteria (Phases 1–3)

1. User can characterize a World without manually editing internal files.  
2. Characterization yields a persistent inspectable `definition` after approval.  
3. Optional templates apply without forcing an ontology; applications are inspectable and hashed.  
4. Worldgen can propose higher-level semantic constructs from accumulated knowledge.  
5. Inferred constructs remain proposals until explicitly accepted.  
6. User can compile a task-specific Context with provenance, epistemic status, temporal info, and constraints.  
7. Context is usable by an agent without a Worldgen agent framework.  
8. CLI and recipes share underlying services; recipe executions record lifecycle metadata when used.  
9. Existing ingestion and recipes remain operational.  
10. Core workflows work without cloud services or a vector database.  
11. Tests and docs cover the Phase 1–3 workflow.  
12. Explorer remains explicitly deferred, not partially half-implemented as a second data model.

## 14. Implementation notes for planning

- Prefer TDD per vertical slice.  
- Keep `recipes.py` as orchestration + catalog; push logic into services.  
- Factor deterministic candidate generation carefully so `discover-domains` behavior stays stable.  
- Fake/stub LiteLLM in tests via existing model seams.  
- Do not commit a large architectural refactor before the first slice proves the service pattern.
