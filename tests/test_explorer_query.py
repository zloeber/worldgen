from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from home_infra import build_home_infra_world
from worldgen.explorer_query import Overview, get_record, overview, search
from worldgen.indexer import rebuild_index
from worldgen.utils import read_json, write_json
from worldgen.world import init_world


def _snapshot(world: Path) -> dict[str, str]:
    return {
        str(p.relative_to(world)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(world.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


def test_overview_without_index_counts_from_filesystem(world: Path) -> None:
    result = overview(world)
    assert isinstance(result, Overview)
    assert result.name == "Home Lab"
    assert result.index_available is False
    assert result.counts["Entity"] == 11
    assert result.counts["Relationship"] == 13
    assert result.counts["Assertion"] == 6
    assert result.counts["Evidence"] == 8
    assert result.counts["Observation"] == 7
    assert result.source_count == 2
    assert result.definition is None
    assert result.open_questions == []


def test_overview_with_index_matches_filesystem(world: Path) -> None:
    without = overview(world)
    rebuild_index(world)
    with_index = overview(world)
    assert with_index.index_available is True
    assert with_index.counts == without.counts
    assert with_index.proposal_status_counts == without.proposal_status_counts


def test_overview_surfaces_definition_foundation_and_open_questions(world: Path) -> None:
    world_json = read_json(world / "world.json")
    world_json["definition"] = {"purpose": "Map the lab", "open_questions": ["Which VLAN?"]}
    world_json["foundation"] = {"domain": "homelab"}
    write_json(world / "world.json", world_json)
    result = overview(world)
    assert result.definition["purpose"] == "Map the lab"
    assert result.foundation == {"domain": "homelab"}
    assert result.open_questions == ["Which VLAN?"]


def test_overview_counts_proposal_statuses(world: Path) -> None:
    for pid, status in (("proposal-a", "pending"), ("proposal-b", "pending"), ("proposal-c", "accepted")):
        write_json(
            world / "proposals" / f"{pid}.json",
            {
                "id": pid,
                "kind": "Proposal",
                "status": status,
                "title": pid,
                "approach": "x",
                "evidence_ids": [],
            },
        )
    assert overview(world).proposal_status_counts == {"pending": 2, "accepted": 1}
    rebuild_index(world)
    assert overview(world).proposal_status_counts == {"pending": 2, "accepted": 1}


def test_overview_empty_world(tmp_path: Path) -> None:
    empty = init_world(tmp_path / "empty", name="Empty", description="nothing here")
    result = overview(empty)
    assert result.counts == {}
    assert result.proposal_status_counts == {}
    assert result.source_count == 0
    assert result.index_available is False


def test_search_is_case_insensitive_and_kind_scoped(world: Path) -> None:
    entity = read_json(next((world / "entities").glob("*.json")))
    lower = search(world, entity["label"].lower(), kinds=["Entity"])
    upper = search(world, entity["label"].upper(), kinds=["Entity"])
    assert lower == upper
    assert any(h["id"] == entity["id"] for h in lower)
    assert all(h["kind"] == "Entity" for h in lower)


def test_search_matches_text_fields_and_respects_filters_and_limit(world: Path) -> None:
    any_entity = next((world / "entities").glob("*.json"))
    entity = read_json(any_entity)
    hits = search(world, entity["label"])
    assert any(h["id"] == entity["id"] for h in hits)
    assert all({"id", "kind", "status", "title"} <= set(h) for h in hits)

    assert search(world, "", kinds=["Entity"], limit=3).__len__() == 3
    assert search(world, "zzz-no-such-text-zzz") == []
    only_candidate = search(world, "", kinds=["Entity"], status="candidate", limit=100)
    assert len(only_candidate) == 11
    assert search(world, "", kinds=["Entity"], status="accepted", limit=100) == []


def test_search_with_index_matches_filesystem(world: Path) -> None:
    expected = search(world, "", kinds=["Assertion"], limit=100)
    rebuild_index(world)
    assert search(world, "", kinds=["Assertion"], limit=100) == expected


def test_search_is_deterministic_and_excludes_raw_and_index(world: Path) -> None:
    (world / "sources" / "raw" / "dump.json").write_text(
        '{"id": "raw-secret", "kind": "Entity", "label": "needle"}', encoding="utf-8"
    )
    rebuild_index(world)
    assert search(world, "needle") == []
    assert search(world, "", limit=100) == search(world, "", limit=100)


def test_get_record_returns_full_record(world: Path) -> None:
    entity = read_json(next((world / "entities").glob("*.json")))
    record = get_record(world, entity["id"])
    assert record == entity
    rel = read_json(next((world / "relationships").glob("*.json")))
    assert get_record(world, rel["id"])["kind"] == "Relationship"
    src = read_json(next((world / "sources" / "manifests").glob("*.json")))
    assert get_record(world, src["id"])["kind"] == "Source"


def test_get_record_missing_or_unsafe_id_raises(world: Path) -> None:
    with pytest.raises(FileNotFoundError):
        get_record(world, "nope-123")
    for bad in ("../world", "entities/../world", "", "..", "a/b"):
        with pytest.raises(FileNotFoundError):
            get_record(world, bad)


def test_queries_never_mutate_world(world: Path) -> None:
    rebuild_index(world)
    before = _snapshot(world)
    entity = read_json(next((world / "entities").glob("*.json")))
    overview(world)
    search(world, "a")
    get_record(world, entity["id"])
    assert _snapshot(world) == before


def test_queries_do_not_create_index_when_absent(world: Path) -> None:
    overview(world)
    search(world, "a")
    assert not (world / "indexes" / "sqlite" / "world.db").exists()
