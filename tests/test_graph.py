"""Graph abstraction: filesystem and sqlite backends over canonical records."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from home_infra import build_home_infra_world
from worldgen.graph import FilesystemGraph, GraphEdge, SqliteGraph, open_graph
from worldgen.indexer import rebuild_index
from worldgen.navigation.catalog import load_catalog
from worldgen.navigation.engine import traverse


def _edge_set(adjacency: dict[str, list[dict]]) -> set[tuple]:
    edges = set()
    for node, items in adjacency.items():
        for edge in items:
            edges.add(
                (
                    node,
                    edge["relationship_id"],
                    edge["relationship_type"],
                    edge["basis"],
                    edge["status"],
                    tuple(sorted(edge["evidence_ids"])),
                    edge["other"],
                    edge["followed"],
                )
            )
    return edges


def test_filesystem_graph_matches_legacy_adjacency(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "world")
    catalog = load_catalog(world)
    graph = FilesystemGraph(catalog)
    adjacency = graph.adjacency()
    assert adjacency, "fixture world must have relationships"
    # Every edge is incident to two entity nodes and carries provenance.
    entities = set(catalog.of_kind("Entity"))
    for node, edges in adjacency.items():
        assert node in entities
        for edge in edges:
            assert edge["other"] in entities
            assert edge["relationship_id"].startswith("r-")
            assert edge["followed"] in {"forward", "reverse"}
    # Symmetric: for every edge a->b there is an edge b->a with the same
    # relationship_id and opposite followed direction.
    for node, edges in adjacency.items():
        for edge in edges:
            reverse = [
                item
                for item in adjacency.get(edge["other"], [])
                if item["relationship_id"] == edge["relationship_id"] and item["followed"] != edge["followed"]
            ]
            assert reverse, f"no reverse edge for {node} -> {edge['other']} via {edge['relationship_id']}"


def test_edges_for_single_entity(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "world")
    catalog = load_catalog(world)
    graph = FilesystemGraph(catalog)
    edges = graph.edges_for("e-nas")
    assert edges
    assert all(edge["other"] != "e-nas" for edge in edges)


def test_sqlite_graph_matches_filesystem_graph(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "world")
    rebuild_index(world)
    catalog = load_catalog(world)
    fs = FilesystemGraph(catalog).adjacency()
    sq = SqliteGraph(world).adjacency()
    assert _edge_set(fs) == _edge_set(sq), "backends must produce identical edge sets"


def test_sqlite_edges_table_content(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "world")
    rebuild_index(world)
    conn = sqlite3.connect(world / "indexes" / "sqlite" / "world.db")
    try:
        rows = conn.execute(
            "SELECT relationship_id, direction, from_entity_id, to_entity_id FROM edges ORDER BY relationship_id, direction"
        ).fetchall()
    finally:
        conn.close()
    assert rows
    ids = {row[0] for row in rows}
    # Both directions materialized per relationship.
    for relationship_id in ids:
        directions = {row[1] for row in rows if row[0] == relationship_id}
        assert directions == {"forward", "reverse"}


def test_sqlite_graph_skips_inactive_and_non_entity_edges(tmp_path: Path) -> None:
    from worldgen.utils import write_json

    world = build_home_infra_world(tmp_path / "world")
    record = {
        "id": "r-superseded",
        "kind": "Relationship",
        "contract_version": "1.0.0",
        "status": "superseded",
        "from_entity_id": "e-nas",
        "to_entity_id": "e-router",
        "relationship_type": "depends_on",
        "relationship_basis": "explicit",
        "evidence_ids": [],
        "created_at": "2026-01-01T00:00:00Z",
    }
    write_json(world / "relationships" / "r-superseded.json", record)
    selfloop = {**record, "id": "r-self", "status": "candidate", "to_entity_id": "e-nas"}
    write_json(world / "relationships" / "r-self.json", selfloop)
    dangling = {**record, "id": "r-dangling", "status": "candidate", "to_entity_id": "e-ghost"}
    write_json(world / "relationships" / "r-dangling.json", dangling)
    rebuild_index(world)
    conn = sqlite3.connect(world / "indexes" / "sqlite" / "world.db")
    try:
        ids = {row[0] for row in conn.execute("SELECT relationship_id FROM edges")}
    finally:
        conn.close()
    assert "r-superseded" not in ids
    assert "r-self" not in ids
    assert "r-dangling" not in ids


def test_open_graph_falls_back_when_index_missing(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "world")
    catalog = load_catalog(world)
    graph = open_graph(world, catalog, backend="sqlite")
    assert isinstance(graph, FilesystemGraph)
    rebuild_index(world)
    graph = open_graph(world, catalog, backend="sqlite")
    assert isinstance(graph, SqliteGraph)


def test_traverse_results_identical_across_backends(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "world")
    rebuild_index(world)
    catalog = load_catalog(world)
    fs = traverse(world, "entity/e-router", depth=3, catalog=catalog, graph=FilesystemGraph(catalog))
    sq = traverse(world, "entity/e-router", depth=3, catalog=catalog, graph=SqliteGraph(world))
    assert fs["path"] == sq["path"]
    assert fs["visited"] == sq["visited"]
    assert fs["excluded"] == sq["excluded"]


def test_graph_edge_dataclass_roundtrip() -> None:
    edge = GraphEdge(
        relationship_id="r-1",
        relationship_type="depends_on",
        basis="explicit",
        status="candidate",
        evidence_ids=["ev-1"],
        other="e-2",
        followed="forward",
    )
    assert edge.as_dict()["evidence_ids"] == ["ev-1"]
    assert edge.as_dict() is not edge.as_dict()


# --- LadybugDB backend (G6) -------------------------------------------------


def test_ladybug_graph_matches_filesystem_graph(tmp_path: Path) -> None:
    pytest.importorskip("ladybug")
    from worldgen.graph import LadybugGraph

    world = build_home_infra_world(tmp_path / "world")
    catalog = load_catalog(world)
    fs = FilesystemGraph(catalog).adjacency()
    lb = LadybugGraph(world, catalog)
    assert _edge_set(fs) == _edge_set(lb.adjacency()), "backends must produce identical edge sets"


def test_ladybug_graph_materializes_database_file(tmp_path: Path) -> None:
    pytest.importorskip("ladybug")
    from worldgen.graph import LadybugGraph

    world = build_home_infra_world(tmp_path / "world")
    catalog = load_catalog(world)
    graph = LadybugGraph(world, catalog)
    db_file = world / "indexes" / "ladybug" / "world.lbug"
    assert db_file.exists(), "Ladybug database file must be materialized under indexes/ladybug/"
    assert db_file.stat().st_size > 0
    graph.close()


def test_ladybug_graph_rebuild_is_deterministic(tmp_path: Path) -> None:
    pytest.importorskip("ladybug")
    import shutil

    from worldgen.graph import LadybugGraph

    world = build_home_infra_world(tmp_path / "world")
    catalog = load_catalog(world)
    first = LadybugGraph(world, catalog).adjacency()
    # Wipe the derived database and re-materialize: identical edge set.
    shutil.rmtree(world / "indexes" / "ladybug")
    second = LadybugGraph(world, catalog).adjacency()
    assert _edge_set(first) == _edge_set(second)


def test_ladybug_graph_skips_inactive_and_non_entity_edges(tmp_path: Path) -> None:
    pytest.importorskip("ladybug")
    from worldgen.graph import LadybugGraph
    from worldgen.utils import write_json

    world = build_home_infra_world(tmp_path / "world")
    record = {
        "id": "r-superseded",
        "kind": "Relationship",
        "contract_version": "1.0.0",
        "status": "superseded",
        "from_entity_id": "e-nas",
        "to_entity_id": "e-router",
        "relationship_type": "depends_on",
        "relationship_basis": "explicit",
        "evidence_ids": [],
        "created_at": "2026-01-01T00:00:00Z",
    }
    write_json(world / "relationships" / "r-superseded.json", record)
    selfloop = {**record, "id": "r-self", "status": "candidate", "to_entity_id": "e-nas"}
    write_json(world / "relationships" / "r-self.json", selfloop)
    dangling = {**record, "id": "r-dangling", "status": "candidate", "to_entity_id": "e-ghost"}
    write_json(world / "relationships" / "r-dangling.json", dangling)
    catalog = load_catalog(world)
    graph = LadybugGraph(world, catalog)
    all_ids = {edge["relationship_id"] for items in graph.adjacency().values() for edge in items}
    assert "r-superseded" not in all_ids
    assert "r-self" not in all_ids
    assert "r-dangling" not in all_ids


def test_open_graph_ladybug_backend(tmp_path: Path) -> None:
    pytest.importorskip("ladybug")
    from worldgen.graph import LadybugGraph

    world = build_home_infra_world(tmp_path / "world")
    catalog = load_catalog(world)
    graph = open_graph(world, catalog, backend="ladybug")
    assert isinstance(graph, LadybugGraph)


def test_traverse_results_identical_with_ladybug_backend(tmp_path: Path) -> None:
    pytest.importorskip("ladybug")
    from worldgen.graph import LadybugGraph

    world = build_home_infra_world(tmp_path / "world")
    catalog = load_catalog(world)
    fs = traverse(world, "entity/e-router", depth=3, catalog=catalog, graph=FilesystemGraph(catalog))
    lb = traverse(world, "entity/e-router", depth=3, catalog=catalog, graph=LadybugGraph(world, catalog))
    assert fs["path"] == lb["path"]
    assert fs["visited"] == lb["visited"]
    assert fs["excluded"] == lb["excluded"]
