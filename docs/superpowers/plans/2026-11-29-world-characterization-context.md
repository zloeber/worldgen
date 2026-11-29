# World Characterization, Constructs, and Context Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement Phases 1–3: World characterization, templates, semantic construct discovery, and deterministic context compilation with shared services, recipes, CLI, and tests (Explorer deferred).

**Architecture:** Thin recipes/CLI call focused services (`characterize`, `templates`, `constructs`, `context`, typed proposal review). Canonical truth remains filesystem JSON. Characterization/template/construct changes go through proposals before acceptance. Context is a derived view, not a second knowledge store.

**Tech Stack:** Python 3.12+, Click, jsonschema, existing LiteLLM optional model adapter, pytest, uv.

**Spec:** `docs/superpowers/specs/2026-11-29-world-characterization-context-design.md`

## Global Constraints

- Preserve existing contracts; extend additively (keep `contract_version` `1.0.0` unless a hard break appears).
- `seed-foundation` remains a real minimal deterministic recipe; do not turn it into a shim.
- Services must be callable without creating recipe execution records.
- Recipe executions are created only by `run_recipe`.
- No cloud requirement, no vector DB, no web Explorer in this plan.
- Do not silently promote inference to accepted knowledge.
- Prefer TDD: failing test → implement → pass → commit.
- Work on branch `feat/world-characterization-context`.
- Commits use conventional subjects (`feat:`, `test:`, `docs:`).
- Run focused tests while iterating; full `uv run pytest` before each commit.
- Do not rewrite unrelated code; YAGNI.

## File structure

| Path | Responsibility |
|---|---|
| `src/worldgen/schemas.py` / `contracts.py` | Additive proposal types + Context/World field validation |
| `src/worldgen/review.py` | Typed proposal accept/reject |
| `src/worldgen/characterize.py` | Characterization draft/proposal/accept |
| `src/worldgen/templates.py` | Template discovery/resolve/apply proposals |
| `src/worldgen/constructs.py` | Candidate generation + construct proposals |
| `src/worldgen/context.py` | Deterministic context compilation |
| `src/worldgen/recipes.py` | Catalog entries + runners for new recipes |
| `src/worldgen/cli.py` | User-facing commands |
| `src/worldgen/templates/home-infrastructure/1.0.0/template.json` | Bundled example template |
| `tests/test_characterize.py` etc. | Vertical-slice tests |
| `tests/fixtures/home_infra_world/` | Demo fixture records (later task) |
| Docs + `.pattern/continuity/*` | User docs + continuity |

---

### Task 1: Additive schemas + typed proposal review

**Files:**
- Modify: `src/worldgen/schemas.py`
- Modify: `src/worldgen/contracts.py` (only if needed for required fields)
- Create: `src/worldgen/review.py`
- Create: `tests/test_review.py`

**Interfaces:**
- Produces:
  - Proposal types enum includes: existing + `world_characterization`, `template_application`, `semantic_construct`
  - `accept_proposal(world_path: Path, proposal_id: str, *, decision_note: str | None = None) -> dict`
  - `reject_proposal(world_path: Path, proposal_id: str, *, decision_note: str | None = None) -> dict`
  - For unknown/unsupported types in this task: accept/reject only updates `status` + `decision` metadata (side-effect handlers for characterization/templates/constructs land in later tasks via registry hooks)

- [ ] **Step 1: Write failing tests**

