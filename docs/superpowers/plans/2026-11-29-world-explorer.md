# World Explorer UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship the MVP World Explorer: Starlette + Jinja2/HTMX local UI over existing services, with Overview, Knowledge, bounded Graph, Constructs, Sources, Proposals (accept/reject), Context compile/inspect, and read-only recipe history.

**Architecture:** `explorer_query.py` is a read-only facade over filesystem + optional SQLite index. `explorer_app.py` serves HTML/HTMX and graph JSON. Mutations call `review` and `context` only. Optional `worldgen[explorer]` extra; CLI `explore-ui`.

**Tech Stack:** Python 3.12+, Starlette, Uvicorn, Jinja2, HTMX (vendored), lightweight force-graph JS (vendored), pytest + Starlette TestClient, Click, existing Worldgen services.

**Spec:** `docs/superpowers/specs/2026-11-29-world-explorer-design.md`

## Global Constraints

- Canonical JSON remains source of truth; no second persistence store.
- Default bind `127.0.0.1`; broader bind only via explicit `--host`.
- GET/browse paths must not mutate the World.
- MVP mutations only: `accept_proposal`, `reject_proposal`, `compile_context`.
- Graph always bounded (focus required, hop max ≤ 3, node/edge caps); never dump whole World by default.
- Prefer `explicit` relationship_basis; co_occurrence opt-in.
- Optional extra `explorer`; core install must not require Starlette.
- Do not overload existing `worldgen explore` (index CLI); use `explore-ui`.
- TDD; full suite with `.venv/bin/python -m pytest` before each commit (uv run may fail in sandbox).
- Work on branch `feat/world-explorer-ui`.
- Conventional commits (`feat:`, `fix:`, `test:`, `docs:`).
- YAGNI; reuse `tests/home_infra.py` fixture.

## File structure

| Path | Responsibility |
|---|---|
| `src/worldgen/explorer_query.py` | Read facade: overview, search, detail, neighborhood, listings |
| `src/worldgen/explorer_app.py` | Starlette app factory, routes, templates binding |
| `src/worldgen/explorer_templates/` | Jinja2 HTML templates |
| `src/worldgen/explorer_static/` | Vendored HTMX + graph JS + CSS |
| `src/worldgen/cli.py` | `explore-ui` command |
| `pyproject.toml` | optional-dependencies `explorer` + package data |
| `tests/test_explorer_query.py` | Query facade tests |
| `tests/test_explorer_app.py` | HTTP/TestClient tests |
| Docs + continuity | User docs + CURRENT/DEVELOPMENT |

---

### Task 1: Packaging extra + query facade (overview/search/detail)

**Files:**
- Modify: `pyproject.toml`
- Create: `src/worldgen/explorer_query.py`
- Create: `tests/test_explorer_query.py`

**Interfaces:**
```python
@dataclass(frozen=True)
class Overview:
    world_id: str
    name: str
    description: str
    definition: dict | None
    foundation: dict | None
    counts: dict[str, int]  # kind -> count
    proposal_status_counts: dict[str, int]
    open_questions: list[str]
    source_count: int
    index_available: bool

def overview(world_path: Path) -> Overview: ...
def search(world_path: Path, q: str, *, kinds: list[str] | None = None, status: str | None = None, limit: int = 50) -> list[dict]: ...
def get_record(world_path: Path, record_id: str) -> dict: ...  # raises FileNotFoundError
```

- [ ] **Step 1: Write failing tests** using `build_home_infra_world` + optional `rebuild_index`
- [ ] **Step 2: Run — expect FAIL** (module missing)
- [ ] **Step 3: Add `pyproject.toml` optional-dependencies and implement query functions** (filesystem-first is OK; use index for counts/search when `indexes/sqlite/world.db` exists)
- [ ] **Step 4: PASS + full suite**
- [ ] **Step 5: Commit** `feat: add explorer query facade and optional explorer extra`

---

### Task 2: Neighborhood graph query

**Files:**
- Modify: `src/worldgen/explorer_query.py`
- Modify: `tests/test_explorer_query.py`

**Interfaces:**
```python
def neighborhood(
    world_path: Path,
    focus_id: str,
    *,
    hops: int = 1,
    include_co_occurrence: bool = False,
    include_inferred: bool = True,
    include_rejected: bool = False,
    max_nodes: int = 80,
    max_edges: int = 160,
) -> dict:  # {nodes: [...], edges: [...], truncated: bool, focus_id, hops}
```

Rules: focus required; clamp hops to 1..3; default skip `co_occurrence` unless opted in; skip rejected unless opted in; set `truncated=True` when caps hit.

- [ ] **Step 1–5:** TDD + commit `feat: add bounded neighborhood query for explorer graph`

---

### Task 3: Listing helpers (constructs, sources, proposals, contexts, recipes)

