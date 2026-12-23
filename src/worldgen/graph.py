"""Logical graph projection over canonical World records.

The graph is derived, never canonical: every node and edge traces back to a
record id on disk. Three backends exist behind one protocol:

- ``FilesystemGraph``: builds adjacency in memory from the catalog (the
  historical behavior of ``navigation.engine._adjacency``).
- ``SqliteGraph``: reads the ``edges`` table built by ``indexer.rebuild_index``.
- ``LadybugGraph``: materializes the World into an embedded LadybugDB
  (optional ``ladybug`` extra) and answers traversal queries with openCypher.

Backends must return identical edge dicts for the same World so traversal
behavior never depends on which backend is in use.
"""

from __future__ import annotations

import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

INACTIVE_RELATIONSHIP_STATUSES = frozenset({"superseded", "archived"})


@dataclass(frozen=True, slots=True)
class GraphEdge:
    """One directed traversal edge. ``other`` is the node reached; ``followed``
    records whether the edge was walked forward or reversed relative to the
    Relationship record's from/to direction."""

    relationship_id: str
    relationship_type: str | None
    basis: str | None
    status: str | None
    evidence_ids: list[str]
    other: str
    followed: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "relationship_id": self.relationship_id,
            "relationship_type": self.relationship_type,
            "basis": self.basis,
            "status": self.status,
            "evidence_ids": list(self.evidence_ids),
            "other": self.other,
            "followed": self.followed,
        }


class GraphBackend(Protocol):
    """Minimal traversal surface. Implementations are read-only projections."""

    def adjacency(self) -> dict[str, list[dict[str, Any]]]:
        """Return adjacency as ``{entity_id: [edge_dict, ...]}``."""

    def edges_for(self, entity_id: str) -> list[dict[str, Any]]:
        """Edges incident to one entity (both directions)."""


def _relationship_edges(
    record: dict[str, Any], entities: set[str], evidence: set[str]
) -> tuple[GraphEdge, GraphEdge] | None:
    if record.get("status") in INACTIVE_RELATIONSHIP_STATUSES:
        return None
    start, end = record.get("from_entity_id"), record.get("to_entity_id")
    if start not in entities or end not in entities or start == end:
        return None
    evidence_ids = [item for item in record.get("evidence_ids") or [] if item in evidence]
    base = {
        "relationship_id": record["id"],
        "relationship_type": record.get("relationship_type"),
        "basis": record.get("relationship_basis"),
        "status": record.get("status"),
        "evidence_ids": evidence_ids,
    }
    return GraphEdge(**base, other=end, followed="forward"), GraphEdge(**base, other=start, followed="reverse")


class FilesystemGraph:
    """Adjacency built in memory from catalog Relationship records."""

    def __init__(self, catalog: Any) -> None:
        self._catalog = catalog
        entities = set(catalog.of_kind("Entity"))
        evidence = set(catalog.of_kind("Evidence"))
        graph: dict[str, list[dict[str, Any]]] = {}
        for record in sorted(catalog.of_kind("Relationship").values(), key=lambda item: item["id"]):
            pair = _relationship_edges(record, entities, evidence)
            if pair is None:
                continue
            forward, reverse = pair
            # Key by the endpoint expanded from: forward edges live under the
            # record's from_entity_id, reverse edges under to_entity_id.
            graph.setdefault(record["from_entity_id"], []).append(forward.as_dict())
            graph.setdefault(record["to_entity_id"], []).append(reverse.as_dict())
        self._graph = graph

    def adjacency(self) -> dict[str, list[dict[str, Any]]]:
        return self._graph

    def edges_for(self, entity_id: str) -> list[dict[str, Any]]:
        return list(self._graph.get(entity_id, []))


