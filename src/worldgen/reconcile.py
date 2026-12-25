"""Claim reconciliation: conflict detection and supersession proposals.

Reads assertions from disk, groups them by (subject, predicate), and writes
``evidence_review`` proposals for:

- **Conflicts**: assertions about the same subject and predicate whose normalized
  object_text disagrees. Every counterpart and its evidence is cited.

- **Supersessions**: an expired assertion (``valid_until`` in the past) whose
  subject/predicate slot is claimed by a newer or currently-valid assertion with
  a different object. The proposal names both sides; acceptance marks the older
  assertion ``superseded`` through the typed review handler.

Reconciliation never mutates assertions by itself. Acceptance is the separate,
human-governed step that changes canonical status.
"""

from __future__ import annotations

import os
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .contracts import CONTRACT_VERSION
from .review import register_acceptance_handler
from .utils import normalize_text, read_json, stable_id, utc_now, write_json

PROPOSAL_TYPE = "evidence_review"


def _fixed_now() -> datetime:
    """Current UTC time, honoring WORLDGEN_FIXED_TIME for reproducible builds."""
    pinned = os.environ.get("WORLDGEN_FIXED_TIME")
    if pinned:
        try:
            return datetime.fromisoformat(pinned.replace("Z", "+00:00"))
        except ValueError:
            pass
    return datetime.now(UTC).replace(microsecond=0)


def _now() -> datetime:
    return _fixed_now()


