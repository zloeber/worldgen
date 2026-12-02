# Checked-in Demo World Implementation Plan

> **For agentic workers:** execute task by task. Each step is a checkbox. Run `task prepush` before every push.

**Goal:** Commit a deterministic, demo-ready World Package at `examples/demo-world/` built from the home-lab fixture, with `task demo:rebuild` to regenerate it and `task demo:check` to detect drift.

**Spec:** `docs/superpowers/specs/2026-12-02-demo-world-design.md` (see its Revision section: wall-clock timestamps are pinned by the builder).

**Branch:** `feat/demo-world` from `main`.

---

## File map

| File | Action | Responsibility |
| --- | --- | --- |
| `src/worldgen/utils.py` | Modify | `utc_now()` honors `WORLDGEN_FIXED_TIME` when set. Default behavior unchanged. |
| `tests/test_utils_clock.py` | Create | Covers the fixed-clock override and the default. |
| `scripts/build_demo_world.py` | Create | `build_demo(dest)` runs the fixture flow; `main()` writes `examples/demo-world/` atomically. |
| `tests/test_demo_world.py` | Create | Rebuild matches committed demo; committed demo validates; Explorer app loads it. |
| `examples/demo-world/` | Create (generated) | Committed World Package including `indexes/sqlite/world.db`. |
| `Taskfile.yml` | Modify | Add `demo:rebuild`, `demo:check`; add `demo:check` to `prepush`. |
| `README.md` | Modify | Short demo path in Quickstart. |
| `docs/examples/agent-prompts.md` | Modify | Section 8 points at the committed demo. |
| `.pattern/continuity/CURRENT.md`, `DEVELOPMENT.md` | Modify | Record the milestone. |
| `docs/superpowers/specs/2026-12-02-demo-world-design.md` | Modify | Status and revision notes. |

---

### Task 1: Create the branch and carry the spec

- [ ] **Step 1:** Ensure the pre-push PR branch is not needed for this work.

```bash
cd /Users/zloeber/Projects-Personal/worldgen
git fetch origin
git checkout main && git pull --ff-only origin main
git checkout -b feat/demo-world
```

- [ ] **Step 2:** Confirm the spec file came along.

```bash
git status -s   # expect: ?? docs/superpowers/specs/2026-12-02-demo-world-design.md
```

- [ ] **Step 3:** Commit the spec and this plan before implementation.

```bash
git add docs/superpowers/specs/2026-12-02-demo-world-design.md docs/superpowers/plans/2026-12-02-demo-world.md
git commit -m "docs: add demo world design and implementation plan"
```

---

### Task 2: Pin the clock for the builder (TDD)

**Why:** `utc_now()` in `src/worldgen/utils.py` is called by every service that writes records. Without pinning, rebuilds change every timestamp.

- [ ] **Step 1: Write the failing test** at `tests/test_utils_clock.py`:

```python
from __future__ import annotations

import re

import pytest

from worldgen.utils import utc_now

ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def test_utc_now_is_iso_utc_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORLDGEN_FIXED_TIME", raising=False)
    assert ISO_Z.match(utc_now())


def test_utc_now_honors_fixed_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORLDGEN_FIXED_TIME", "2026-01-01T00:00:00Z")
    assert utc_now() == "2026-01-01T00:00:00Z"
```

- [ ] **Step 2: Run it and confirm the second test fails.**

```bash
uv run pytest tests/test_utils_clock.py -q
```

- [ ] **Step 3: Implement** in `src/worldgen/utils.py`:

```python
import os

def utc_now() -> str:
    fixed = os.environ.get("WORLDGEN_FIXED_TIME")
    if fixed:
        return fixed
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
```

- [ ] **Step 4: Run the tests and the full suite.**

```bash
uv run pytest tests/test_utils_clock.py -q && uv run pytest -q
```

- [ ] **Step 5: Commit** `feat: allow pinning utc_now for reproducible builds`.

---

