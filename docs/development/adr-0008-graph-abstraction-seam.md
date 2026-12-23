# ADR 0008: Graph Abstraction Seam

Status: accepted. Authored 2026-12-22.

## Context

The graph-aware world engine exploration (`exploration-narrative-universe-engine.md` milestone G1, PR #43 follow-up) calls for a first-class graph abstraction over canonical World records. Traversal adjacency was previously computed inline in `navigation.engine._adjacency()` on every operation, and the SQLite index (`indexes/sqlite/world.db`) had no relationship/edge data at all — edges lived only in JSON files.

## Decision

1. **Filesystem remains canonical.** The graph is a derived projection; every node and edge traces to a record id on disk. No graph database is authoritative.
2. **`worldgen.graph` module** defines a minimal `GraphBackend` protocol (`adjacency()`, `edges_for()`) with two implementations:
   - `FilesystemGraph` — in-memory adjacency from the catalog (the historical `_adjacency` behavior, extracted).
   - `SqliteGraph` — reads the `edges` table from the rebuilt index.
3. **`indexer.rebuild_index` materializes an `edges` table**: one row per (relationship, direction), storing the expansion endpoint, reached node, relationship type, basis, status, and filtered evidence ids. Skips superseded/archived relationships, self-loops, and non-Entity endpoints — mirroring `FilesystemGraph` exactly.
4. **Backends must produce identical edge sets.** Enforced by tests (`tests/test_graph.py`): edge-set equality between backends and identical `traverse` results across backends.
5. **`navigate traverse --backend {filesystem,sqlite}`** selects the backend; `sqlite` falls back to `filesystem` when the index is absent or unreadable. Default stays `filesystem` (no behavior change for existing users).
6. **`traverse()` gains an optional `graph` parameter** so callers (and later MCP exposure, milestone G4) can inject any backend.

## Consequences

- Traversal behavior no longer depends on which backend is used; the SQLite index becomes a viable scale path without changing semantics.
- The demo world's committed `world.db` changed (new table); regenerated via `task demo:rebuild`.
- Future backends (e.g. LadybugDB, milestone G6) implement the same protocol and must satisfy the identical-edge-set contract.
- The `edges` table is rebuilt wholesale on every `rebuild_index` call — consistent with the existing determinism story (`rebuild.sh`).

## Update: G6 LadybugDB backend (2026-12-23)

Milestone G6 implemented `LadybugGraph` as a third backend behind the same protocol:

- **Optional extra `worldgen[graph]`** (PyPI package `ladybug>=0.24`, the active community fork of archived Kuzu). Absent package raises `ImportError` with install guidance; tests skip via `pytest.importorskip`.
- **Materialization**: the World is loaded into an embedded Ladybug database at `indexes/ladybug/world.lbug` (Entity node table + `relates` relationship table carrying the full edge payload: relationship id/type/basis/status/evidence ids/followed direction).
- **Idempotent rebuild**: the database directory is wiped and re-materialized on every instantiation — the graph is a derived projection, filesystem records stay canonical (decision 1 above).
- **Ladybug parser constraint**: the openCypher parser only accepts single-pattern `MATCH` with parameters (multi-pattern `MATCH (a), (b) WHERE ...` with `$params` fails to parse). Edge loading chains `MATCH (a:Entity {id: $start}) WITH a MATCH (b:Entity) WHERE b.id = '<literal>'` — worldgen record ids are hex-suffixed and quote-free, so literal interpolation is safe; edge properties remain parameters.
- **Contract**: identical edge sets vs `FilesystemGraph`/`SqliteGraph` and identical `traverse` results, verified on the home-infra fixture and the real home-network world (20 nodes / 26 edges, exact match). `navigate traverse --backend ladybug` selects it.