def _load_assertions(world_path: Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted((world_path / "assertions").glob("*.json")):
        record = read_json(path)
        if record.get("kind") == "Assertion":
            out.append(record)
    return out


def _load_entities(world_path: Path) -> dict[str, dict[str, Any]]:
    out = {}
    for path in sorted((world_path / "entities").glob("*.json")):
        record = read_json(path)
        if record.get("kind") == "Entity":
            out[record["id"]] = record
    return out


def _parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _is_expired(assertion: dict[str, Any], now: datetime) -> bool:
    valid_until = _parse_time(assertion.get("valid_until"))
    return valid_until is not None and valid_until < now


def _supersession_pairs(group: list[dict[str, Any]], now: datetime) -> list[dict[str, Any]]:
    """Older expired assertions whose slot is claimed by a newer or current different object."""
    pairs = []
    seen: set[tuple[str, str]] = set()
    for old in group:
        if not _is_expired(old, now):
            continue
        old_from = _parse_time(old.get("valid_from"))
        old_obj = normalize_text(str(old.get("object_text", "")))
        for new in group:
            if new["id"] == old["id"]:
                continue
            new_obj = normalize_text(str(new.get("object_text", "")))
            if new_obj == old_obj:
                continue
            new_from = _parse_time(new.get("valid_from"))
            # the replacement must be newer, or current (no valid_from), and not itself expired
            replacement_is_newer = new_from is not None and (old_from is None or new_from > old_from)
            replacement_is_current = new_from is None and not _is_expired(new, now)
            if not (replacement_is_newer or replacement_is_current):
                continue
            key = (old["id"], new["id"])
            if key in seen:
                continue
            seen.add(key)
            reason = (
                "older assertion expired and a newer assertion claims the slot"
                if replacement_is_newer
                else "older assertion expired and the newer assertion is currently valid"
            )
            pairs.append({"old": old, "new": new, "reason": reason})
    return pairs


def reconcile_claims(world_path: Path, *, subject_scope: list[str] | None = None) -> list[str]:
    """Write evidence_review proposals for conflicts and supersessions; return proposal ids.

    Idempotent: existing proposal files are never overwritten. ``subject_scope``
    restricts reconciliation to the given entity ids.
    """
    world_path = Path(world_path)
    assertions = _load_assertions(world_path)
    entities = _load_entities(world_path)
    now = _now()

    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in assertions:
        if record.get("status") in ("rejected", "superseded"):
            continue
        key = (str(record.get("subject_entity_id", "")), str(record.get("predicate", "is")))
        if subject_scope and key[0] not in subject_scope:
            continue
        groups[key].append(record)

    proposal_ids: list[str] = []

    for (subject_id, predicate), group in sorted(groups.items()):
        subject_label = entities.get(subject_id, {}).get("label", subject_id)

        objects: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for record in group:
            objects[normalize_text(str(record.get("object_text", "")))].append(record)
        if len(objects) >= 2:
            all_ids = sorted({record["id"] for record in group})
            all_evidence = sorted({e for record in group for e in record.get("evidence_ids", [])})
            body = {
                "subject_entity_id": subject_id,
                "subject_label": subject_label,
                "predicate": predicate,
                "conflicting_assertion_ids": all_ids,
                "object_claims": {
                    obj: sorted(item["id"] for item in members) for obj, members in sorted(objects.items())
                },
                "evidence_ids": all_evidence,
                "note": "Assertions about the same subject and predicate disagree. Review and accept/reject individually.",
            }
            proposal_id = stable_id("proposal", "conflict", subject_id, predicate, *all_ids)
            _write_proposal(
                world_path,
                proposal_id,
                title=f"Conflict: {subject_label} {predicate} (multiple claims)",
                approach="exact_object_comparison",
                evidence_ids=all_evidence,
                body=body,
            )
            proposal_ids.append(proposal_id)

        for pair in _supersession_pairs(group, now):
            old, new = pair["old"], pair["new"]
            all_evidence = sorted({*old.get("evidence_ids", []), *new.get("evidence_ids", [])})
            body = {
                "subject_entity_id": subject_id,
                "subject_label": subject_label,
                "predicate": predicate,
                "superseded_assertion_id": old["id"],
                "superseding_assertion_id": new["id"],
                "superseded_object": old.get("object_text"),
                "superseding_object": new.get("object_text"),
                "superseded_valid_until": old.get("valid_until"),
                "superseding_valid_from": new.get("valid_from"),
                "evidence_ids": all_evidence,
                "reason": pair["reason"],
                "note": "Accepting marks the older assertion superseded; the superseding assertion keeps its own status.",
            }
            proposal_id = stable_id("proposal", "supersession", subject_id, predicate, old["id"], new["id"])
            _write_proposal(
                world_path,
                proposal_id,
                title=f"Supersession: {subject_label} {predicate} ({old['id']} -> {new['id']})",
                approach="temporal_supersession",
                evidence_ids=all_evidence,
                body=body,
            )
            proposal_ids.append(proposal_id)

    return proposal_ids


def _write_proposal(
    world_path: Path,
    proposal_id: str,
    *,
    title: str,
    approach: str,
    evidence_ids: list[str],
    body: dict[str, Any],
) -> None:
    path = world_path / "proposals" / f"{proposal_id}.json"
    if path.exists():
        return  # idempotent: never overwrite an existing proposal
    write_json(
        path,
        {
            "id": proposal_id,
            "kind": "Proposal",
            "contract_version": CONTRACT_VERSION,
            "created_at": utc_now(),
            "status": "proposed",
            "title": title,
            "proposal_type": PROPOSAL_TYPE,
            "approach": approach,
            "evidence_ids": evidence_ids,
            "body": body,
        },
    )


def _on_accept(world_path: Path, proposal: dict[str, Any]) -> None:
    """Acceptance handler: mark the superseded assertion superseded and link both sides."""
    body = proposal.get("body")
    if not isinstance(body, dict):
        raise ValueError("reconciliation proposal body must be an object")
    if proposal.get("approach") != "temporal_supersession":
        return  # conflict proposals carry no automatic canonical side effect
    old_id = body.get("superseded_assertion_id")
    new_id = body.get("superseding_assertion_id")
    if not isinstance(old_id, str) or not isinstance(new_id, str):
        raise ValueError("supersession proposal needs superseded_assertion_id and superseding_assertion_id")
    old_path = world_path / "assertions" / f"{old_id}.json"
    new_path = world_path / "assertions" / f"{new_id}.json"
    if not old_path.is_file():
        raise FileNotFoundError(f"superseded assertion not found: {old_id}")
    if not new_path.is_file():
        raise FileNotFoundError(f"superseding assertion not found: {new_id}")
    old = read_json(old_path)
    new = read_json(new_path)
    if old.get("status") == "superseded":
        return  # already superseded; acceptance is idempotent
    now = utc_now()
    old["status"] = "superseded"
    old["updated_at"] = now
    old["superseded_by"] = new_id
    old["superseded_by_proposal"] = proposal["id"]
    write_json(old_path, old)
    new["updated_at"] = now
    new.setdefault("supersedes", [])
    if new_id not in new["supersedes"]:
        new["supersedes"].append(old_id)
        new["supersedes"].sort()
    write_json(new_path, new)


register_acceptance_handler(PROPOSAL_TYPE, _on_accept)
