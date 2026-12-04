"""Append-only navigation sessions.

The session head stores the current address and a digest snapshot. Events under
``navigation/sessions/<id>/events/`` are never rewritten. Sessions reference
canonical records; they do not copy them.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..context_registry import plan_temporal_actions
from ..utils import read_json, stable_id, utc_now, write_json
from .address import resolve_address
from .catalog import load_catalog
from .engine import assess_registered_context

SCHEMA_VERSION = "1.0.0"
RECORD_TYPE = "navigation_session"
EVENT_TYPE = "navigation_event"


def start_session(
    world_path: Path,
    *,
    task: str,
    agent: str | None = None,
    start: str | None = None,
) -> dict[str, Any]:
    catalog = load_catalog(world_path)
    prose = " ".join(str(task).split())
    if not prose:
        raise ValueError("task is required")
    now = utc_now()
    existing = _session_ids(world_path)
    session_id = stable_id("nav", catalog.world_id, prose, agent or "", now, str(len(existing)))
    address = None
    if start:
        resolved = resolve_address(world_path, start, catalog=catalog)
        address = resolved.get("address")
    record = {
        "schema_version": SCHEMA_VERSION,
        "record_type": RECORD_TYPE,
        "id": session_id,
        "world_id": catalog.world_id,
        "agent": agent or "unspecified",
        "task": prose,
        "status": "active",
        "starting_address": address,
        "current_address": address,
        "parent_session_id": None,
        "visited_ids": [],
        "discoveries": [],
        "outstanding_questions": [],
        "compiled_context_ids": [],
        "registry_context_ids": [],
        "event_count": 0,
        "snapshot": None,
        "lifecycle": {
            "created_at": now,
            "updated_at": now,
            "completed_at": None,
            "retired_at": None,
        },
    }
    _write(world_path, record)
    _event(world_path, record, "start", address=address, detail={"task": prose, "agent": record["agent"]})
    return _read(world_path, session_id)


def resume_session(world_path: Path, session_id: str) -> dict[str, Any]:
    record = _read(world_path, session_id)
    if record["status"] == "retired":
        raise ValueError(f"session is retired: {session_id}")
    if record["status"] == "completed":
        record["status"] = "active"
    changes = session_changes(world_path, session_id)
    _event(
        world_path,
        record,
        "resume",
        address=record.get("current_address"),
        detail={"changes": _change_summary(changes)},
    )
    return {
        "session": _read(world_path, session_id),
        "changes": changes,
        "replay": replay_session(world_path, session_id),
    }


def inspect_session(world_path: Path, session_id: str) -> dict[str, Any]:
    record = _read(world_path, session_id)
    return {
        "session": record,
        "events": _events(world_path, session_id),
        "replay": replay_session(world_path, session_id),
    }


def checkpoint_session(world_path: Path, session_id: str, *, note: str | None = None) -> dict[str, Any]:
    record = _require_active(world_path, session_id)
    catalog = load_catalog(world_path)
    record["snapshot"] = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "navigation_snapshot",
        "fingerprint": catalog.fingerprint(),
        "digests": catalog.digests,
        "current_address": record.get("current_address"),
        "visited_ids": list(record.get("visited_ids") or []),
        "note": note,
    }
    _event(world_path, record, "checkpoint", address=record.get("current_address"), detail={"note": note})
    return _read(world_path, session_id)


def branch_session(world_path: Path, session_id: str, *, task: str | None = None) -> dict[str, Any]:
    parent = _read(world_path, session_id)
    if parent["status"] == "retired":
        raise ValueError(f"session is retired: {session_id}")
    catalog = load_catalog(world_path)
    now = utc_now()
    child_task = " ".join(str(task).split()) if task else parent["task"]
    child_id = stable_id("nav", parent["id"], child_task, now, str(len(_session_ids(world_path))))
    child = json.loads(json.dumps(parent))
    child.update(
        {
            "id": child_id,
            "task": child_task,
            "status": "active",
            "parent_session_id": parent["id"],
            "world_id": catalog.world_id,
            "event_count": 0,
            "lifecycle": {"created_at": now, "updated_at": now, "completed_at": None, "retired_at": None},
        }
    )
    _write(world_path, child)
    _event(world_path, parent, "branch", address=parent.get("current_address"), detail={"child_session_id": child_id})
    _event(world_path, child, "start", address=child.get("current_address"), detail={"parent_session_id": parent["id"]})
    return _read(world_path, child_id)


def complete_session(world_path: Path, session_id: str) -> dict[str, Any]:
    record = _require_active(world_path, session_id)
    record["status"] = "completed"
    record["lifecycle"]["completed_at"] = utc_now()
    _event(world_path, record, "complete", address=record.get("current_address"), detail={})
    return _read(world_path, session_id)


def retire_session(world_path: Path, session_id: str) -> dict[str, Any]:
    record = _read(world_path, session_id)
    if record["status"] == "retired":
        return record
    record["status"] = "retired"
    record["lifecycle"]["retired_at"] = utc_now()
    _event(world_path, record, "retire", address=record.get("current_address"), detail={})
    return _read(world_path, session_id)


def remember(world_path: Path, session_id: str, result: dict[str, Any]) -> dict[str, Any]:
    record = _require_active(world_path, session_id)
    destination = result.get("destination") or {}
    address = destination.get("address") or result.get("starting_address")
    if address:
        record["current_address"] = address
    canonical = destination.get("canonical") or {}
    if isinstance(canonical.get("id"), str) and canonical["id"] not in record["visited_ids"]:
        record["visited_ids"].append(canonical["id"])
    for ref in list(result.get("visited") or []) + list(result.get("discovered") or []):
        ident = ref.get("id") if isinstance(ref, dict) else None
        if isinstance(ident, str) and ident not in record["visited_ids"]:
            record["visited_ids"].append(ident)
    scope = result.get("scope") if isinstance(result.get("scope"), dict) else {}
    for key, field in (
        ("compiled_context_id", "compiled_context_ids"),
        ("registry_context_id", "registry_context_ids"),
    ):
        ident = scope.get(key)
        if isinstance(ident, str) and ident not in record[field]:
            record[field].append(ident)
    _event(
        world_path,
        record,
        str(result.get("operation") or "note"),
        address=address,
        detail={
            "resolution_method": destination.get("resolution_method"),
            "excluded": result.get("excluded") or [],
            "uncertainty": result.get("uncertainty") or [],
            "path_ids": [item.get("id") for item in result.get("path") or [] if isinstance(item, dict)],
        },
    )
    return _read(world_path, session_id)


def note_discovery(world_path: Path, session_id: str, text: str, refs: list[str] | None = None) -> dict[str, Any]:
    record = _require_active(world_path, session_id)
    item = {"text": " ".join(str(text).split()), "refs": list(refs or [])}
    if not item["text"]:
        raise ValueError("discovery text is required")
    record["discoveries"].append(item)
    _event(world_path, record, "discovery", address=record.get("current_address"), detail=item)
    return _read(world_path, session_id)


def note_question(world_path: Path, session_id: str, text: str) -> dict[str, Any]:
    record = _require_active(world_path, session_id)
    prose = " ".join(str(text).split())
    if not prose:
        raise ValueError("question is required")
    record["outstanding_questions"].append(prose)
    _event(world_path, record, "question", address=record.get("current_address"), detail={"text": prose})
    return _read(world_path, session_id)


def link_context(
    world_path: Path,
    session_id: str,
    *,
    compiled_context_id: str | None = None,
    registry_context_id: str | None = None,
) -> dict[str, Any]:
    record = _require_active(world_path, session_id)
    if compiled_context_id and compiled_context_id not in record["compiled_context_ids"]:
        record["compiled_context_ids"].append(compiled_context_id)
    if registry_context_id and registry_context_id not in record["registry_context_ids"]:
        record["registry_context_ids"].append(registry_context_id)
    _event(
        world_path,
        record,
        "context",
        address=record.get("current_address"),
        detail={"compiled_context_id": compiled_context_id, "registry_context_id": registry_context_id},
    )
    return _read(world_path, session_id)


def session_changes(world_path: Path, session_id: str) -> dict[str, Any]:
    record = _read(world_path, session_id)
    snapshot = record.get("snapshot") or {}
    previous = snapshot.get("digests") or {}
    catalog = load_catalog(world_path)
    added = sorted(set(catalog.digests) - set(previous))
    removed = sorted(set(previous) - set(catalog.digests))
    changed = sorted(
        record_id
        for record_id, digest in catalog.digests.items()
        if record_id in previous and previous[record_id] != digest
    )
    visited = set(record.get("visited_ids") or [])
    relevant = []
    for record_id in added + changed:
        body = catalog.records.get(record_id)
        if record_id in visited or (body is not None and _touches(body, visited)):
            relevant.append(record_id)
    contexts = [
        assess_registered_context(world_path, registry_id, relevant)
        for registry_id in record.get("registry_context_ids") or []
    ]
    actions = plan_temporal_actions({"type": "world_changed"}) if relevant or changed or added else []
    return {
        "fingerprint": catalog.fingerprint(),
        "previous_fingerprint": snapshot.get("fingerprint"),
        "added": added,
        "removed": removed,
        "changed": changed,
        "relevant": relevant,
        "contexts": contexts,
        "suggested_actions": actions,
    }


def replay_session(world_path: Path, session_id: str) -> dict[str, Any]:
    """Rebuild the navigational position from events alone."""
    address = None
    visited: list[str] = []
    discoveries: list[dict[str, Any]] = []
    questions: list[str] = []
    for event in _events(world_path, session_id):
        if event.get("address"):
            address = event["address"]
        detail = event.get("detail") or {}
        if event.get("kind") == "discovery":
            discoveries.append({"text": detail.get("text"), "refs": detail.get("refs") or []})
        if event.get("kind") == "question" and detail.get("text"):
            questions.append(detail["text"])
        for ref in detail.get("visited") or []:
            if isinstance(ref, str) and ref not in visited:
                visited.append(ref)
    return {
        "current_address": address,
        "discoveries": discoveries,
        "outstanding_questions": questions,
        "event_count": len(_events(world_path, session_id)),
    }


def _touches(value: Any, ids: set[str]) -> bool:
    if isinstance(value, str):
        return value in ids
    if isinstance(value, list):
        return any(_touches(item, ids) for item in value)
    if isinstance(value, dict):
        return any(_touches(item, ids) for item in value.values())
    return False


def _change_summary(changes: dict[str, Any]) -> dict[str, Any]:
    return {
        "relevant": changes.get("relevant") or [],
        "contexts": changes.get("contexts") or [],
    }


def _require_active(world_path: Path, session_id: str) -> dict[str, Any]:
    record = _read(world_path, session_id)
    if record["status"] != "active":
        raise ValueError(f"session is {record['status']}: {session_id}")
    return record


def _session_ids(world_path: Path) -> list[str]:
    root = Path(world_path) / "navigation" / "sessions"
    if not root.is_dir():
        return []
    return sorted(path.name for path in root.iterdir() if (path / "session.json").is_file())


def _directory(world_path: Path, session_id: str) -> Path:
    return Path(world_path) / "navigation" / "sessions" / session_id


def _write(world_path: Path, record: dict[str, Any]) -> None:
    write_json(_directory(world_path, record["id"]) / "session.json", record)


def _read(world_path: Path, session_id: str) -> dict[str, Any]:
    path = _directory(world_path, session_id) / "session.json"
    if not path.is_file():
        raise FileNotFoundError(f"navigation session not found: {session_id}")
    record = read_json(path)
    if record.get("record_type") != RECORD_TYPE:
        raise ValueError(f"not a navigation session: {session_id}")
    return record


def _events(world_path: Path, session_id: str) -> list[dict[str, Any]]:
    directory = _directory(world_path, session_id) / "events"
    if not directory.is_dir():
        return []
    events = []
    for path in sorted(directory.glob("*.json")):
        record = read_json(path)
        if isinstance(record, dict) and record.get("record_type") == EVENT_TYPE:
            events.append(record)
    events.sort(key=lambda item: item.get("seq") or 0)
    return events


def _event(
    world_path: Path,
    record: dict[str, Any],
    kind: str,
    *,
    address: str | None,
    detail: dict[str, Any],
) -> None:
    record["event_count"] = int(record.get("event_count") or 0) + 1
    seq = record["event_count"]
    now = utc_now()
    event = {
        "schema_version": SCHEMA_VERSION,
        "record_type": EVENT_TYPE,
        "id": stable_id("navevt", record["id"], str(seq), kind),
        "session_id": record["id"],
        "seq": seq,
        "at": now,
        "kind": kind,
        "world_id": record["world_id"],
        "address": address,
        "path_id": (detail.get("path_ids") or [None])[0] if detail.get("path_ids") else None,
        "detail": detail,
    }
    write_json(_directory(world_path, record["id"]) / "events" / f"{seq:04d}.json", event)
    record["lifecycle"]["updated_at"] = now
    _write(world_path, record)
