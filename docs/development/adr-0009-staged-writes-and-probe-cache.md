# ADR 0009: Staged Recipe Writes and Probe-Only Cache Backends

- Status: accepted
- Date: 2026-12-24
- Deciders: Zach (governance), Ares (implementation)
- Related: ADR 0001 (foundation decisions), ADR 0005 (additive contracts), ADR 0006 (Context Registry)

## Context

Three durable decisions were deferred in the roadmap's "Immediate next steps" (items 5, 7, 8 of
`.pattern/continuity/CURRENT.md`):

1. Multi-file recipe mutations were not transactional: a failed or contract-invalid run could leave
   partially written canonical records, with only the execution record as evidence.
2. The Context Registry shipped one KV cache backend (`metadata-only`), which never claims a cache.
   The surveyed engines (vLLM, SGLang, LMCache, Ollama, provider prompt caches) all require exact
   token prefixes and most cannot return a durable cache handle. The question was whether worldgen
   should own KV state or only engine handles.
3. Token budgets in navigation used a `len(json)//4` character heuristic, not a real tokenizer.

## Decisions

### 1. Staged writes at the recipe boundary

Recipe mutations run through an overlay (`src/worldgen/staging.py`):

- `snapshot_world` captures a byte snapshot of every `*.json` file before the run.
- Mutations write through a `StagedWrite` overlay instead of directly to the World.
- Before commit, the overlay is validated against the World contract (`validate_world`).
- On success: commit (atomic file moves). On any failure — mutation exception or validation errors —
  the snapshot is restored and the World is byte-identical to its pre-run state.
- The execution record is written after the rollback decision, so a failed run leaves exactly one
  durable trace: the failed execution itself.

Rejected alternative: per-record journaling with a WAL. It adds a second persistence model inside a
filesystem-native system for marginal gain; the recipe boundary is the natural transaction unit, and
recipes are single logical operations. Remaining gap (documented): recipes calling external services
mid-flight (LiteLLM interpretation) can leave partial state if the service fails after writes — the
commit happens at the recipe boundary, not per external call.

### 2. Probe-only cache backends; worldgen never owns KV bytes

Two real backends ship (`src/worldgen/kv_backends.py`), both probe-only:

- `openai-prefix`: liveness via `GET /v1/models` (`WORLDGEN_KV_BASE_URL`). Cache residency is
  reported only through an explicit deployment probe hook (`cache_probe_path`); without one the
  backend reports `cached=False` with `compatible=None`. **A live server is not a cache hit** —
  worldgen does not pretend otherwise.
- `lmcache`: probes an LMCache store (`WORLDGEN_LMCACHE_URL`/`LMCACHE_URL`), stores the block
  reference LMCache returns, and reports `cached=True` only when the live store confirms residency.

`metadata-only` remains the default. `get_backend` accepts duck-typed backend instances and
`register_backend` registers named instances (test doubles, caller-provided engines). Rationale:
worldgen's contract is knowledge provenance, not inference performance; the engine owns KV state,
worldgen owns the handle and the honest report. This preserves ADR 0006's separation (registry
metadata vs. cache) while making `cached=True` a live observation instead of a survey.

### 3. Tokenizer resolution with honest labels

`src/worldgen/tokens.py` resolves tokenizers in order: explicit tokenizer → `tiktoken` (when
installed) → calibrated whitespace/punctuation fallback. Every estimate carries `method`
(`tiktoken:<encoding>` or `fallback-split`) and `estimated` (true only for the fallback). Budget
fitting inside traversal and `context_package.token_estimate` use the same resolver. The fallback is
labeled, not hidden: an estimate is never presented as exact unless a real tokenizer produced it.

## Consequences

- Failed recipe runs are recoverable by construction; the rollback path is tested (mutation
  exception, contract violation, byte-identical assertion).
- `cached=True` in a registry manifest is now a live, probeable claim. Deployments without a probe
  hook get honest `cached=False` rather than optimistic guesses.
- Chronos-driven revalidation (`revalidate_world`, `worldgen registry revalidate`) probes manifests
  read-only and persists only live fields; fingerprints, composition, scope, and lineage are
  protected.
- The `bootstrap` surface (CLI + MCP tool) is the consumption point for session bootstrap and
  recall: position, bounded context package with token estimate, questions, discoveries,
  revalidation signals, and planned temporal actions in one document.
- No new canonical record kinds; no contract version changes. Additive only.