### Task 3: Builder that runs the fixture flow (TDD)

- [ ] **Step 1: Write the failing test** in `tests/test_demo_world.py` first (builder part):

```python
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).parent))  # for home_infra


def _load_builder():
    spec = importlib.util.spec_from_file_location("build_demo_world", ROOT / "scripts" / "build_demo_world.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_builder_reaches_accepted_demo_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ["WORLDGEN_MODEL", "WORLDGEN_MODEL_API_BASE", "OLLAMA_API_BASE", "OPENAI_API_BASE"]:
        monkeypatch.delenv(name, raising=False)
    builder = _load_builder()
    world = builder.build_demo(tmp_path / "demo-world")
    from worldgen.contracts import validate_world
    from worldgen.utils import read_json

    assert validate_world(world) == []
    assert "definition" in read_json(world / "world.json")
    assert list((world / "contexts").glob("*.json"))
    assert (world / "indexes" / "sqlite" / "world.db").exists()
```

- [ ] **Step 2: Run and confirm it fails** (`scripts/build_demo_world.py` does not exist).

- [ ] **Step 3: Implement** `scripts/build_demo_world.py`:
  - Set `WORLDGEN_FIXED_TIME` to the fixture `NOW` (`2026-01-01T00:00:00Z`) inside `build_demo` if not already set (restore prior value afterwards).
  - Refuse to run if any of `WORLDGEN_MODEL`, `WORLDGEN_MODEL_API_BASE`, `OLLAMA_API_BASE`, `OPENAI_API_BASE` is non-empty. Exit non-zero with a message.
  - `build_demo(dest: Path) -> Path`:
    1. `build_home_infra_world(dest)` (import `home_infra` from `tests/`; add `tests/` to `sys.path` inside the script, or move the import into `build_demo`).
    2. `characterize(...)` with `tests/fixtures/home_infra_world/answers.json`, then accept the proposal via `review` service.
    3. Apply the `home-infrastructure` template, then accept.
    4. `discover constructs`, then accept the "Plex group" construct.
    5. Compile the context for `"Plex is down: restore the media library from the NAS backup"`.
    6. `rebuild_index(dest)`.
    7. `validate_world(dest)` must return `[]`.
  - Use the same service calls as `tests/test_home_infra_e2e.py` (read it before writing this step; do not invent new calls).
  - `main()`: build into a temp directory **inside the repo** (`examples/.demo-world.staging/`) so the final move is a same-filesystem rename, then replace `examples/demo-world/` atomically. Delete staging on failure.

- [ ] **Step 4: Run the test and confirm it passes.**

```bash
uv run pytest tests/test_demo_world.py -q
```

- [ ] **Step 5: Commit** `feat: add deterministic demo world builder`.

---

### Task 4: Determinism check (decision gate)

- [ ] **Step 1: Build twice into two temp dirs and compare trees.**

```bash
uv run python scripts/build_demo_world.py --dest /tmp/dw-a
uv run python scripts/build_demo_world.py --dest /tmp/dw-b
diff -r /tmp/dw-a /tmp/dw-b && echo IDENTICAL
```

Add a `--dest` option to the script if needed.

- [ ] **Step 2: Interpret the result.**
  - **All identical:** proceed. `demo:check` compares the full tree byte-for-byte.
  - **Only `world.db` differs:** `demo:check` compares canonical JSON tree plus index rows (query `indexes/sqlite/world.db` for `SELECT * FROM` each table, sorted). Keep the committed `world.db`. Record this in the spec's Revision section.
  - **Other files differ:** find the source (`rg "uuid|utc_now|datetime" src/worldgen`), fix it at the source, and repeat Step 1. Do not weaken the check.

---

### Task 5: Generate and commit the demo

- [ ] **Step 1: Confirm `sources/raw` is ignored** (local raw-source gitignore default from `world.init_world`):

```bash
git check-ignore -v examples/demo-world/sources/raw || true
```

- [ ] **Step 2: Generate.**

