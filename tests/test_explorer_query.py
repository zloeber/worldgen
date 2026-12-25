from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from home_infra import build_home_infra_world
from worldgen.explorer_query import (
    Overview,
    get_record,
    list_constructs,
    list_contexts,
    list_proposals,
    list_recipe_catalog,
    list_recipe_executions,
    list_sources,
    neighborhood,
    overview,
    search,
)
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


def _write_rel(world: Path, rid: str, a: str, b: str, *, basis: str = "explicit", status: str = "candidate") -> None:
    write_json(
        world / "relationships" / f"{rid}.json",
        {
            "id": rid,
            "kind": "Relationship",
            "status": status,
            "from_entity_id": a,
            "to_entity_id": b,
            "relationship_type": "related_to",
            "relationship_basis": basis,
            "evidence_ids": [],
        },
    )


def _ids(result: dict, key: str) -> set[str]:
    return {item["id"] for item in result[key]}


def test_neighborhood_one_hop_defaults_skip_co_occurrence(world: Path) -> None:
    result = neighborhood(world, "e-plex")
    assert result["focus_id"] == "e-plex"
    assert result["hops"] == 1
    assert result["truncated"] is False
    assert _ids(result, "nodes") == {"e-plex", "e-pihole", "e-proxmox", "e-nas", "e-nginx"}
    assert _ids(result, "edges") == {"r-plex-dns", "r-plex-nas", "r-plex-nginx", "r-plex-proxmox"}
    edge = next(e for e in result["edges"] if e["id"] == "r-plex-dns")
    assert {"id", "from_entity_id", "to_entity_id", "relationship_type", "relationship_basis", "status"} <= set(edge)
    focus = next(n for n in result["nodes"] if n["id"] == "e-plex")
    assert focus["distance"] == 0
    assert {"id", "kind", "status", "title"} <= set(focus)


def test_neighborhood_hops_are_clamped(world: Path) -> None:
    assert neighborhood(world, "e-plex", hops=0)["hops"] == 1
    assert neighborhood(world, "e-plex", hops=-5)["hops"] == 1
    assert neighborhood(world, "e-plex", hops=99)["hops"] == 3
    one = _ids(neighborhood(world, "e-plex", hops=1), "nodes")
    two = _ids(neighborhood(world, "e-plex", hops=2), "nodes")
    assert one < two
    assert "e-switch" in two and "e-switch" not in one


def test_neighborhood_co_occurrence_opt_in(world: Path) -> None:
    default = neighborhood(world, "e-backup")
    assert "r-backup-proxmox-co" not in _ids(default, "edges")
    opted = neighborhood(world, "e-backup", include_co_occurrence=True)
    assert "r-backup-proxmox-co" in _ids(opted, "edges")
    assert "e-proxmox" in _ids(opted, "nodes")


def test_neighborhood_inferred_toggle(world: Path) -> None:
    _write_rel(world, "r-inf", "e-plex", "e-ups", basis="inferred")
    assert "r-inf" in _ids(neighborhood(world, "e-plex"), "edges")
    assert "r-inf" not in _ids(neighborhood(world, "e-plex", include_inferred=False), "edges")


def test_neighborhood_rejected_skipped_unless_opted_in(world: Path) -> None:
    _write_rel(world, "r-rej", "e-plex", "e-ups", status="rejected")
    default = neighborhood(world, "e-plex")
    assert "r-rej" not in _ids(default, "edges")
    assert "e-ups" not in _ids(default, "nodes")
    opted = neighborhood(world, "e-plex", include_rejected=True)
    assert "r-rej" in _ids(opted, "edges")
    assert "e-ups" in _ids(opted, "nodes")


def test_neighborhood_caps_set_truncated(world: Path) -> None:
    nodes_capped = neighborhood(world, "e-plex", max_nodes=3)
    assert len(nodes_capped["nodes"]) == 3
    assert nodes_capped["truncated"] is True
    assert "e-plex" in _ids(nodes_capped, "nodes")
    assert all(
        e["from_entity_id"] in _ids(nodes_capped, "nodes") and e["to_entity_id"] in _ids(nodes_capped, "nodes")
        for e in nodes_capped["edges"]
    )
    edges_capped = neighborhood(world, "e-plex", max_edges=2)
    assert len(edges_capped["edges"]) == 2
    assert edges_capped["truncated"] is True


def test_neighborhood_is_deterministic(world: Path) -> None:
    assert neighborhood(world, "e-plex", hops=3) == neighborhood(world, "e-plex", hops=3)


def test_neighborhood_construct_proposal_focus_seeds_members(world: Path) -> None:
    write_json(
        world / "proposals" / "construct-media.json",
        {
            "id": "construct-media",
            "kind": "Proposal",
            "status": "pending",
            "proposal_type": "semantic_construct",
            "title": "Media",
            "body": {"member_entity_ids": ["e-plex", "e-ups", "e-missing"]},
        },
    )
    result = neighborhood(world, "construct-media")
    assert result["focus_id"] == "construct-media"
    nodes = _ids(result, "nodes")
    assert {"e-plex", "e-ups", "e-nas", "e-switch"} <= nodes
    assert "e-missing" not in nodes


def test_neighborhood_unknown_or_unsafe_focus_raises(world: Path) -> None:
    for bad in ("nope-123", "../world", "", "a/b"):
        with pytest.raises(FileNotFoundError):
            neighborhood(world, bad)
    with pytest.raises(FileNotFoundError):
        neighborhood(world, "r-plex-dns")  # a relationship is not a valid focus