```python
# tests/test_review.py
from pathlib import Path
from worldgen.contracts import CONTRACT_VERSION, validate_record
from worldgen.review import accept_proposal, reject_proposal
from worldgen.utils import utc_now, write_json
from worldgen.world import init_world

def _write_proposal(world: Path, proposal_type: str, body: dict) -> str:
    pid = f"proposal-test-{proposal_type}"
    write_json(world / "proposals" / f"{pid}.json", {
        "id": pid,
        "kind": "Proposal",
        "contract_version": CONTRACT_VERSION,
        "created_at": utc_now(),
        "status": "proposed",
        "title": "Test",
        "proposal_type": proposal_type,
        "approach": "test",
        "evidence_ids": [],
        "body": body,
    })
    return pid

def test_new_proposal_types_validate(tmp_path: Path) -> None:
    world = tmp_path / "w"
    init_world(world, name="W", description="d")
    for ptype in ("world_characterization", "template_application", "semantic_construct"):
        pid = _write_proposal(world, ptype, {})
        record = (world / "proposals" / f"{pid}.json").read_text()
        import json
        errors = validate_record(json.loads(record), world / "proposals" / f"{pid}.json")
        assert errors == []

def test_accept_and_reject_update_status(tmp_path: Path) -> None:
    world = tmp_path / "w"
    init_world(world, name="W", description="d")
    pid = _write_proposal(world, "organizational_structure", {"candidate_domains": []})
    accepted = accept_proposal(world, pid, decision_note="ok")
    assert accepted["status"] == "accepted"
    assert accepted["decision"]["note"] == "ok"
    pid2 = _write_proposal(world, "organizational_structure", {"x": 1})
    # force unique id
    from worldgen.utils import write_json, utc_now
    from worldgen.contracts import CONTRACT_VERSION
    pid2 = "proposal-test-reject"
    write_json(world / "proposals" / f"{pid2}.json", {
        "id": pid2, "kind": "Proposal", "contract_version": CONTRACT_VERSION,
        "created_at": utc_now(), "status": "proposed", "title": "R",
        "proposal_type": "organizational_structure", "approach": "test",
        "evidence_ids": [], "body": {},
    })
    rejected = reject_proposal(world, pid2, decision_note="no")
    assert rejected["status"] == "rejected"
```

- [ ] **Step 2: Run tests — expect FAIL** (`review` missing / enum rejects new types)

`uv run pytest tests/test_review.py -v`

- [ ] **Step 3: Implement schema enum extension + `review.py`**

Extend `Proposal.properties.proposal_type.enum` with the three new values.

Implement `review.py` to load `proposals/<id>.json`, refuse non-`proposed` status, set status, write `decision: {decided_at, note}`, persist, return record. Provide `register_acceptance_handler(proposal_type, callback)` used by later tasks (default no-op beyond status).

- [ ] **Step 4: Run tests — expect PASS**

`uv run pytest tests/test_review.py -v && uv run pytest -q`

- [ ] **Step 5: Commit**

`feat: add proposal review helpers and characterization proposal types`

---

### Task 2: Characterization service

**Files:**
- Create: `src/worldgen/characterize.py`
- Create: `tests/test_characterize.py`
- Modify: `src/worldgen/review.py` (register `world_characterization` acceptance → write `world.json.definition`)

**Interfaces:**
- Consumes: `review.register_acceptance_handler`, `models.ModelConfig | None`, `complete_with_litellm` optional
- Produces:
  - `DEFINITION_VERSION = "1.0.0"`
  - `build_definition_from_answers(answers: dict) -> dict`
  - `propose_characterization(world_path: Path, answers: dict, *, model: ModelConfig | None = None) -> str` (proposal id)
  - `get_world_definition(world_path: Path) -> dict | None`
  - Deterministic path never calls the model; model path may refine structure but must not invent answer fields the user omitted — validate against schema before write

**Definition body keys:** `version`, `purpose`, `scope`, `boundaries`, `intended_uses`, `terminology`, `source_expectations`, `agent_constraints`, `assumptions`, `open_questions`, `template_applications` (list), `provenance`, `updated_at`

- [ ] **Step 1: Write failing tests** covering: definition from answers; proposal creation; accept writes `world.json.definition`; model fake cannot invent keys; resume/update creates new proposal; missing optional fields OK

