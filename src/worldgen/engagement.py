"""Behavioral engagement indicators (milestone G7).

Deterministic metrics derived from records that already exist on disk:
navigation sessions, playthroughs, goal records, hypothesis proposals, and
participant knowledge overlays. These are observable behavioral indicators —
explicitly *not* claims about subjective enjoyment or world quality.

The anti-victory design holds: indicators have no score. What a participant
accumulates is history and contribution, and that is what these functions
report.

Sources, in order of derivation cost:

- ``navigation/sessions/<id>/`` — session records + append-only event logs.
- ``stories/playthroughs/<id>.json`` — playthrough event logs.
- ``goals/<id>.json`` — Goal records (created/revised/abandoned/completed).
- ``proposals/<id>.json`` — Proposal records; ``body.participant`` or the
  ``agent_hypothesis`` approach marks agent hypotheses.
- ``knowledge/<id>.json`` — Knowledge overlay growth per participant.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .navigation.catalog import load_catalog
from .navigation.session import _events, _session_ids  # noqa: PLC2701 - internal but stable

INACTIVE_GOAL_STATUSES = frozenset({"archived"})
HYPOTHESIS_APPROACHES = frozenset({"agent_hypothesis"})


def _read_session_events(world_path: Path, session_id: str) -> list[dict[str, Any]]:
    return _events(world_path, session_id)


def session_indicators(world_path: Path, session_id: str) -> dict[str, Any]:
    """Indicators for one navigation session, from its event log alone."""
    events = _read_session_events(world_path, session_id)
    addresses = [event.get("address") for event in events if event.get("address")]
    revisits = len(addresses) - len(set(addresses))
    kinds: dict[str, int] = {}
    for event in events:
        kind = str(event.get("kind") or "unknown")
        kinds[kind] = kinds.get(kind, 0) + 1
    return {
        "session_id": session_id,
        "event_count": len(events),
        "event_kinds": kinds,
        "visited_addresses": len(set(addresses)),
        "revisits": max(0, revisits),
        "discoveries": sum(1 for event in events if event.get("kind") == "discovery"),
        "questions": sum(1 for event in events if event.get("kind") == "question"),
    }


def playthrough_indicators(world_path: Path, playthrough_id: str) -> dict[str, Any]:
    """Indicators for one playthrough, from its event list alone."""
    catalog = load_catalog(world_path)
    record = catalog.of_kind("Playthrough").get(playthrough_id)
    if record is None:
        raise FileNotFoundError(f"playthrough not found: {playthrough_id}")
    events = record.get("events") or []
    passage_ids = [event.get("passage_id") for event in events if event.get("passage_id")]
    revisits = len(passage_ids) - len(set(passage_ids))
    with_rationale = sum(1 for event in events if event.get("rationale"))
    return {
        "playthrough_id": playthrough_id,
        "story_id": record.get("story_id"),
        "personality": record.get("personality"),
        "event_count": len(events),
        "passages_visited": len(set(passage_ids)),
        "revisits": max(0, revisits),
        "choices_with_rationale": with_rationale,
        "ending_id": record.get("ending_id"),
        "completed": record.get("completed_at") is not None,
    }


def goal_indicators(world_path: Path, *, participant_id: str | None = None) -> dict[str, Any]:
    """Goal lifecycle indicators: created, revised, abandoned, completed.

    Goals are participant-owned records; the world does not validate them,
    the participant's history does.
    """
    catalog = load_catalog(world_path)
    goals = [
        record
        for record in catalog.of_kind("Goal").values()
        if record.get("status") not in INACTIVE_GOAL_STATUSES
        and (participant_id is None or record.get("participant_id") == participant_id)
    ]
    statuses: dict[str, int] = {}
    for record in goals:
        status = str(record.get("status") or "unknown")
        statuses[status] = statuses.get(status, 0) + 1
    revisions = sum(int(record.get("revision_count") or 0) for record in goals)
    return {
        "participant_id": participant_id,
        "goals": len(goals),
        "statuses": statuses,
        "revisions": revisions,
        "goal_ids": sorted(record["id"] for record in goals),
    }


def hypothesis_indicators(world_path: Path, *, participant_id: str | None = None) -> dict[str, Any]:
    """Hypothesis activity from Proposal records.

    A hypothesis is a Proposal with an ``agent_hypothesis`` approach or a
    ``body.participant`` field. Revision is marked by ``body.revised``.
    """
    catalog = load_catalog(world_path)
    hypotheses: list[dict[str, Any]] = []
    for record in catalog.of_kind("Proposal").values():
        body = record.get("body") if isinstance(record.get("body"), dict) else {}
        owner = body.get("participant")
        is_hypothesis = record.get("approach") in HYPOTHESIS_APPROACHES or owner is not None
        if not is_hypothesis:
            continue
        if participant_id is not None and owner is not None and owner != participant_id:
            continue
        hypotheses.append(record)
    revised = sum(1 for record in hypotheses if isinstance(record.get("body"), dict) and record["body"].get("revised"))
    return {
        "participant_id": participant_id,
        "hypotheses": len(hypotheses),
        "revised": revised,
        "hypothesis_ids": sorted(record["id"] for record in hypotheses),
    }


def overlay_indicators(world_path: Path, *, participant_id: str | None = None) -> dict[str, Any]:
    """Knowledge overlay growth: how much of the world a participant knows."""
    catalog = load_catalog(world_path)
    entities = set(catalog.of_kind("Entity"))
    knowledge = [
        record
        for record in catalog.of_kind("Knowledge").values()
        if record.get("status") not in frozenset({"superseded", "rejected", "archived"})
        and (participant_id is None or record.get("participant_id") == participant_id)
    ]
    by_participant: dict[str, int] = {}
    for record in knowledge:
        pid = str(record.get("participant_id") or "?")
        by_participant[pid] = by_participant.get(pid, 0) + 1
    known_targets = {record.get("target_id") for record in knowledge}
    return {
        "participant_id": participant_id,
        "knowledge_records": len(knowledge),
        "by_participant": by_participant,
        "known_targets": len(known_targets),
        "known_entity_fraction": round(len(known_targets & entities) / len(entities), 3) if entities else 0.0,
    }


def engagement_report(world_path: Path, *, participant_id: str | None = None) -> dict[str, Any]:
    """Full engagement report for a world (optionally one participant).

    Deterministic: same records on disk, same report. No scoring, no ranking —
    observable behavioral indicators only.
    """
    world_path = Path(world_path)
    catalog = load_catalog(world_path)
    participants = catalog.of_kind("Participant")
    report: dict[str, Any] = {
        "world_id": catalog.world_id,
        "participant_id": participant_id,
        "sessions": {},
        "playthroughs": {},
        "goals": goal_indicators(world_path, participant_id=participant_id),
        "hypotheses": hypothesis_indicators(world_path, participant_id=participant_id),
        "overlay": overlay_indicators(world_path, participant_id=participant_id),
        "participants": len(participants),
    }
    for session_id in _session_ids(world_path):
        report["sessions"][session_id] = session_indicators(world_path, session_id)
    for playthrough_id in sorted(catalog.of_kind("Playthrough")):
        report["playthroughs"][playthrough_id] = playthrough_indicators(world_path, playthrough_id)
    return report
