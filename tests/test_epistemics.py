"""Participant epistemics: knows/believes overlay and known-subgraph traversal."""

from __future__ import annotations

from pathlib import Path

import pytest

from home_infra import build_home_infra_world
from worldgen.contracts import validate_world
from worldgen.epistemics import knowledge_for, known_subgraph
from worldgen.navigation.address import resolve_address
from worldgen.navigation.catalog import load_catalog
from worldgen.navigation.engine import traverse
from worldgen.utils import write_json


@pytest.fixture
def world(tmp_path: Path) -> Path:
    world = build_home_infra_world(tmp_path / "world")
    # An entity with no relationships: outside every known subgraph unless
    # directly known, so filtering is observable.
    write_json(
        world / "entities" / "e-isolated.json",
        {
            "id": "e-isolated",
            "kind": "Entity",
            "contract_version": "1.0.0",
            "created_at": "2026-12-22T00:00:00Z",
            "status": "candidate",
            "label": "The Isolated Shed",
            "normalized_label": "the isolated shed",
            "aliases": [],
            "source_ids": [],
        },
    )
    return world


def _participant(world: Path, pid: str = "p-zach", kind: str = "human") -> dict:
    record = {
        "id": pid,
        "kind": "Participant",
        "contract_version": "1.0.0",
        "created_at": "2026-12-22T00:00:00Z",
        "status": "active",
        "display_name": pid,
        "participant_kind": kind,
    }
    write_json(world / "participants" / f"{pid}.json", record)
    return record


def _knowledge(world: Path, kid: str, pid: str, target: str, edge_type: str = "knows", **extra) -> dict:
    record = {
        "id": kid,
        "kind": "Knowledge",
        "contract_version": "1.0.0",
        "created_at": "2026-12-22T00:00:00Z",
        "status": "active",
        "participant_id": pid,
        "edge_type": edge_type,
        "target_id": target,
        **extra,
    }
    write_json(world / "knowledge" / f"{kid}.json", record)
    return record


def test_participant_and_knowledge_validate(world: Path) -> None:
    _participant(world)
    _knowledge(world, "k-1", "p-zach", "e-nas")
    errors = validate_world(world)
    assert not errors, [f"{e.path}: {e.message}" for e in errors]


def test_knowledge_referential_integrity(world: Path) -> None:
    _participant(world)
    _knowledge(world, "k-bad", "p-zach", "e-ghost")
    errors = validate_world(world)
    assert any("target_id" in e.message for e in errors)
    _knowledge(world, "k-bad2", "p-ghost", "e-nas")
    errors = validate_world(world)
    assert any("participant_id" in e.message for e in errors)


def test_known_subgraph_closure(world: Path) -> None:
    _participant(world)
    # e-nas directly known; the fixture cluster expands around it;
    # e-isolated (no relationships) stays outside the view.
    _knowledge(world, "k-1", "p-zach", "e-nas")
    view = known_subgraph(world, "p-zach")
    assert "e-nas" in view["seeds"]
    assert "e-nas" in view["reachable"]
    assert "e-backup" in view["reachable"]
    assert view["unknown_entities"] == ["e-isolated"]
    assert view["participant"]["id"] == "p-zach"


def test_unknown_participant_raises(world: Path) -> None:
    with pytest.raises(ValueError, match="unknown participant"):
        traverse(world, "entity/e-nas", participant="p-nobody")


def test_traverse_participant_filters_world(world: Path) -> None:
    _participant(world)
    _knowledge(world, "k-1", "p-zach", "e-nas")
    full = traverse(world, "entity/e-nas", depth=2)
    partial = traverse(world, "entity/e-nas", depth=2, participant="p-zach")
    full_ids = {item["id"] for item in full["path"]}
    partial_ids = {item["id"] for item in partial["path"]}
    assert partial_ids <= full_ids
    assert partial["participant"] == "p-zach"
    assert partial["participant_view"]["unknown_entities"] == ["e-isolated"]
    assert partial["participant_view"]["reachable"]


def test_traverse_participant_unknown_seed(world: Path) -> None:
    _participant(world)
    # Participant knows only the isolated shed; traversing from e-nas is
    # outside their view and reported as an exclusion, not silently dropped.
    _knowledge(world, "k-1", "p-zach", "e-isolated")
    result = traverse(world, "entity/e-nas", depth=1, participant="p-zach")
    assert not result["path"]
    assert any("not known to participant" in item["reason"] for item in result["excluded"])
    # From a known seed, traversal works normally.
    result = traverse(world, "entity/e-isolated", depth=1, participant="p-zach")
    assert result["participant"] == "p-zach"


def test_belief_does_not_mutate_world_truth(world: Path) -> None:
    _participant(world, "p-maren", kind="agent")
    _knowledge(
        world,
        "k-belief",
        "p-maren",
        "e-router",
        edge_type="believes",
        confidence=0.7,
        contradicted_by=["a-backup-storage"],
    )
    view = known_subgraph(world, "p-maren")
    assert "e-router" in view["reachable"]
    belief = knowledge_for(load_catalog(world), "p-maren")[0]
    assert belief["edge_type"] == "believes"
    assert belief["contradicted_by"] == ["a-backup-storage"]
    # World truth untouched: the assertion still stands on its own.
    errors = validate_world(world)
    assert not errors, [f"{e.path}: {e.message}" for e in errors]


def test_participant_addresses_resolve(world: Path) -> None:
    _participant(world, "p-agent-1", kind="agent")
    _knowledge(world, "k-1", "p-agent-1", "e-nas")
    resolved = resolve_address(world, "participant/p-agent-1")
    assert resolved["resolution_method"] == "exact"
    resolved = resolve_address(world, "knowledge/k-1")
    assert resolved["resolution_method"] == "exact"
