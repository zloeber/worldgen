from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .utils import read_json, utc_now, write_json

AcceptanceHandler = Callable[[Path, dict[str, Any]], None]

# proposal_type -> side-effect callback run on acceptance (before status is persisted).
_ACCEPTANCE_HANDLERS: dict[str, AcceptanceHandler] = {}


# Proposal types whose acceptance has required side effects -> (module, registration function). Accepting one of
# these without its handler would silently flip status only, so the module is imported (and the handler
# re-registered if it was cleared) before acceptance.
_LAZY_HANDLER_MODULES: dict[str, str] = {
    "world_characterization": "worldgen.characterize",
    "template_application": "worldgen.templates",
    "semantic_construct": "worldgen.constructs",
}
_LAZY_REGISTER_FUNCTIONS: dict[str, str] = {
    "world_characterization": "register_characterization_handler",
    "template_application": "register_template_handler",
    "semantic_construct": "register_construct_handler",
}


def _ensure_handler(proposal_type: str) -> None:
    """Make sure the acceptance handler for a side-effecting proposal type is registered, or raise."""
    module_name = _LAZY_HANDLER_MODULES.get(proposal_type)
    if module_name is None or proposal_type in _ACCEPTANCE_HANDLERS:
        return
    try:
        module = importlib.import_module(module_name)
    except ImportError as exc:
        raise RuntimeError(
            f"no acceptance handler registered for {proposal_type!r}: cannot import {module_name}"
        ) from exc
    if proposal_type not in _ACCEPTANCE_HANDLERS:  # module was already imported but its handler was cleared
        register = getattr(module, _LAZY_REGISTER_FUNCTIONS[proposal_type], None)
        if callable(register):
            register()
    if proposal_type not in _ACCEPTANCE_HANDLERS:
        raise RuntimeError(f"no acceptance handler registered for {proposal_type!r}")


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
    proposal_type = str(proposal.get("proposal_type"))
    if status == "accepted":
        _ensure_handler(proposal_type)
    handler = handlers.get(proposal_type)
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
