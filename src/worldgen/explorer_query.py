"""Read-only query facade for the World Explorer.

Canonical JSON files are the source of truth. When ``indexes/sqlite/world.db`` exists it is used (read-only) for
kind/status counts and for pre-filtering search candidates; record bodies always come from the canonical files.
Nothing in this module writes to the World.
"""

from __future__ import annotations

import re
import sqlite3
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import constructs as _constructs
from . import recipes as _recipes
from .utils import read_json

INDEX_RELATIVE = Path("indexes") / "sqlite" / "world.db"
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_TITLE_FIELDS = ("label", "title", "name", "display_name")


@dataclass(frozen=True)
class Overview:
    world_id: str
    name: str
    description: str
    definition: dict | None
    foundation: dict | None
    counts: dict[str, int]  # kind -> count
    proposal_status_counts: dict[str, int]
    open_questions: list[str]
    source_count: int
    index_available: bool


def _index_path(world_path: Path) -> Path | None:
    path = world_path / INDEX_RELATIVE
    return path if path.is_file() else None


def _connect_readonly(db_path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)


def _iter_record_files(world_path: Path) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Yield canonical records using the same inclusion rules as the indexer, in deterministic order."""
    for file in sorted(world_path.rglob("*.json")):
        rel = file.relative_to(world_path)
        if rel.parts[:2] in (("indexes", "sqlite"), ("sources", "raw")):
            continue
        if rel.parts[:1] == ("context_registry",) or rel.parts[:1] == ("navigation",):
            continue
        try:
            record = read_json(file)
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and "id" in record and "kind" in record:
            yield file, record


def _read_world(world_path: Path) -> dict[str, Any]:
    world_file = world_path / "world.json"
    if not world_file.is_file():
        raise FileNotFoundError(f"not a World: {world_path}")
    return read_json(world_file)


def _index_rows(world_path: Path) -> list[tuple[str, str, str]] | None:
    """Return (id, kind, status) rows from the index, or None when the index is absent/unreadable."""
    db_path = _index_path(world_path)
    if db_path is None:
        return None
    try:
        conn = _connect_readonly(db_path)
        try:
            return [(r[0], r[1], r[2]) for r in conn.execute("SELECT id, kind, status FROM records")]
        finally:
            conn.close()
    except sqlite3.Error:
        return None


def _kind_status_pairs(world_path: Path) -> tuple[list[tuple[str, str]], bool]:
    rows = _index_rows(world_path)
    if rows is not None:
        return [(kind, status) for _, kind, status in rows], True
    return [(r["kind"], r.get("status", "unknown")) for _, r in _iter_record_files(world_path)], False


def overview(world_path: Path) -> Overview:
    world = _read_world(world_path)
    pairs, index_available = _kind_status_pairs(world_path)
    counts = Counter(kind for kind, _ in pairs if kind != "World")
    proposal_status = Counter(status for kind, status in pairs if kind == "Proposal")
    definition = world.get("definition") if isinstance(world.get("definition"), dict) else None
    foundation = world.get("foundation") if isinstance(world.get("foundation"), dict) else None
    questions: list[str] = []
    for source in (definition, foundation):
        raw = (source or {}).get("open_questions")
        if isinstance(raw, list):
            questions.extend(q for q in raw if isinstance(q, str) and q not in questions)
    return Overview(
        world_id=str(world.get("id", "")),
        name=str(world.get("name", "")),
        description=str(world.get("description", "")),
        definition=definition,
        foundation=foundation,
        counts=dict(sorted(counts.items())),
        proposal_status_counts=dict(sorted(proposal_status.items())),
        open_questions=questions,
        source_count=counts.get("Source", 0),
        index_available=index_available,
    )


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def _title(record: dict[str, Any]) -> str:
    for field in _TITLE_FIELDS:
        if isinstance(record.get(field), str) and record[field]:
            return record[field]
    if record.get("predicate") and record.get("object_text"):
        return f"{record['predicate']}: {record['object_text']}"
    return str(record["id"])


def _summary(record: dict[str, Any]) -> dict[str, Any]:
    summary = {
        "id": record["id"],
        "kind": record["kind"],
        "status": record.get("status", "unknown"),
        "title": _title(record),
    }
    if "label" in record:
        summary["label"] = record["label"]
    return summary


def search(
    world_path: Path,
    q: str,
    *,
    kinds: list[str] | None = None,
    status: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Case-insensitive substring search over every string field of canonical records.

    Results are ordered by (kind, id). An empty query matches everything (subject to filters).
    """
    needle = q.strip().lower()
    kind_filter = set(kinds) if kinds else None
    allowed_ids: set[str] | None = None
    rows = _index_rows(world_path)
    if rows is not None:
        allowed_ids = {
            rid
            for rid, kind, row_status in rows
            if (kind_filter is None or kind in kind_filter) and (status is None or row_status == status)
        }
    matches: list[dict[str, Any]] = []
    for _, record in _iter_record_files(world_path):
        if record["kind"] == "World":
            continue
        if allowed_ids is not None and record["id"] not in allowed_ids:
            continue
        if kind_filter is not None and record["kind"] not in kind_filter:
            continue
        if status is not None and record.get("status", "unknown") != status:
            continue
        if needle and not any(needle in text.lower() for text in _strings(record)):
            continue
        matches.append(_summary(record))
    matches.sort(key=lambda m: (m["kind"], m["id"]))
    return matches[: max(limit, 0)]


