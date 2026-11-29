from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from .utils import read_json, utc_now, write_json

AcceptanceHandler = Callable[[Path, dict[str, Any]], None]

# proposal_type -> side-effect callback run on acceptance (before status is persisted).
_ACCEPTANCE_HANDLERS: dict[str, AcceptanceHandler] = {}


def register_acceptance_handler(proposal_type: str, callback: AcceptanceHandler) -> None:
    """Register a callback invoked as ``callback(world_path, proposal)`` when a proposal of this type is accepted.

    Types without a handler only get their status and decision metadata updated.
    A handler that raises aborts acceptance and leaves the proposal unchanged.
    """
    _ACCEPTANCE_HANDLERS[proposal_type] = callback


def _load_pending(world_path: Path, proposal_id: str) -> tuple[Path, dict[str, Any]]:
    path = world_path / "proposals" / f"{proposal_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"proposal not found: {proposal_id}")
    proposal = read_json(path)
    status = proposal.get("status")
    if status != "proposed":
        raise ValueError(f"proposal {proposal_id} status is {status!r}, not 'proposed'")
    return path, proposal


def _decide(
    world_path: Path,
    proposal_id: str,
    status: str,
    decision_note: str | None,
    handlers: dict[str, AcceptanceHandler],
) -> dict[str, Any]:
    path, proposal = _load_pending(world_path, proposal_id)
    handler = handlers.get(str(proposal.get("proposal_type")))
    if handler is not None:
        handler(world_path, proposal)
    now = utc_now()
    proposal["status"] = status
    proposal["updated_at"] = now
    proposal["decision"] = {"decided_at": now, "note": decision_note}
    write_json(path, proposal)
    return proposal


def accept_proposal(world_path: Path, proposal_id: str, *, decision_note: str | None = None) -> dict[str, Any]:
    return _decide(world_path, proposal_id, "accepted", decision_note, _ACCEPTANCE_HANDLERS)


def reject_proposal(world_path: Path, proposal_id: str, *, decision_note: str | None = None) -> dict[str, Any]:
    return _decide(world_path, proposal_id, "rejected", decision_note, {})
