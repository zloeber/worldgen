# World Explorer Local Web UI

**Date:** 2026-11-29  
**Status:** Approved for implementation planning  
**Depends on:** Phases 1–3 (characterization, templates, constructs, context) — implemented  
**Related:** `docs/superpowers/specs/2026-11-29-world-characterization-context-design.md` (Explorer deferred there)

## 1. Goal

Provide a local-first web interface so a human can explore a World package, understand provenance and epistemic status, review proposals, compile task-specific Contexts, and navigate relationships via lists **and** a first-class bounded graph—without introducing a second persistence model, cloud auth, or an agent framework.

## 2. Decisions locked in design review

| Topic | Decision |
|---|---|
| Spec scope | Full product surface documented; explicit MVP for first implementation plan |
| Stack | Starlette/FastAPI-style lightweight Python app + server-rendered HTML/HTMX; no SPA build pipeline |
| Mutations (MVP) | Proposal accept/reject + context compile/save only |
| Graph | First-class Graph nav alongside lists from day one; always bounded (never whole-World dump by default) |
| Architecture | Read/query facade over filesystem + derived SQLite index; mutations call existing services |

## 3. Architecture

### 3.1 Local-first constraints

- Canonical JSON on disk is the source of truth.
- Derived SQLite index accelerates list/search; missing/stale index yields a clear “rebuild index” hint, not silent wrong answers.
- No second database, cloud authentication service, or remote multi-user mode in this design.
- Default bind address: `127.0.0.1` (opt-in only for broader bind).
- Optional install extra named `explorer` (`worldgen[explorer]`) so the core package stays lean.

### 3.2 Layers

1. **Query / read facade** (`src/worldgen/explorer_query.py`)  
   Overview stats, search/filter, record detail DTOs, bounded neighborhoods, source/construct/context/recipe-history listings. Reads files and/or index only.

2. **Mutation adapters**  
   Call existing `review.accept_proposal` / `reject_proposal` and `context.compile_context` (plus load of saved contexts). No shell execution; no arbitrary recipe runner in MVP.

3. **HTTP app** (`src/worldgen/explorer_app.py` + templates/static under `src/worldgen/explorer_static/` or sibling package data)  
   **Starlette** + Jinja2 + HTMX partials; small JSON endpoints for graph payloads. Static assets for HTMX and a lightweight graph library (vendored for offline use).

CLI and UI must share the same underlying services; the UI must not reimplement acceptance or compilation logic.

### 3.3 CLI entry

- Prefer `worldgen explore-ui <world-path> [--host 127.0.0.1] [--port N] [--open]`  
  Avoid overloading existing `worldgen explore` (SQLite index inspection).
- Starting the UI must not mutate the World except when the user explicitly triggers MVP mutations.

## 4. Navigation and views

### 4.1 Global chrome

- Coherent nav across views
- World name / identity
- Global or section search
- Clear visual distinction between candidate and accepted information
- Links between related records
- Useful empty states; responsive layout; accessible controls
- Exploration-first UX (not an admin dashboard)

### 4.2 View catalog

| View | Full product | MVP |
|---|---|---|
| **Overview** | Definition/purpose/scope, counts by kind (with caveat that counts ≠ quality), proposal status counts, sources summary, recent recipe activity, open questions | Yes |
| **Knowledge** | Search/filter entities, relationships, assertions, observations, evidence; detail with aliases, relationships, assertions, observations, evidence, confidence/epistemic status, temporal fields, related constructs | Yes |
| **Graph** | First-class explorer with focus, hops, filters, caps; click opens shared detail panel | Yes (bounded) |
| **Constructs** | Proposed/accepted constructs, membership, evidence, overlaps, discovery method, rationale | Yes (list + detail) |
| **Sources & provenance** | Source inventory, type/origin/hash/ingest status, drill to observations/evidence, warnings | Yes (list + detail) |
| **Proposals & review** | Rationale, evidence, accept/reject, consequences, conflicting claims | Yes (+ mutations) |
| **Context** | Task input → compile → inspect selection reasons, provenance, uncertainty, agent markdown; save artifacts | Yes (+ compile) |
| **Recipes & history** | Catalog, implementation status, execution history, I/O, warnings, model metadata | Read-only list/history in MVP; execution later |

### 4.3 Knowledge detail requirements

**Entity:** canonical id, aliases, relationships, assertions, observations, evidence/source refs, confidence/epistemic status, temporal info, related constructs.

**Relationship:** origin and evidence; distinguish `relationship_basis` values (`explicit`, `co_occurrence`, `inferred`).

## 5. Graph explorer

### 5.1 Behavior