class SqliteGraph:
    """Adjacency read from the ``edges`` table in ``indexes/sqlite/world.db``.

    The table is rebuilt deterministically by ``indexer.rebuild_index``; if it
    is missing or stale, callers should fall back to ``FilesystemGraph``.
    """

    def __init__(self, world_path: Path) -> None:
        db_path = Path(world_path) / "indexes" / "sqlite" / "world.db"
        if not db_path.is_file():
            raise FileNotFoundError(f"no graph index at {db_path}; run worldgen index first")
        self._conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        graph: dict[str, list[dict[str, Any]]] = {}
        for row in self._conn.execute(
            """
            SELECT relationship_id, from_entity_id, to_entity_id, relationship_type,
                   basis, status, evidence_ids_json, direction
            FROM edges ORDER BY relationship_id, direction
            """
        ):
            (
                relationship_id,
                from_id,
                to_id,
                relationship_type,
                basis,
                status,
                evidence_json,
                direction,
            ) = row
            import json

            # Rows store the expansion endpoint in from_entity_id and the
            # reached node in to_entity_id, for both directions (reverse rows
            # swap the record's original from/to). So adjacency is simply
            # {from_entity_id: [edges to to_entity_id]}.
            key = from_id
            graph.setdefault(key, []).append(
                {
                    "relationship_id": relationship_id,
                    "relationship_type": relationship_type,
                    "basis": basis,
                    "status": status,
                    "evidence_ids": json.loads(evidence_json),
                    "other": to_id,
                    "followed": direction,
                }
            )
        self._graph = graph

    def adjacency(self) -> dict[str, list[dict[str, Any]]]:
        return self._graph

    def edges_for(self, entity_id: str) -> list[dict[str, Any]]:
        return list(self._graph.get(entity_id, []))

    def close(self) -> None:
        self._conn.close()