def test_neighborhood_never_mutates_world(world: Path) -> None:
    before = _snapshot(world)
    neighborhood(world, "e-plex", hops=3, include_co_occurrence=True)
    assert _snapshot(world) == before


def _write_proposal(world: Path, pid: str, status: str, **extra: object) -> None:
    write_json(
        world / "proposals" / f"{pid}.json",
        {
            "id": pid,
            "kind": "Proposal",
            "status": status,
            "title": f"Title {pid}",
            "approach": "x",
            "evidence_ids": [],
            **extra,
        },
    )


def _write_construct(world: Path, pid: str, status: str, members: list[str]) -> None:
    _write_proposal(
        world,
        pid,
        status,
        proposal_type="semantic_construct",
        body={"label": pid.upper(), "kind": "service_group", "member_entity_ids": members, "basis": "explicit"},
    )


def test_list_proposals_sorted_with_status_filter(world: Path) -> None:
    assert list_proposals(world) == []
    _write_proposal(world, "p-b", "pending", proposal_type="domain")
    _write_proposal(world, "p-a", "accepted")
    _write_construct(world, "construct-x", "proposed", ["e-plex"])
    rows = list_proposals(world)
    assert [r["id"] for r in rows] == ["construct-x", "p-a", "p-b"]
    assert {"id", "kind", "status", "title"} <= set(rows[0])
    assert next(r for r in rows if r["id"] == "p-b")["proposal_type"] == "domain"
    assert [r["id"] for r in list_proposals(world, status="pending")] == ["p-b"]
    assert list_proposals(world, status="rejected") == []


def test_list_proposals_skips_malformed_files(world: Path) -> None:
    _write_proposal(world, "p-ok", "pending")
    (world / "proposals" / "broken.json").write_text("{not json", encoding="utf-8")
    assert [r["id"] for r in list_proposals(world)] == ["p-ok"]


def test_list_constructs_only_semantic_constructs(world: Path) -> None:
    assert list_constructs(world) == []
    _write_construct(world, "construct-b", "proposed", ["e-plex", "e-nas"])
    _write_construct(world, "construct-a", "accepted", ["e-ups"])
    _write_proposal(world, "p-other", "proposed", proposal_type="domain")
    rows = list_constructs(world)
    assert [r["id"] for r in rows] == ["construct-a", "construct-b"]
    assert rows[1]["member_count"] == 2
    assert rows[1]["label"] == "CONSTRUCT-B"
    assert [r["id"] for r in list_constructs(world, status="proposed")] == ["construct-b"]


def test_list_sources_returns_manifest_summaries(world: Path) -> None:
    rows = list_sources(world)
    assert len(rows) == 2
    assert [r["id"] for r in rows] == sorted(r["id"] for r in rows)
    assert {"id", "kind", "status", "title", "source_type", "origin"} <= set(rows[0])
    assert all(r["kind"] == "Source" for r in rows)
    empty = init_world(world.parent / "empty", name="Empty", description="x")
    assert list_sources(empty) == []


def test_list_contexts_summaries(world: Path) -> None:
    assert list_contexts(world) == []
    for cid in ("ctx-b", "ctx-a"):
        write_json(
            world / "contexts" / f"{cid}.json",
            {
                "id": cid,
                "kind": "Context",
                "status": "active",
                "title": f"Context {cid}",
                "purpose": "plan the lab",
                "created_at": "2026-01-01T00:00:00Z",
                "markdown_path": f"contexts/{cid}.md",
                "entities": [{"id": "e-plex"}] * 50,
            },
        )
    rows = list_contexts(world)
    assert [r["id"] for r in rows] == ["ctx-a", "ctx-b"]
    assert rows[0]["purpose"] == "plan the lab"
    assert rows[0]["markdown_path"] == "contexts/ctx-a.md"
    assert "entities" not in rows[0]


def test_list_recipe_executions_wraps_history(world: Path) -> None:
    assert list_recipe_executions(world) == []
    write_json(
        world / "recipes" / "executions" / "exec-1.json",
        {"execution_id": "exec-1", "recipe_id": "seed-foundation", "status": "completed"},
    )
    assert [e["execution_id"] for e in list_recipe_executions(world)] == ["exec-1"]


def test_list_recipe_catalog_is_read_only_and_complete(tmp_path: Path) -> None:
    world = init_world(tmp_path / "bare", "Bare", "bare world")
    shutil_before = _snapshot(world)
    rows = list_recipe_catalog(world)
    assert _snapshot(world) == shutil_before
    by_id = {r["id"]: r for r in rows}
    assert by_id["compile-context"]["implementation_status"] == "implemented"
    assert by_id["reconcile-claims"]["implementation_status"] == "implemented"
    assert by_id["prepare-context"]["implementation_status"] == "implemented"
    assert by_id["navigate-context"]["implementation_status"] == "implemented"
    assert [r["id"] for r in rows] == sorted(by_id)


def test_listing_helpers_never_mutate_world(world: Path) -> None:
    _write_construct(world, "construct-a", "proposed", ["e-plex"])
    rebuild_index(world)
    before = _snapshot(world)
    list_proposals(world)
    list_constructs(world)
    list_sources(world)
    list_contexts(world)
    list_recipe_executions(world)
    assert _snapshot(world) == before