def get_record(world_path: Path, record_id: str) -> dict:
    """Return the canonical record whose file is ``<record_id>.json``; raises FileNotFoundError otherwise."""
    if not isinstance(record_id, str) or not _SAFE_ID.match(record_id) or ".." in record_id:
        raise FileNotFoundError(record_id)
    target = f"{record_id}.json"
    for file in sorted(world_path.rglob(target)):
        rel = file.relative_to(world_path)
        if rel.parts[:2] in (("indexes", "sqlite"), ("sources", "raw")) or not file.is_file():
            continue
        try:
            record = read_json(file)
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and record.get("id") == record_id and "kind" in record:
            return record
    raise FileNotFoundError(record_id)


MAX_HOPS = 3


def _is_edge_allowed(
    rel: dict[str, Any], *, include_co_occurrence: bool, include_inferred: bool, include_rejected: bool
) -> bool:
    basis = rel.get("relationship_basis", "co_occurrence")
    if basis == "co_occurrence" and not include_co_occurrence:
        return False
    if basis == "inferred" and not include_inferred:
        return False
    return include_rejected or rel.get("status") != "rejected"


def _edge_summary(rel: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": rel["id"],
        "from_entity_id": rel["from_entity_id"],
        "to_entity_id": rel["to_entity_id"],
        "relationship_type": rel.get("relationship_type", ""),
        "relationship_basis": rel.get("relationship_basis", "co_occurrence"),
        "status": rel.get("status", "unknown"),
    }


def neighborhood(
    world_path: Path,
    focus_id: str,
    *,
    hops: int = 1,
    include_co_occurrence: bool = False,
    include_inferred: bool = True,
    include_rejected: bool = False,
    max_nodes: int = 80,
    max_edges: int = 160,
) -> dict:
    """Bounded breadth-first neighborhood of an Entity (or of a construct proposal's member entities).

    ``hops`` is clamped to 1..3. Co-occurrence edges and rejected records are skipped unless opted in. Nodes are
    entities only; edges are the filtered relationships whose endpoints are both included. ``truncated`` is True
    whenever ``max_nodes`` or ``max_edges`` dropped something. Output ordering is deterministic. Raises
    FileNotFoundError when ``focus_id`` is not an Entity or a proposal with ``body.member_entity_ids``.
    """
    hops = max(1, min(MAX_HOPS, int(hops)))
    max_nodes = max(1, int(max_nodes))
    max_edges = max(0, int(max_edges))
    focus = get_record(world_path, focus_id)

    entities: dict[str, dict[str, Any]] = {}
    relationships: list[dict[str, Any]] = []
    for _, record in _iter_record_files(world_path):
        if record["kind"] == "Entity":
            entities[record["id"]] = record
        elif (
            record["kind"] == "Relationship"
            and isinstance(record.get("from_entity_id"), str)
            and isinstance(record.get("to_entity_id"), str)
            and _is_edge_allowed(
                record,
                include_co_occurrence=include_co_occurrence,
                include_inferred=include_inferred,
                include_rejected=include_rejected,
            )
        ):
            relationships.append(record)
    relationships.sort(key=lambda r: r["id"])

    if focus["kind"] == "Entity":
        seeds = [focus["id"]]
    else:
        body = focus.get("body") if isinstance(focus.get("body"), dict) else {}
        members = body.get("member_entity_ids") if focus["kind"] == "Proposal" else None
        if not isinstance(members, list):
            raise FileNotFoundError(focus_id)
        seeds = sorted({m for m in members if isinstance(m, str) and m in entities})

    def _visible(entity_id: str) -> bool:
        entity = entities.get(entity_id)
        return entity is not None and (include_rejected or entity.get("status") != "rejected")

    adjacency: dict[str, list[str]] = {}
    for rel in relationships:
        a, b = rel["from_entity_id"], rel["to_entity_id"]
        adjacency.setdefault(a, []).append(b)
        adjacency.setdefault(b, []).append(a)

    distance: dict[str, int] = {}
    truncated = False
    for seed in seeds:
        if len(distance) >= max_nodes:
            truncated = True
            break
        distance[seed] = 0
    frontier = list(distance)
    for depth in range(1, hops + 1):
        discovered: set[str] = set()
        for entity_id in frontier:
            discovered.update(n for n in adjacency.get(entity_id, []) if n not in distance and _visible(n))
        next_frontier: list[str] = []
        for entity_id in sorted(discovered):
            if len(distance) >= max_nodes:
                truncated = True
                break
            distance[entity_id] = depth
            next_frontier.append(entity_id)
        frontier = next_frontier
        if not frontier:
            break

    edges = [
        _edge_summary(r) for r in relationships if r["from_entity_id"] in distance and r["to_entity_id"] in distance
    ]
    if len(edges) > max_edges:
        edges = edges[:max_edges]
        truncated = True
    nodes = [{**_summary(entities[eid]), "distance": dist} for eid, dist in distance.items()]
    nodes.sort(key=lambda n: (n["distance"], n["id"]))
    return {"focus_id": focus_id, "hops": hops, "nodes": nodes, "edges": edges, "truncated": truncated}


