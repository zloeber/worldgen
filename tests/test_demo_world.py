from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_demo_world  # noqa: E402

from worldgen.contracts import validate_world  # noqa: E402
from worldgen.utils import read_json  # noqa: E402

COMMITTED = ROOT / "examples" / "demo-world"


@pytest.fixture(autouse=True)
def _no_model(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in build_demo_world.MODEL_ENV:
        monkeypatch.delenv(name, raising=False)


def test_builder_reaches_accepted_demo_state(tmp_path: Path) -> None:
    world = build_demo_world.build_demo(tmp_path / "demo-world")
    assert validate_world(world) == []
    assert "definition" in read_json(world / "world.json")
    assert list((world / "contexts").glob("*.json"))
    assert (world / INDEX).exists()


def test_builds_are_reproducible(tmp_path: Path) -> None:
    first = build_demo_world.build_demo(tmp_path / "a")
    second = build_demo_world.build_demo(tmp_path / "b")
    assert build_demo_world.compare(first, second) == []


def test_committed_demo_matches_fresh_build(tmp_path: Path) -> None:
    fresh = build_demo_world.build_demo(tmp_path / "demo-world")
    assert build_demo_world.compare(fresh, COMMITTED) == []


def test_committed_demo_is_valid() -> None:
    assert validate_world(COMMITTED) == []


def test_committed_demo_has_no_machine_paths() -> None:
    """Committed artifacts must not embed absolute paths from whoever generated them."""
    markers = {str(ROOT), str(Path.home())}
    for path in COMMITTED.rglob("*"):
        if path.is_file() and path.suffix in {".json", ".md", ".jsonl"}:
            text = path.read_text(encoding="utf-8")
            for marker in markers:
                assert marker not in text, f"{path.relative_to(ROOT)} embeds {marker}"


def test_explorer_loads_committed_demo() -> None:
    pytest.importorskip("starlette")
    from starlette.testclient import TestClient

    from worldgen.explorer_app import create_app

    with TestClient(create_app(COMMITTED)) as client:
        assert client.get("/").status_code == 200


INDEX = "indexes/sqlite/world.db"
