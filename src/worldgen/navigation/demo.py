"""Reproducible navigation story on the home-infrastructure fixture.

The story is the definition of done for WNAS: locate, traverse, reflect, change
scope, compile and register a Context, checkpoint, stop, resume from durable
records, notice new World information, and compare without a chat transcript.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..contracts import CONTRACT_VERSION
from ..utils import write_json
from .address import resolve_address
from .catalog import load_catalog
from .engine import compare, expand, focus, locate, materialize_context, reflect, simulate, traverse
from .session import (
    checkpoint_session,
    complete_session,
    link_context,
    note_discovery,
    note_question,
    remember,
    resume_session,
    start_session,
)

CONSTRUCT_ID = "proposal-backup-recovery"
TASK = "Investigate NAS backup failures"


def prepare_demo_world(world_path: Path) -> None:
    """Add one accepted construct. The home-infrastructure fixture has no constructs of its own."""
    write_json(
        world_path / "proposals" / f"{CONSTRUCT_ID}.json",
        {
            "id": CONSTRUCT_ID,
            "kind": "Proposal",
            "contract_version": CONTRACT_VERSION,
            "created_at": "2026-01-01T00:00:00Z",
            "status": "accepted",
            "title": "Backup recovery",
            "proposal_type": "semantic_construct",
            "approach": "Accepted interpretation used by the navigation demonstration.",
            "evidence_ids": ["ev-backup"],
            "body": {
                "label": "Backup recovery",
                "kind": "process",
                "description": "The Backup Job copies the NAS.",
                "member_entity_ids": ["e-nas", "e-backup"],
                "supporting_evidence_ids": ["ev-backup"],
                "caveats": ["Membership is an accepted interpretation, not a new entity."],
                "discovery_method": "deterministic",
                "basis": "explicit_relationships",
            },
        },
    )


def add_backup_failure(world_path: Path) -> None:
    """New observed information. It does not rewrite the compiled Context."""
    write_json(
        world_path / "observations" / "obs-backup-fail.json",
        {
            "id": "obs-backup-fail",
            "kind": "Observation",
            "contract_version": CONTRACT_VERSION,
            "created_at": "2026-12-04T15:00:00Z",
            "status": "observed",
            "source_id": "src-runbook",
            "source_reference": "runbook.md:L40",
            "content": "The Backup Job failed tonight because the NAS share was unavailable.",
            "observed_at": "2026-12-04T15:00:00Z",
        },
    )
    write_json(
        world_path / "evidence" / "ev-backup-fail.json",
        {
            "id": "ev-backup-fail",
            "kind": "Evidence",
            "contract_version": CONTRACT_VERSION,
            "created_at": "2026-12-04T15:00:00Z",
            "status": "recorded",
            "source_id": "src-runbook",
            "source_reference": "obs:obs-backup-fail",
            "excerpt": "The Backup Job failed tonight because the NAS share was unavailable.",
            "observed_at": "2026-12-04T15:00:00Z",
            "observation_id": "obs-backup-fail",
        },
    )
    write_json(
        world_path / "assertions" / "a-backup-failing.json",
        {
            "id": "a-backup-failing",
            "kind": "Assertion",
            "contract_version": CONTRACT_VERSION,
            "created_at": "2026-12-04T15:00:00Z",
            "status": "candidate",
            "subject_entity_id": "e-backup",
            "predicate": "has status",
            "object_text": "failing",
            "evidence_ids": ["ev-backup-fail"],
            "interpretation_level": "source_claim",
            "source_id": "src-runbook",
        },
    )


def run_scenario(world_path: Path) -> dict[str, Any]:
    prepare_demo_world(world_path)
    catalog = load_catalog(world_path)
    session = start_session(world_path, task=TASK, agent="demo-agent", start=f"construct/{CONSTRUCT_ID}")
    session_id = session["id"]

    located = locate(world_path, TASK)
    remember(world_path, session_id, located)
    destination = located["destination"]
    if destination.get("canonical", {}).get("id") != "e-nas":
        raise RuntimeError(f"expected to start at the NAS, got {destination}")

    alias = resolve_address(world_path, "entity/storage box", current=destination["address"])
    relative = resolve_address(world_path, "entity/e-backup", current=f"construct/{CONSTRUCT_ID}")
    walked = traverse(
        world_path,
        "entity/e-nas",
        depth=2,
        relationship_types=["backed_up_by", "depends_on"],
    )
    remember(world_path, session_id, walked)
    reflected = reflect(world_path, f"construct/{CONSTRUCT_ID}", depth=2)
    remember(world_path, session_id, reflected)
    note_discovery(
        world_path,
        session_id,
        "The backup schedule is documented and recent claims disagree about nightly versus weekly.",
        refs=["a-backup-nightly", "a-backup-weekly"],
    )
    note_question(world_path, session_id, "Is the backup destination healthy?")

    expanded = expand(world_path, "entity/e-nas", direction="related", depth=1)
    draft_ids = ["e-nas", *expanded["scope"]["added"]["entity_ids"]]
    draft = materialize_context(world_path, purpose="Wider NAS neighborhood", entity_ids=draft_ids)
    focused = focus(world_path, draft["compiled_context_id"], f"construct/{CONSTRUCT_ID}")
    remember(world_path, session_id, focused)
    kept = focused["scope"]["proposed"]["entity_ids"]
    materialized = materialize_context(
        world_path,
        purpose=TASK,
        entity_ids=kept,
        construct_ids=[CONSTRUCT_ID],
        register_name="Backup investigation",
        task="backup-investigation",
        agent="demo-agent",
        prepare=True,
    )
    link_context(
        world_path,
        session_id,
        compiled_context_id=materialized["compiled_context_id"],
        registry_context_id=materialized["registry_context_id"],
    )
    branch = simulate(
        world_path,
        materialized["registry_context_id"],
        "The primary NAS is unavailable",
        name="NAS unavailable",
        expires_at="2026-12-31T00:00:00Z",
    )
    checkpoint_session(world_path, session_id, note="Scope is backup recovery. Context is prepared.")
    completed = complete_session(world_path, session_id)

    add_backup_failure(world_path)
    resumed = resume_session(world_path, session_id)
    changes = resumed["changes"]
    assessment = next(
        item for item in changes["contexts"] if item["registry_context_id"] == materialized["registry_context_id"]
    )
    compared = compare(
        world_path,
        materialized["compiled_context_id"],
        "entity/e-backup",
    )
    omissions = compared["scope"]["omissions"]
    new_omission = [item for item in omissions if item["id"] == "a-backup-failing"]
    conflicts = compared["scope"]["conflicting_assertions"]
    return {
        "world_id": catalog.world_id,
        "session_id": session_id,
        "agent": "demo-agent",
        "task": TASK,
        "starting_address": session["starting_address"],
        "located_id": destination["canonical"]["id"],
        "located_method": destination["resolution_method"],
        "located_reasons": located["scope"].get("reasons"),
        "alias_id": (alias.get("canonical") or {}).get("id"),
        "alias_method": alias.get("resolution_method"),
        "relative_address": relative.get("address"),
        "relative_method": relative.get("resolution_method"),
        "relative_scoped": bool((relative.get("navigational_context") or {}).get("scoped")),
        "traverse_targets": sorted({step["to_id"] for path in walked["path"] for step in path["steps"]}),
        "traverse_reasons": [step["reason"] for path in walked["path"] for step in path["steps"]],
        "reflection_priorities": sorted({item["priority"] for item in reflected["suggestions"]}),
        "expanded_ids": expanded["scope"]["added"]["entity_ids"],
        "focused_entities": kept,
        "focused_excluded": [item["ref"] for item in focused["excluded"]],
        "compiled_context_id": materialized["compiled_context_id"],
        "registry_context_id": materialized["registry_context_id"],
        "preparation_status": materialized["preparation_status"],
        "cache_status": materialized["cache_status"],
        "branch_id": branch["scope"]["branch_id"],
        "branch_reality": branch["scope"]["reality"],
        "completed_status": completed["status"],
        "resumed_status": resumed["session"]["status"],
        "resumed_address": resumed["replay"]["current_address"],
        "replay_questions": resumed["replay"]["outstanding_questions"],
        "relevant_changes": changes["relevant"],
        "needs_refresh": assessment["needs_refresh"],
        "registry_stale": assessment["registry_stale"],
        "new_assertion_omission": new_omission,
        "new_assertion_in_conflicts": any("a-backup-failing" in (item["left"], item["right"]) for item in conflicts),
        "event_count": resumed["session"]["event_count"],
    }


def narrative(report: dict[str, Any]) -> str:
    lines = [
        f"Session {report['session_id']} for {report['agent']}",
        f"Task: {report['task']}",
        f"Started at {report['starting_address']}",
        f"Located {report['located_id']} ({report['located_method']}: {', '.join(report['located_reasons'] or [])})",
        f"Alias storage box resolved {report['alias_method']} to {report['alias_id']}",
        f"Relative entity/e-backup became {report['relative_address']} ({report['relative_method']})",
        "Traversal reached " + ", ".join(report["traverse_targets"]),
        "Why: " + "; ".join(report["traverse_reasons"]),
        f"Reflection priorities: {', '.join(report['reflection_priorities'])}",
        "Expanded toward " + ", ".join(report["expanded_ids"]),
        "Focused on " + ", ".join(report["focused_entities"]),
        "Excluded " + ", ".join(str(item) for item in report["focused_excluded"]),
        f"Compiled {report['compiled_context_id']}",
        (
            f"Registered {report['registry_context_id']} "
            f"({report['preparation_status']}, cache {report['cache_status']})"
        ),
        f"Hypothetical branch {report['branch_id']} is {report['branch_reality']}",
        f"Completed session status: {report['completed_status']}",
        f"Resumed at {report['resumed_address']} with questions: {', '.join(report['replay_questions'])}",
        "Relevant new records: " + ", ".join(report["relevant_changes"]),
        f"Context needs refresh: {report['needs_refresh']}; registry fingerprint stale: {report['registry_stale']}",
        "The new failure assertion is an omission, not a declared conflict: "
        + ("yes" if report["new_assertion_omission"] and not report["new_assertion_in_conflicts"] else "no"),
    ]
    return "\n".join(lines)