```python
def test_deterministic_characterization_proposal_and_accept(tmp_path: Path) -> None:
    world = tmp_path / "w"
    init_world(world, name="Home", description="lab")
    from worldgen.characterize import propose_characterization, get_world_definition
    from worldgen.review import accept_proposal
    answers = {
        "purpose": "represent home network for troubleshooting",
        "scope": "LAN devices and services",
        "boundaries": ["no cloud SaaS credentials"],
        "intended_uses": ["incident triage"],
        "terminology": [{"term": "gw", "aliases": ["gateway"]}],
        "source_expectations": ["router config exports"],
        "agent_constraints": ["do not change firewall rules"],
        "assumptions": ["IPv4 primary"],
        "open_questions": ["Where is DNS authoritative?"],
    }
    pid = propose_characterization(world, answers)
    accept_proposal(world, pid)
    definition = get_world_definition(world)
    assert definition["purpose"] == answers["purpose"]
    assert definition["version"] == "1.0.0"
    assert definition["provenance"]["proposal_id"] == pid
```

- [ ] **Step 2: Run — FAIL**
- [ ] **Step 3: Implement `characterize.py` + acceptance handler**
- [ ] **Step 4: PASS + full suite**
- [ ] **Step 5: Commit** `feat: add world characterization service`

---

### Task 3: characterize-world recipe + CLI

**Files:**
- Modify: `src/worldgen/recipes.py` (add catalog entry `characterize-world` implemented; runner)
- Modify: `src/worldgen/cli.py`
- Modify: `tests/test_recipes.py`, `tests/test_cli.py` (or `tests/test_characterize_cli.py`)

**Interfaces:**
- Recipe id `characterize-world` version `1.0.0`
- Inputs required: `answers` (object) OR allow `answers_json` path handled by CLI before run
- Optional: `model`, `model_api_base`, `accept` (bool, default false — if true, accept after propose only when explicitly set; prefer separate accept command)
- CLI:
  - `worldgen characterize WORLD --answers-json FILE [--model ...] [--accept]`
  - `worldgen definition show WORLD`
  - Extend `review` with `accept`/`reject` subcommands: `worldgen review accept WORLD PROPOSAL_ID` / `reject`

- [ ] **Step 1: Failing CLI/recipe tests**
- [ ] **Step 2: Run — FAIL**
- [ ] **Step 3: Wire recipe + CLI**
- [ ] **Step 4: PASS**
- [ ] **Step 5: Commit** `feat: add characterize-world recipe and CLI`

**Note:** Update `ensure_recipe_catalog` so missing recipes are written; when promoting a catalog recipe from planned→implemented, overwrite on-disk definition if status was `planned` or file missing.

---

### Task 4: Templates service + home-infrastructure template

**Files:**
- Create: `src/worldgen/templates.py`
- Create: `src/worldgen/templates/home-infrastructure/1.0.0/template.json`
- Create: `tests/test_templates.py`
- Modify: `src/worldgen/review.py` handler for `template_application`

**Interfaces:**
- `list_templates(world_path: Path) -> list[dict]` (resolved metadata with `source`, `content_hash`, `overridden: bool`)
- `load_template(world_path: Path, template_id: str, version: str | None = None) -> dict`
- `propose_template_application(world_path: Path, template_id: str, version: str | None = None, *, accepted_contribution_keys: list[str] | None = None) -> str`
- On accept: append to `world.json.definition.template_applications` (create definition shell if missing with provenance noting template-only apply)
- Local `<world>/templates/<id>/<version>/template.json` overrides bundled same id/version; list entry shows `source: local` and `overrides_bundled: true`

**Bundled template** must include suggested concepts, relationship types, characterization questions, source types, operational concerns, example agent tasks, context hints, related recipes — as suggestions only.

- [ ] **Step 1: Failing tests** (load, override, multi-apply provenance, no silent sync)
- [ ] **Step 2: FAIL**
- [ ] **Step 3: Implement**
- [ ] **Step 4: PASS**
- [ ] **Step 5: Commit** `feat: add filesystem template discovery and application proposals`

Ensure package data is included via hatchling (package dir under `src/worldgen/templates` — verify wheel includes JSON; add to `pyproject` package data if needed).

---

### Task 5: Template CLI (+ optional apply-template recipe)

**Files:**
- Modify: `src/worldgen/cli.py`
- Modify: `src/worldgen/recipes.py` — add implemented `apply-template` recipe for execution-history parity
- Create/modify tests

