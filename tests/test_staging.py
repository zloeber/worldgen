"""Staged-write strategy: overlay, contract validation, atomic commit, rollback."""

from __future__ import annotations

from pathlib import Path

import pytest

from home_infra import build_home_infra_world
from worldgen.contracts import CONTRACT_VERSION
from worldgen.staging import StagedWrite, restore_snapshot, snapshot_world, staged_operation
from worldgen.utils import read_json, write_json


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


def test_staged_write_buffers_until_commit(world: Path) -> None:
    staged = StagedWrite(world)
    payload = {
        "id": "e-test",
        "kind": "Entity",
        "contract_version": CONTRACT_VERSION,
        "created_at": "2026-12-23T00:00:00Z",
        "status": "candidate",
        "label": "Test Entity",
        "normalized_label": "test entity",
        "aliases": [],
        "source_ids": ["src-inventory"],
    }
    staged.write(Path("entities/e-test.json"), payload)
    # not on disk yet
    assert not (world / "entities" / "e-test.json").exists()
    # readable through the overlay
    assert staged.read(Path("entities/e-test.json")) == payload
    assert staged.relative_paths() == ["entities/e-test.json"]
    assert staged.validate() == []
    committed = staged.commit()
    assert committed == ["entities/e-test.json"]
    assert read_json(world / "entities" / "e-test.json") == payload


def test_staged_write_rollback_restores_originals(world: Path) -> None:
    before = (world / "entities" / "e-nas.json").read_bytes()
    staged = StagedWrite(world)
    record = read_json(world / "entities" / "e-nas.json")
    record["label"] = "RENAMED NAS"
    staged.write(Path("entities/e-nas.json"), record)
    staged.write(Path("entities/e-ghost.json"), {"id": "e-ghost", "kind": "Entity"})
    restored = staged.rollback()
    assert "entities/e-nas.json" in restored
    assert "entities/e-ghost.json" in restored
    assert (world / "entities" / "e-nas.json").read_bytes() == before
    assert not (world / "entities" / "e-ghost.json").exists()


def test_staged_operation_validates_then_commits(world: Path) -> None:
    def mutate(staged: StagedWrite) -> None:
        write_json(
            staged.world_path / "entities" / "e-staged.json",
            {
                "id": "e-staged",
                "kind": "Entity",
                "contract_version": CONTRACT_VERSION,
                "created_at": "2026-12-23T00:00:00Z",
                "status": "candidate",
                "label": "Staged",
                "normalized_label": "staged",
                "aliases": [],
                "source_ids": ["src-inventory"],
            },
        )
        staged.write(Path("entities/e-staged.json"), read_json(world / "entities" / "e-staged.json"))

    result = staged_operation(world, mutate)
    assert result["committed"] == ["entities/e-staged.json"]
    assert (world / "entities" / "e-staged.json").is_file()


def test_staged_operation_rolls_back_on_validation_failure(world: Path) -> None:
    before = {path: path.read_bytes() for path in sorted(world.rglob("*.json"))}

    def mutate(staged: StagedWrite) -> None:
        # write a record that breaks referential integrity: assertion at a ghost subject
        staged.write(
            Path("assertions/a-ghost.json"),
            {
                "id": "a-ghost",
                "kind": "Assertion",
                "contract_version": CONTRACT_VERSION,
                "created_at": "2026-12-23T00:00:00Z",
                "status": "candidate",
                "subject_entity_id": "e-ghost",
                "predicate": "is",
                "object_text": "nowhere",
                "evidence_ids": [],
                "interpretation_level": "source_claim",
            },
        )

    with pytest.raises(ValueError, match="validation"):
        staged_operation(world, mutate)
    after = {path: path.read_bytes() for path in sorted(world.rglob("*.json"))}
    assert before == after


def test_staged_operation_rolls_back_on_mutate_exception(world: Path) -> None:
    before = {path: path.read_bytes() for path in sorted(world.rglob("*.json"))}

    def mutate(staged: StagedWrite) -> None:
        staged.write(Path("entities/e-partial.json"), {"id": "e-partial"})
        raise RuntimeError("boom mid-operation")

    with pytest.raises(RuntimeError, match="boom"):
        staged_operation(world, mutate)
    after = {path: path.read_bytes() for path in sorted(world.rglob("*.json"))}
    assert before == after


def test_snapshot_and_restore_round_trip(world: Path) -> None:
    snapshot = snapshot_world(world)
    write_json(world / "entities" / "e-new.json", {"id": "e-new", "kind": "Entity"})
    record = read_json(world / "entities" / "e-nas.json")
    record["label"] = "Changed"
    write_json(world / "entities" / "e-nas.json", record)
    restored = restore_snapshot(world, snapshot)
    assert "entities/e-new.json" in restored
    assert "entities/e-nas.json" in restored
    assert not (world / "entities" / "e-new.json").exists()
    assert read_json(world / "entities" / "e-nas.json")["label"] == "NAS"