```bash
task demo:rebuild   # added in Task 6; or: uv run python scripts/build_demo_world.py
```

- [ ] **Step 3: Review the generated tree** (`find examples/demo-world -type f | sort`), spot-check `world.json` `definition`, one context markdown, and that the conflicting backup claims are present.

- [ ] **Step 4: Commit** `feat: add checked-in demo world`.

---

### Task 6: Taskfile tasks (TDD via the drift test)

- [ ] **Step 1: Add to `Taskfile.yml`:**

```yaml
  demo:rebuild:
    desc: Regenerate examples/demo-world from the home-lab fixture
    cmds:
      - uv run python scripts/build_demo_world.py

  demo:check:
    desc: Fail if examples/demo-world differs from a fresh build
    cmds:
      - uv run python scripts/build_demo_world.py --check
```

- [ ] **Step 2: Implement `--check`** in the script: build into a temp directory, compare with `examples/demo-world/` using the mode chosen in Task 4, print a diff summary, exit 1 on mismatch.

- [ ] **Step 3: Add `demo:check` to `prepush`:**

```yaml
  prepush:
    cmds:
      - task: lint
      - task: test
      - task: demo:check
```

- [ ] **Step 4: Verify both directions.**

```bash
task demo:check                       # passes
echo "x" >> examples/demo-world/world.json && task demo:check; echo "exit=$?"   # fails
git checkout -- examples/demo-world/world.json
```

- [ ] **Step 5: Commit** `chore: add demo:rebuild and demo:check tasks`.

---

### Task 7: Tests for the committed demo

- [ ] **Step 1: Add to `tests/test_demo_world.py`:**
  - Fresh build equals committed demo (same comparison mode as `--check`).
  - `validate_world(examples/demo-world)` returns `[]`.
  - Explorer app loads it:

```python
def test_explorer_loads_committed_demo() -> None:
    pytest.importorskip("starlette")
    from starlette.testclient import TestClient
    from worldgen.explorer_app import create_app

    app = create_app(ROOT / "examples" / "demo-world")
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
```

  Confirm the root route path in `src/worldgen/explorer_app.py` before running; adjust the path if needed.

- [ ] **Step 2: Run** `uv run pytest tests/test_demo_world.py -q`.

- [ ] **Step 3: Commit** `test: cover committed demo world`.

---

### Task 8: Documentation and continuity

- [ ] **Step 1: README Quickstart** gains:

```bash
uv sync --extra explorer
task explore-ui WORLD=examples/demo-world OPEN=1
```

Keep the existing hand-built `./demo-world` path for ingesting your own data.

- [ ] **Step 2: `docs/examples/agent-prompts.md` section 8** points at `examples/demo-world/` and notes it is generated by `task demo:rebuild`.

- [ ] **Step 3: Spec** status becomes `Accepted` and gains a Revision section (wall-clock pinning, determinism outcome from Task 4).

- [ ] **Step 4: Continuity.** Update `.pattern/continuity/CURRENT.md` (recently completed; known limitation: demo rebuild requires `WORLDGEN_FIXED_TIME`-pinned builder) and append a dated entry to `DEVELOPMENT.md` with primary references.

- [ ] **Step 5: Commit** `docs: document demo world and update continuity`.

---

### Task 9: Verify and ship

- [ ] **Step 1: Full local gate.**

```bash
task prepush
task security
task build
```

- [ ] **Step 2: Two consecutive rebuilds produce no diff.**

```bash
task demo:rebuild && git status -s examples/demo-world   # expect no changes
```

- [ ] **Step 3: Push through the pre-push gate and open a PR to `main`.**

```bash
unset GH_TOKEN GITHUB_TOKEN
git push -u origin feat/demo-world
gh pr create --base main --head feat/demo-world --title "feat: add checked-in demo world" --body-file <(printf '%s\n' "...")
```

Write the PR body from the spec summary, the determinism outcome, and the test plan. Link PR #19 as a prerequisite if it has not merged.