class LadybugGraph:
    """Adjacency served from an embedded LadybugDB property graph (milestone G6).

    The World package is materialized into a Ladybug database file under
    ``indexes/ladybug/`` (rebuildable from the filesystem at any time by
    deleting the directory and re-instantiating). Requires the optional
    ``ladybug`` extra; raises ``ImportError`` with install guidance when
    absent. Edge semantics mirror ``FilesystemGraph`` exactly: Relationship
    records with ``superseded``/``archived`` status are dropped, endpoints
    must both be Entity records and differ, and evidence ids are filtered to
    records that exist in the World.
    """

    def __init__(self, world_path: Path, catalog: Any, *, db_dir: Path | None = None) -> None:
        try:
            import ladybug
        except ImportError as exc:  # pragma: no cover - depends on environment
            raise ImportError(
                "LadybugGraph requires the optional 'ladybug' extra: "
                "uv pip install 'worldgen[graph]' (PyPI package: ladybug)"
            ) from exc

        self._ladybug = ladybug
        world_path = Path(world_path)
        db_dir = Path(db_dir) if db_dir is not None else world_path / "indexes" / "ladybug"
        # The Ladybug database is a derived projection: filesystem records are
        # canonical. Wipe any previous materialization so re-instantiation is
        # idempotent (and never collides on primary keys).
        if db_dir.exists():
            shutil.rmtree(db_dir)
        db_dir.mkdir(parents=True, exist_ok=True)
        self._db_path = db_dir / "world.lbug"
        self._db = ladybug.Database(str(self._db_path))
        self._conn = ladybug.Connection(self._db)
        self._build_schema()
        self._load(catalog)
        self._graph = self._query_adjacency()

    # -- schema / load -----------------------------------------------------

    def _build_schema(self) -> None:
        existing = self._conn.execute("MATCH (n) RETURN count(n) AS c").get_all()
        # Fresh database: create tables. Existing: skip (idempotent rebuild
        # deletes the directory instead of mutating in place).
        if not existing or existing[0][0] == 0:
            self._conn.execute("CREATE NODE TABLE Entity(id STRING, label STRING, PRIMARY KEY(id))")
            self._conn.execute(
                "CREATE REL TABLE relates("
                "FROM Entity TO Entity, "
                "relationship_id STRING, "
                "relationship_type STRING, "
                "basis STRING, "
                "status STRING, "
                "evidence_ids STRING[], "
                "followed STRING)"
            )

    def _load(self, catalog: Any) -> None:
        entities = set(catalog.of_kind("Entity"))
        evidence = set(catalog.of_kind("Evidence"))
        # Nodes first (relates requires both endpoints to exist).
        for entity_id in sorted(entities):
            label = str(catalog.of_kind("Entity")[entity_id].get("label") or entity_id)
            self._conn.execute(
                "CREATE (:Entity {id: $id, label: $label})",
                {"id": entity_id, "label": label},
            )
        for record in sorted(catalog.of_kind("Relationship").values(), key=lambda item: item["id"]):
            pair = _relationship_edges(record, entities, evidence)
            if pair is None:
                continue
            forward, reverse = pair
            for edge, start_id in ((forward, record["from_entity_id"]), (reverse, record["to_entity_id"])):
                # Ladybug's parser only accepts single-pattern MATCH with
                # parameters, so chain two MATCHes: the start node by param,
                # the endpoint by literal id (worldgen ids are safe:
                # hex-suffixed record ids, no quotes). Edge props stay params.
                self._conn.execute(
                    "MATCH (a:Entity {id: $start}) WITH a "
                    f"MATCH (b:Entity) WHERE b.id = '{edge.other}' "
                    "CREATE (a)-[:relates {"
                    "relationship_id: $rid, relationship_type: $rtype, basis: $basis, "
                    "status: $status, evidence_ids: $evidence, followed: $followed}]->(b)",
                    {
                        "start": start_id,
                        "rid": edge.relationship_id,
                        "rtype": edge.relationship_type,
                        "basis": edge.basis,
                        "status": edge.status,
                        "evidence": edge.evidence_ids,
                        "followed": edge.followed,
                    },
                )

    def _query_adjacency(self) -> dict[str, list[dict[str, Any]]]:
        rows = self._conn.execute(
            """
            MATCH (a:Entity)-[r:relates]->(b:Entity)
            RETURN a.id AS src, r.relationship_id AS rid, r.relationship_type AS rtype,
                   r.basis AS basis, r.status AS status, r.evidence_ids AS evidence,
                   b.id AS dst, r.followed AS followed
            """
        ).get_all()
        graph: dict[str, list[dict[str, Any]]] = {}
        for src, rid, rtype, basis, status, evidence, dst, followed in rows:
            graph.setdefault(src, []).append(
                {
                    "relationship_id": rid,
                    "relationship_type": rtype,
                    "basis": basis,
                    "status": status,
                    "evidence_ids": list(evidence or []),
                    "other": dst,
                    "followed": followed,
                }
            )
        # Deterministic order inside each node's list, matching FilesystemGraph
        # (which appends in relationship-id order).
        for items in graph.values():
            items.sort(key=lambda edge: (edge["relationship_id"], edge["followed"]))
        return graph

    # -- GraphBackend protocol ---------------------------------------------

    def adjacency(self) -> dict[str, list[dict[str, Any]]]:
        return self._graph

    def edges_for(self, entity_id: str) -> list[dict[str, Any]]:
        return list(self._graph.get(entity_id, []))

    def close(self) -> None:
        try:
            self._conn.close()
            self._db.close()
        except Exception:  # pragma: no cover - best-effort cleanup
            pass


def open_graph(world_path: Path, catalog: Any, *, backend: str = "filesystem") -> GraphBackend:
    """Open a graph backend for a World.

    ``backend="filesystem"`` (default) builds adjacency from the catalog.
    ``backend="sqlite"`` reads the rebuilt index; falls back to filesystem
    when the index has not been built. ``backend="ladybug"`` materializes the
    World into an embedded LadybugDB (requires the ``ladybug`` extra).
    """
    if backend == "sqlite":
        try:
            return SqliteGraph(world_path)
        except (FileNotFoundError, sqlite3.Error):
            pass
    if backend == "ladybug":
        return LadybugGraph(world_path, catalog)
    return FilesystemGraph(catalog)
