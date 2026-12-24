"""reconcile-claims: conflict and supersession proposals, acceptance side effects."""

from __future__ import annotations

from pathlib import Path

import pytest

from home_infra import build_home_infra_world
from worldgen.contracts import validate_world
from worldgen.reconcile import reconcile_claims
from worldgen.review import accept_proposal
from worldgen.utils import read_json, write_json

NOW = "2026-12-23T00:00:00Z"


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


def test_conflict_proposal_for_divergent_objects(world: Path) -> None:
    # fixture: e-backup is claimed both "nightly" and "weekly", both conflicting
    proposal_ids = reconcile_claims(world)
    assert proposal_ids
    bodies = [read_json(world / "proposals" / f"{pid}.json") for pid in proposal_ids]
    conflicts = [b for b in bodies if b["approach"] == "exact_object_comparison"]
    assert conflicts, "fixture has a known backup-frequency conflict"
    body = conflicts[0]["body"]
    assert body["subject_entity_id"] == "e-backup"
    assert set(body["object_claims"].keys()) >= {"nightly", "weekly"}
    assert "a-backup-nightly" in body["conflicting_assertion_ids"]
    assert "a-backup-weekly" in body["conflicting_assertion_ids"]
    assert body["evidence_ids"]
    for proposal in conflicts:
        assert proposal["status"] == "proposed"
        assert proposal["proposal_type"] == "evidence_review"


def test_supersession_proposal_for_expired_assertion(world: Path) -> None:
    # fixture: a-backup-weekly expired (valid_until 2026-06-01) against a-backup-nightly
    proposal_ids = reconcile_claims(world)
    bodies = [read_json(world / "proposals" / f"{pid}.json") for pid in proposal_ids]
    supersessions = [b for b in bodies if b["approach"] == "temporal_supersession"]
    assert supersessions, "fixture has an expired weekly claim superseded by the nightly one"
    body = supersessions[0]["body"]
    assert body["superseded_assertion_id"] == "a-backup-weekly"
    assert body["superseding_assertion_id"] == "a-backup-nightly"
    assert body["evidence_ids"]


def test_reconcile_is_idempotent(world: Path) -> None:
    first = reconcile_claims(world)
    before = {pid: (world / "proposals" / f"{pid}.json").read_bytes() for pid in first}
    second = reconcile_claims(world)
    assert sorted(first) == sorted(second)
    for pid in first:
        assert (world / "proposals" / f"{pid}.json").read_bytes() == before[pid]


def test_subject_scope_restricts_reconciliation(world: Path) -> None:
    proposal_ids = reconcile_claims(world, subject_scope=["e-nas"])
    for pid in proposal_ids:
        body = read_json(world / "proposals" / f"{pid}.json")["body"]
        assert body["subject_entity_id"] == "e-nas"


def test_accepting_supersession_marks_old_assertion_superseded(world: Path) -> None:
    reconcile_claims(world)
    supersession = next(
        path.stem
        for path in sorted((world / "proposals").glob("*.json"))
        if read_json(path)["approach"] == "temporal_supersession"
        and read_json(path)["body"]["superseded_assertion_id"] == "a-backup-weekly"
        and read_json(path)["body"]["superseding_assertion_id"] == "a-backup-nightly"
    )
    accept_proposal(world, supersession, decision_note="nightly runbook wins")
    old = read_json(world / "assertions" / "a-backup-weekly.json")
    new = read_json(world / "assertions" / "a-backup-nightly.json")
    assert old["status"] == "superseded"
    assert old["superseded_by"] == "a-backup-nightly"
    assert old["superseded_by_proposal"] == supersession
    assert "a-backup-weekly" in new["supersedes"]
    # the superseding assertion keeps its own status
    assert new["status"] == "conflicting"
    assert validate_world(world) == []


def test_accepting_conflict_proposal_has_no_canonical_side_effect(world: Path) -> None:
    reconcile_claims(world)
    conflict = next(
        path.stem
        for path in sorted((world / "proposals").glob("*.json"))
        if read_json(path)["approach"] == "exact_object_comparison"
    )
    before_nightly = (world / "assertions" / "a-backup-nightly.json").read_bytes()
    accept_proposal(world, conflict)
    assert (world / "assertions" / "a-backup-nightly.json").read_bytes() == before_nightly


def test_reconciled_world_validates(world: Path) -> None:
    reconcile_claims(world)
    assert validate_world(world) == []


def test_fresh_newer_assertion_supersedes_expired_one(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "world")
    write_json(
        world / "assertions" / "a-backup-hourly.json",
        {
            "id": "a-backup-hourly",
            "kind": "Assertion",
            "contract_version": "1.0.0",
            "created_at": NOW,
            "status": "candidate",
            "subject_entity_id": "e-backup",
            "predicate": "is",
            "object_text": "hourly",
            "evidence_ids": ["ev-backup"],
            "interpretation_level": "source_claim",
            "source_id": "src-runbook",
            "valid_from": "2026-09-01T00:00:00Z",
        },
    )
    write_json(
        world / "evidence" / "ev-backup-hourly.json",
        {
            "id": "ev-backup-hourly",
            "kind": "Evidence",
            "contract_version": "1.0.0",
            "created_at": NOW,
            "status": "recorded",
            "source_id": "src-runbook",
            "source_reference": "obs:runbook",
            "excerpt": "backup runs hourly since september",
            "observed_at": NOW,
            "observation_id": "obs-runbook",
        },
    )
    proposal_ids = reconcile_claims(world)
    supersessions = [
        read_json(world / "proposals" / f"{pid}.json")
        for pid in proposal_ids
        if read_json(world / "proposals" / f"{pid}.json")["approach"] == "temporal_supersession"
    ]
    pairs = {(b["body"]["superseded_assertion_id"], b["body"]["superseding_assertion_id"]) for b in supersessions}
    assert ("a-backup-weekly", "a-backup-hourly") in pairs