**Files:**
- Modify: `explorer_query.py`, tests

**Interfaces:**
```python
def list_proposals(world_path: Path, *, status: str | None = None) -> list[dict]: ...
def list_constructs(world_path: Path, *, status: str | None = None) -> list[dict]: ...
def list_sources(world_path: Path) -> list[dict]: ...
def list_contexts(world_path: Path) -> list[dict]: ...
def list_recipe_executions(world_path: Path) -> list[dict]: ...  # thin wrap of recipes.list_execution_history
```

- [ ] **Step 1–5:** TDD + commit `feat: add explorer listing helpers`

---

### Task 4: Starlette app shell + Overview + Knowledge

**Files:**
- Create: `src/worldgen/explorer_app.py`
- Create: `src/worldgen/explorer_templates/base.html`, `overview.html`, `knowledge.html`, `record_detail.html`
- Create: `src/worldgen/explorer_static/app.css` (minimal)
- Create: `tests/test_explorer_app.py`
- Ensure package data included for templates/static

**Interfaces:**
```python
def create_app(world_path: Path) -> Starlette: ...
```

Routes (GET): `/`, `/knowledge`, `/records/{id}`  
App stores `world_path` in state. Missing optional deps should raise a clear ImportError message naming `worldgen[explorer]`.

- [ ] **Step 1: Failing TestClient tests** (skip or xfail cleanly if extras missing — prefer installing extras in test env via pyproject)
- [ ] **Step 2–5:** Implement + commit `feat: add explorer app shell with overview and knowledge views`

Add to `[dependency-groups] dev` or ensure tests install explorer extra: document `uv sync --extra explorer --group dev`. Prefer adding explorer deps to `dev` group as well so CI gets them, **or** mark explorer tests with `pytest.importorskip("starlette")` and add explorer to CI sync. **Decision for implementer:** add `starlette`, `uvicorn`, `jinja2`, `httpx` to **both** `[project.optional-dependencies].explorer` and `[dependency-groups].dev` so CI stays green without changing workflow.

---

### Task 5: Graph page + JSON neighborhood endpoint

**Files:**
- Templates: `graph.html`
- Static: vendor minimal HTMX + force-graph (or vis-network lite). Prefer downloading pinned releases into `explorer_static/` during this task; commit the vendor files.
- Routes: `GET /graph`, `GET /api/neighborhood`
- Tests for bounds + default filters

- [ ] **Step 1–5:** TDD + commit `feat: add explorer graph view with bounded neighborhood API`

---

### Task 6: Constructs + Sources pages

**Files:**
- Templates + routes: `/constructs`, `/constructs/{id}`, `/sources`, `/sources/{id}`
- Tests

- [ ] **Step 1–5:** TDD + commit `feat: add explorer constructs and sources views`

---

### Task 7: Proposals review mutations + Context compile

**Files:**
- Routes: `/proposals`, `/proposals/{id}`, POST accept/reject; `/contexts`, `/contexts/compile` (form), `/contexts/{id}`
- Call `accept_proposal` / `reject_proposal` / `compile_context`
- CSRF-safe: use POST + Same-origin; simple form posts via HTMX/HTML
- Tests: GET proposals no mutation; POST accept changes status; compile creates context files

- [ ] **Step 1–5:** TDD + commit `feat: add explorer proposal review and context compile`

---

### Task 8: Recipes history + CLI explore-ui + docs/continuity

**Files:**
- Route: `/recipes` read-only
- `cli.py`: `explore-ui` command starting uvicorn
- Docs: `docs/world-explorer.md`, README pointer, continuity CURRENT/DEVELOPMENT
- Tests for CLI help / import path

```python
@main.command("explore-ui")
@click.argument("path")
@click.option("--host", default="127.0.0.1")
@click.option("--port", default=8765, type=int)
@click.option("--open/--no-open", default=False)
def explore_ui_cmd(...):
    # import create_app; uvicorn.run(...)
```

- [ ] **Step 1–5:** TDD where practical + commit `feat: add explore-ui CLI and explorer documentation`

---

## Self-review (plan vs spec)

| Spec area | Tasks |
|---|---|
| Query facade | 1–3 |
| App shell Overview/Knowledge | 4 |
| Graph first-class bounded | 2, 5 |
| Constructs/Sources | 6 |
| Proposals + Context mutations | 7 |
| Recipes read-only + CLI + docs | 8 |
| Optional extra / localhost default | 1, 4, 8 |
| No whole-World graph / no recipe run UI | Constraints + tasks 5, 7–8 |

## Notes for SDD controllers

- Install/verify explorer deps before Task 4 HTTP tests: `uv sync --extra explorer --group dev` (or rely on dev group including them).
- Do not start implementation on `main`; stay on `feat/world-explorer-ui`.
- After all tasks: final branch review, then finishing options.
