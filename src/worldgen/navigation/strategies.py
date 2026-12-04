"""Optional model suggestions for navigation.

Every id is checked against the catalog. Unknown ids and malformed payloads are
discarded. Nothing here writes a canonical record.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .catalog import Catalog, names_for

Completer = Callable[[str], dict[str, Any]]


def interpret(query: str, catalog: Catalog, completer: Completer) -> dict[str, Any]:
    try:
        payload = completer(_prompt(query, catalog))
    except Exception as exc:  # noqa: BLE001 - model failures must fall back, not abort navigation
        return {
            "available": False,
            "candidates": [],
            "excluded": [],
            "notes": [f"model unavailable: {exc}"],
        }
    if not isinstance(payload, dict):
        return {"available": True, "candidates": [], "excluded": [], "notes": ["model response was not an object"]}
    raw = payload.get("candidates")
    if not isinstance(raw, list):
        return {"available": True, "candidates": [], "excluded": [], "notes": ["model response has no candidates list"]}
    candidates = []
    excluded = []
    for item in raw:
        if not isinstance(item, dict):
            excluded.append({"id": None, "reason": "candidate was not an object"})
            continue
        ident = item.get("id")
        address_type = item.get("type")
        if not isinstance(ident, str) or not isinstance(address_type, str):
            excluded.append({"id": ident if isinstance(ident, str) else None, "reason": "candidate missing type or id"})
            continue
        record = catalog.records.get(ident)
        if record is None or not _type_matches(address_type, record):
            excluded.append({"id": ident, "reason": "unknown id"})
            continue
        reason = item.get("reason")
        candidates.append(
            {
                "type": address_type,
                "id": ident,
                "reason": reason if isinstance(reason, str) and reason.strip() else "model suggestion",
            }
        )
    return {"available": True, "candidates": candidates, "excluded": excluded, "notes": []}


def _type_matches(address_type: str, record: dict[str, Any]) -> bool:
    if address_type == "construct":
        return record.get("kind") == "Proposal" and record.get("proposal_type") == "semantic_construct"
    expected = {
        "entity": "Entity",
        "relationship": "Relationship",
        "assertion": "Assertion",
        "evidence": "Evidence",
        "source": "Source",
        "observation": "Observation",
        "context": "Context",
        "proposal": "Proposal",
        "world": "World",
    }.get(address_type)
    return expected is not None and record.get("kind") == expected


def _prompt(query: str, catalog: Catalog) -> str:
    lines = [
        "Choose navigation destinations that already exist. Reply with JSON only:",
        '{"candidates": [{"type": "entity", "id": "<existing id>", "reason": "<short>"}]}',
        "Do not invent ids. Query:",
        query,
        "Records:",
    ]
    shown = 0
    for record in list(catalog.of_kind("Entity").values()) + catalog.constructs():
        if shown >= 40:
            break
        label = names_for(record)[:1]
        kind = "construct" if record.get("proposal_type") == "semantic_construct" else "entity"
        lines.append(f"- {kind} {record['id']} {label[0] if label else ''}".rstrip())
        shown += 1
    return "\n".join(lines)