**CLI:** `worldgen template list|show|apply`

- [ ] **Step 1–5:** TDD + commit `feat: add template CLI and apply-template recipe`

---

### Task 6: Construct discovery service

**Files:**
- Create: `src/worldgen/constructs.py`
- Create: `tests/test_constructs.py`
- Modify: `src/worldgen/proposals.py` only if extracting shared helpers — prefer importing shared candidate helpers from `constructs.py` into domain flow later; **do not break** `generate_domain_proposals` behavior/tests
- Register `semantic_construct` acceptance (status + optional `body.acceptance` stamp; do not invent entities)

**Interfaces:**
- `generate_construct_candidates(world_path: Path) -> list[dict]` deterministic
- `propose_constructs(world_path: Path, *, model: ModelConfig | None = None, max_constructs: int = 10) -> list[str]`
- Incremental: load existing `semantic_construct` proposals; skip duplicates (stable id from normalized label+sorted members); supersede when membership materially changes
- Prefer explicit relationships over `co_occurrence` when scoring support
- Model stage optional; validate schema; reject unknown entity/evidence ids

- [ ] **Step 1: Failing tests** (overlap, evidence required, invalid refs, deterministic-only, incremental)
- [ ] **Step 2–5:** Implement, pass, commit `feat: add semantic construct discovery`

---

### Task 7: discover-constructs recipe + CLI

**Files:**
- Modify: `recipes.py`, `cli.py`, tests

**Recipe:** `discover-constructs` implemented; depends_on `ingest-source` only (not discover-domains); optional model inputs.

**CLI:** `worldgen constructs discover|list|show`

Keep `worldgen propose` → `discover-domains` unchanged.

- [ ] **Step 1–5:** TDD + commit `feat: add discover-constructs recipe and CLI`

---

### Task 8: Context compilation service + recipe + CLI

**Files:**
- Create: `src/worldgen/context.py`
- Create: `tests/test_context.py`
- Modify: `schemas.py` Context properties as needed (still additive)
- Modify: `recipes.py` — set `compile-context` to implemented; **remove** hard dependency on `reconcile-claims`; depends_on `ingest-source` (and optionally nothing else)
- Modify: `cli.py` — `worldgen context compile|show`

**Interfaces:**
- `compile_context(world_path: Path, purpose: str, *, entity_ids: list[str] | None = None, max_entities: int = 40, max_assertions: int = 80) -> dict` returns Context record (also writes `contexts/<id>.json` + `contexts/<id>.md`)
- Selection reasons list; include definition orientation + agent_constraints when present
- Deterministic ordering; exclude unrelated; preserve epistemic fields in markdown

- [ ] **Step 1: Failing tests** (selection, limits, provenance, constraints, serialization)
- [ ] **Step 2–5:** Implement, pass, commit `feat: implement compile-context service and CLI`

---

### Task 9: Home-infra fixture + documentation + continuity

**Files:**
- Create: `tests/fixtures/home_infra_world/` minimal valid world JSON set (or builder helper in tests)
- Modify: `README.md`, `docs/world-development-recipes.md`, new `docs/characterization-and-context.md`
- Modify: `.pattern/continuity/CURRENT.md`, append `DEVELOPMENT.md`
- Optional ADR if contract enum extension warrants `docs/development/adr-0005-...md`

- [ ] **Step 1: Fixture loads + end-to-end scripted test** (characterize → template → discover constructs → compile context) without network
- [ ] **Step 2–5:** Docs/continuity + commit `docs: document characterization constructs and context workflows`

---

## Self-review (plan vs spec)

| Spec area | Tasks |
|---|---|
| Characterization + definition on world.json via proposal | 1–3 |
| Templates bundled+local, override, hash, optional | 4–5 |
| discover-constructs + keep discover-domains | 6–7 |
| compile-context deterministic + markdown | 8 |
| Tests + docs; Explorer deferred | 9 |
| seed-foundation untouched as minimal recipe | 2–3 (constraint) |
| Services independent of recipe execution records | All service tasks |

No Explorer tasks included by design.