- Entry points: Graph nav; “Open in graph” from entity/construct detail.
- Focus required: entity id or construct proposal/accepted construct focus.
- Default hop depth: 1; hard max small (2–3).
- Filters: relationship_basis (default emphasize `explicit`; co-occurrence opt-in), status (hide rejected by default), kind filters.
- Hard caps on nodes/edges with explicit truncation messaging and expand controls.
- Visual encoding: edge style by basis; node style by status (candidate vs accepted) and kind.
- Node selection reuses the Knowledge detail panel / DTO—no parallel graph-only record model.
- Client: static JS force/DAG library; not a React SPA.

### 5.2 Non-goals for graph

- Auto-layout of every entity in the World
- Graph as the only exploration path
- Treating co-occurrence edges as semantic by default presentation

## 6. Query facade (contract sketch)

Exact names may adjust during planning; responsibilities are fixed:

| Operation | Purpose |
|---|---|
| `overview(world_path)` | Counts, definition summary, open questions, recent activity |
| `search(world_path, q, kinds, status, limit)` | Cross-kind or kind-scoped search |
| `get_record(world_path, id)` | Detail DTO with linked refs |
| `neighborhood(world_path, focus_id, hops, filters, limit)` | Bounded subgraph payload |
| `list_proposals` / `list_constructs` / `list_sources` / `list_contexts` / `list_recipe_executions` | Section listings |

GET/read paths must not write World files. Index rebuild remains an explicit CLI (or later UI) action, not an automatic side effect of browsing.

## 7. Mutations (MVP)

| Action | Backing service | Notes |
|---|---|---|
| Accept proposal | `review.accept_proposal` | Typed side effects already registered |
| Reject proposal | `review.reject_proposal` | |
| Compile context | `context.compile_context` | Writes context JSON+MD via existing service |
| View saved context | filesystem/read facade | |

Confirmation UX for accept/reject. No silent mutations. No recipe `run` from UI in MVP.

## 8. Packaging and dependencies

- Optional extra: `explorer` → `starlette`, `uvicorn`, `jinja2`.
- Vendor HTMX + a lightweight graph library as package static assets (offline-first; no CDN required at runtime).
- Document `uv sync --extra explorer` and `worldgen explore-ui`.

## 9. Testing

Use the home-infrastructure fixture World and existing pytest conventions. No live Ollama / real ChatGPT exports.

Minimum coverage:

- Query facade: overview, search, detail, neighborhood bounds/filters, empty world
- HTTP: page loads, search/filter, provenance detail, proposal accept/reject side effects, context compile/inspect
- GET routes cause no World mutations
- Graph JSON respects caps and default basis filters
- Safe error handling for missing world / missing record / missing index

## 10. Documentation

Update user docs for:

- How to install explorer extras and launch the UI
- Navigation map and MVP vs later capabilities
- How provenance and epistemic status appear in the UI
- How graph bounds/filters work
- Reminder that Contexts are views; the World is the substrate

Update `.pattern/continuity` when implementation lands.

## 11. Explicit non-goals (this design / MVP)

- Characterization guided wizard in the browser (CLI remains primary for v1)
- Recipe execution from the UI
- Authentication, TLS termination productization, or multi-user hosting
- Vector database / semantic search requirement
- Second persistence system or UI-owned schema diverging from contracts
- Whole-World single-graph default view

## 12. Acceptance criteria

1. User can launch Explorer against a local World and see Overview with definition and counts.
2. User can search and open Knowledge detail with provenance and epistemic fields.
3. User can explore a bounded Graph from a focus entity/construct with basis filters and caps.
4. User can inspect constructs, sources, and recipe history (read-only history in MVP).
5. User can accept/reject proposals through existing review contracts.
6. User can compile and inspect a Context, including selection reasons and agent markdown.
7. UI and CLI share services; no silent World mutation on browse.
8. Works offline on localhost without cloud services.
9. Tests cover query + HTTP MVP paths on the fixture World.
10. Full product surface is documented; deferred items (recipe run UI, wizard) are explicit.

## 13. Suggested implementation sequence (for the later plan)

1. Query facade + tests on fixture  
2. App shell + Overview + Knowledge list/detail  
3. Graph neighborhood API + Graph page  
4. Constructs + Sources  
5. Proposals review mutations  
6. Context compile/inspect  
7. Recipes history (read-only)  
8. CLI `explore-ui`, packaging extra, docs, continuity  

## 14. Final design principle

The Explorer makes the World inspectable. Lists and details explain records; the graph shows structure without pretending the whole substrate fits in one view. Mutations stay human-governed and contract-identical to the CLI. **The World remains the substrate; Contexts remain views; the Explorer is how humans look.**
