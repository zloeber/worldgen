"""In-memory view of one World for navigation.

The catalog is rebuilt from canonical files on each operation. It is not stored
and it is not a second source of truth.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..utils import normalize_text, read_json

INACTIVE = frozenset({"rejected", "superseded", "archived"})
KIND_FOLDERS = {
    "Entity": "entities",
    "Relationship": "relationships",
    "Assertion": "assertions",
    "Evidence": "evidence",
    "Observation": "observations",
    "Context": "contexts",
    "Proposal": "proposals",
    "Story": "stories",
    "Passage": "stories/passages",
    "Playthrough": "stories/playthroughs",
    "Participant": "participants",
    "Knowledge": "knowledge",
    "Goal": "goals",
}


def digest_record(record: dict[str, Any]) -> str:
    blob = json.dumps(record, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def _load_folder(world_path: Path, folder: str) -> list[dict[str, Any]]:
    directory = world_path / folder
    if not directory.is_dir():
        return []
    records = []
    for path in sorted(directory.glob("*.json")):
        record = read_json(path)
        if isinstance(record, dict) and isinstance(record.get("id"), str):
            records.append(record)
    return records


@dataclass
class Catalog:
    world_path: Path
    world: dict[str, Any]
    records: dict[str, dict[str, Any]]
    digests: dict[str, str]
    by_kind: dict[str, dict[str, dict[str, Any]]] = field(default_factory=dict)

    @property
    def world_id(self) -> str:
        return str(self.world["id"])

    def active(self, record: dict[str, Any]) -> bool:
        return record.get("status") not in INACTIVE

    def of_kind(self, kind: str) -> dict[str, dict[str, Any]]:
        return self.by_kind.get(kind, {})

    def constructs(self, *, accepted_only: bool = False) -> list[dict[str, Any]]:
        found = []
        for record in self.of_kind("Proposal").values():
            if record.get("proposal_type") != "semantic_construct":
                continue
            if not isinstance(record.get("body"), dict):
                continue
            if accepted_only and record.get("status") != "accepted":
                continue
            if record.get("status") in INACTIVE:
                continue
            found.append(record)
        return sorted(found, key=lambda item: item["id"])

    def construct_members(self, record: dict[str, Any]) -> list[str]:
        body = record.get("body") if isinstance(record.get("body"), dict) else {}
        members = body.get("member_entity_ids") if isinstance(body, dict) else []
        if not isinstance(members, list):
            return []
        return sorted({m for m in members if isinstance(m, str) and m in self.of_kind("Entity")})

    def constructs_for_entity(self, entity_id: str) -> list[dict[str, Any]]:
        return [c for c in self.constructs() if entity_id in self.construct_members(c)]

    def fingerprint(self) -> str:
        payload = [{"id": record_id, "sha256": self.digests[record_id]} for record_id in sorted(self.digests)]
        blob = json.dumps(payload, separators=(",", ":"))
        return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def load_catalog(world_path: Path) -> Catalog:
    world_path = Path(world_path)
    world_file = world_path / "world.json"
    if not world_file.is_file():
        raise FileNotFoundError(f"not a World: {world_path}")
    world = read_json(world_file)
    if world.get("kind") != "World" or not isinstance(world.get("id"), str):
        raise ValueError(f"not a World: {world_path}")
    records: dict[str, dict[str, Any]] = {world["id"]: world}
    for kind, folder in KIND_FOLDERS.items():
        for record in _load_folder(world_path, folder):
            if record.get("kind") != kind:
                continue
            records[record["id"]] = record
    for record in _load_folder(world_path / "sources", "manifests"):
        if record.get("kind") == "Source":
            records[record["id"]] = record
    digests = {record_id: digest_record(record) for record_id, record in records.items()}
    by_kind: dict[str, dict[str, dict[str, Any]]] = {}
    for record in records.values():
        by_kind.setdefault(str(record.get("kind")), {})[record["id"]] = record
    return Catalog(world_path=world_path, world=world, records=records, digests=digests, by_kind=by_kind)


def load_registry(world_path: Path) -> list[dict[str, Any]]:
    directory = Path(world_path) / "context_registry"
    if not directory.is_dir():
        return []
    found = []
    for path in sorted(directory.glob("*.json")):
        record = read_json(path)
        if isinstance(record, dict) and record.get("record_type") == "context_registry":
            found.append(record)
    return found


def load_session_events(world_path: Path) -> list[dict[str, Any]]:
    root = Path(world_path) / "navigation" / "sessions"
    if not root.is_dir():
        return []
    events = []
    for path in sorted(root.glob("*/events/*.json")):
        record = read_json(path)
        if isinstance(record, dict):
            events.append(record)
    return events


def terminology(world: dict[str, Any]) -> list[dict[str, Any]]:
    definition = world.get("definition") if isinstance(world.get("definition"), dict) else {}
    entries = definition.get("terminology") if isinstance(definition, dict) else []
    if not isinstance(entries, list):
        return []
    return [entry for entry in entries if isinstance(entry, dict) and isinstance(entry.get("term"), str)]


def names_for(record: dict[str, Any]) -> list[str]:
    """Human labels and aliases that may resolve to this record. Not identities."""
    body = record.get("body") if isinstance(record.get("body"), dict) else {}
    raw: list[Any] = [
        record.get("label"),
        record.get("name"),
        record.get("title"),
        record.get("display_name"),
        body.get("label") if isinstance(body, dict) else None,
    ]
    aliases = record.get("aliases")
    if isinstance(aliases, list):
        raw.extend(aliases)
    body_aliases = body.get("aliases") if isinstance(body, dict) else None
    if isinstance(body_aliases, list):
        raw.extend(body_aliases)
    seen: list[str] = []
    for value in raw:
        if not isinstance(value, str) or not value.strip():
            continue
        cleaned = normalize_text(value)
        if cleaned and cleaned not in seen:
            seen.append(cleaned)
    return seen