def _read_dir(directory: Path) -> Iterator[dict[str, Any]]:
    """Yield dict records from ``directory/*.json`` in sorted filename order, skipping unreadable files."""
    for file in sorted(directory.glob("*.json")):
        try:
            record = read_json(file)
        except (OSError, ValueError):
            continue
        if isinstance(record, dict) and "id" in record:
            yield record


def list_proposals(world_path: Path, *, status: str | None = None) -> list[dict]:
    """Summaries of every proposal (including construct proposals), sorted by id, optionally status-filtered."""
    rows = []
    for record in _read_dir(world_path / "proposals"):
        summary = {
            "id": record["id"],
            "kind": record.get("kind", "Proposal"),
            "status": record.get("status", "unknown"),
            "title": _title(record),
        }
        if isinstance(record.get("proposal_type"), str):
            summary["proposal_type"] = record["proposal_type"]
        if status is None or summary["status"] == status:
            rows.append(summary)
    rows.sort(key=lambda r: r["id"])
    return rows


def list_constructs(world_path: Path, *, status: str | None = None) -> list[dict]:
    """Semantic-construct summaries (delegates to ``constructs.list_constructs``; read-only)."""
    return _constructs.list_constructs(world_path, status)


def list_sources(world_path: Path) -> list[dict]:
    """Source manifest summaries from ``sources/manifests``, sorted by id."""
    rows = []
    for record in _read_dir(world_path / "sources" / "manifests"):
        summary = _summary({**record, "kind": record.get("kind", "Source")})
        for field in ("source_type", "origin", "content_hash", "created_at"):
            if field in record:
                summary[field] = record[field]
        rows.append(summary)
    rows.sort(key=lambda r: r["id"])
    return rows


def list_contexts(world_path: Path) -> list[dict]:
    """Compiled Context summaries from ``contexts/*.json`` (no expanded bodies), sorted by id."""
    rows = []
    for record in _read_dir(world_path / "contexts"):
        summary = _summary({**record, "kind": record.get("kind", "Context")})
        for field in ("purpose", "created_at", "markdown_path"):
            if field in record:
                summary[field] = record[field]
        rows.append(summary)
    rows.sort(key=lambda r: r["id"])
    return rows


def list_recipe_executions(world_path: Path) -> list[dict]:
    """Recipe execution history records (thin wrap of ``recipes.list_execution_history``; read-only)."""
    return _recipes.list_execution_history(world_path)


def list_recipe_catalog(world_path: Path) -> list[dict]:
    """Recipe catalog definitions keyed like ``recipes.recipe_catalog_by_id`` but without writing to the World.

    ``recipe_catalog_by_id`` seeds missing definition files, which a GET must not do. This reads on-disk
    definitions when present and falls back to the built-in catalog, mirroring ``ensure_recipe_catalog`` promotion
    (a built-in ``implemented`` recipe wins over an on-disk ``planned`` one). Sorted by id.
    """
    catalog = {d["id"]: d for d in _recipes.initial_recipe_catalog()}
    definitions_dir = world_path / "recipes" / "definitions"
    if definitions_dir.is_dir():
        for path in sorted(definitions_dir.glob("*.json")):
            try:
                definition = read_json(path)
            except (OSError, ValueError):
                continue
            rid = definition.get("id") if isinstance(definition, dict) else None
            if not isinstance(rid, str):
                continue
            builtin = catalog.get(rid)
            if (
                builtin is not None
                and builtin.get("implementation_status") == "implemented"
                and definition.get("implementation_status") == "planned"
            ):
                continue
            catalog[rid] = definition
    return [catalog[key] for key in sorted(catalog)]
