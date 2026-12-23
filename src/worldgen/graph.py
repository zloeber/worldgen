"""Logical graph projection over canonical World records.

The graph is derived, never canonical: every node and edge traces back to a
record id on disk. Two backends exist behind one protocol:

- ``FilesystemGraph``: builds adjacency in memory from the catalog (the
  historical behavior of ``navigation.engine._adjacency``).
- ``SqliteGraph``: reads the ``edges`` table built by ``indexer.rebuild_index``.

Backends must return identical edge dicts for the same World so traversal
behavior never depends on which backend is in use.
"""

from __future__ import annotations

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


def open_graph(world_path: Path, catalog: Any, *, backend: str = "filesystem") -> GraphBackend:
    """Open a graph backend for a World.

    ``backend="filesystem"`` (default) builds adjacency from the catalog.
    ``backend="sqlite"`` reads the rebuilt index; falls back to filesystem
    when the index has not been built.
    """
    if backend == "sqlite":
        try:
            return SqliteGraph(world_path)
        except (FileNotFoundError, sqlite3.Error):
            pass
    return FilesystemGraph(catalog)
