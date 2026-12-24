"""Participant-owned goal records (milestone G7).

Goals live at ``goals/<id>.json``. A goal is a participant's stated objective
with a rationale — mirroring the Playthrough per-choice ``rationale`` pattern.
The world does not validate goals; the participant's history does. Revision
creates a new Goal record linked by ``revised_from``; the original stays on
disk as history.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .contracts import CONTRACT_VERSION
from .navigation.catalog import load_catalog
from .utils import read_json, stable_id, utc_now, write_json


def _goals_dir(world_path: Path) -> Path:
    return Path(world_path) / "goals"


def _goal_path(world_path: Path, goal_id: str) -> Path:
    return _goals_dir(world_path) / f"{goal_id}.json"


def list_goals(world_path: Path, *, participant_id: str | None = None) -> list[dict[str, Any]]:
    directory = _goals_dir(world_path)
    if not directory.is_dir():
        return []
    goals = [read_json(path) for path in sorted(directory.glob("*.json"))]
    if participant_id is not None:
        goals = [goal for goal in goals if goal.get("participant_id") == participant_id]
    return goals


def create_goal(
    world_path: Path,
    *,
    participant_id: str,
    title: str,
    description: str | None = None,
    rationale: str | None = None,
    target_ids: list[str] | None = None,
    evidence_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Create a new active Goal record. Raises ValueError on missing participant."""
    catalog = load_catalog(world_path)
    if participant_id not in catalog.of_kind("Participant"):
        raise ValueError(f"unknown participant: {participant_id}")
    prose = " ".join(str(title).split())
    if not prose:
        raise ValueError("goal title is required")
    now = utc_now()
    existing = list_goals(world_path)
    goal_id = stable_id("goal", catalog.world_id, participant_id, prose, now, str(len(existing)))
    record = {
        "id": goal_id,
        "kind": "Goal",
        "contract_version": CONTRACT_VERSION,
        "created_at": now,
        "updated_at": now,
        "status": "active",
        "participant_id": participant_id,
        "title": prose,
        "revision_count": 0,
    }
    if description:
        record["description"] = " ".join(str(description).split())
    if rationale:
        record["rationale"] = " ".join(str(rationale).split())
    if target_ids:
        record["target_ids"] = sorted({str(item) for item in target_ids})
    if evidence_ids:
        record["evidence_ids"] = sorted({str(item) for item in evidence_ids})
    write_json(_goal_path(world_path, goal_id), record)
    return record


def revise_goal(
    world_path: Path,
    goal_id: str,
    *,
    title: str | None = None,
    description: str | None = None,
    rationale: str | None = None,
    target_ids: list[str] | None = None,
    evidence_ids: list[str] | None = None,
    status: str = "revised",
) -> dict[str, Any]:
    """Revise a goal: mark the original ``revised`` and create a linked successor.

    The original record is never rewritten except for its status/updated_at —
    goal history is append-only, like navigation sessions.
    """
    original_path = _goal_path(world_path, goal_id)
    if not original_path.is_file():
        raise FileNotFoundError(f"goal not found: {goal_id}")
    original = read_json(original_path)
    if original.get("status") in {"abandoned", "completed", "archived"}:
        raise ValueError(f"goal is {original.get('status')}, cannot revise: {goal_id}")
    now = utc_now()
    prose = " ".join(str(title).split()) if title else original.get("title", "")
    if not prose:
        raise ValueError("revised goal title is required")
    catalog = load_catalog(world_path)
    existing = list_goals(world_path)
    successor_id = stable_id("goal", catalog.world_id, original["participant_id"], prose, now, str(len(existing)))
    successor = {
        "id": successor_id,
        "kind": "Goal",
        "contract_version": CONTRACT_VERSION,
        "created_at": now,
        "updated_at": now,
        "status": status,
        "participant_id": original["participant_id"],
        "title": prose,
        "revised_from": goal_id,
        "revision_count": int(original.get("revision_count") or 0) + 1,
    }
    for field in ("description", "rationale"):
        value = locals().get(field)
        if value:
            successor[field] = " ".join(str(value).split())
    if target_ids is not None:
        successor["target_ids"] = sorted({str(item) for item in target_ids})
    elif original.get("target_ids"):
        successor["target_ids"] = list(original["target_ids"])
    if evidence_ids is not None:
        successor["evidence_ids"] = sorted({str(item) for item in evidence_ids})
    elif original.get("evidence_ids"):
        successor["evidence_ids"] = list(original["evidence_ids"])
    write_json(_goal_path(world_path, successor_id), successor)
    original["status"] = "revised"
    original["updated_at"] = now
    write_json(original_path, original)
    return successor


def set_goal_status(world_path: Path, goal_id: str, status: str) -> dict[str, Any]:
    """Set a goal's status (active|revised|abandoned|completed|archived)."""
    if status not in {"active", "revised", "abandoned", "completed", "archived"}:
        raise ValueError(f"invalid goal status: {status}")
    path = _goal_path(world_path, goal_id)
    if not path.is_file():
        raise FileNotFoundError(f"goal not found: {goal_id}")
    record = read_json(path)
    record["status"] = status
    record["updated_at"] = utc_now()
    write_json(path, record)
    return record
