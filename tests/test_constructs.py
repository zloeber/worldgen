from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from worldgen import constructs, review
from worldgen.constructs import (
    PROPOSAL_TYPE,
    generate_construct_candidates,
    propose_constructs,
    register_construct_handler,
    validate_model_constructs,
)
from worldgen.contracts import CONTRACT_VERSION, validate_record, validate_world
from worldgen.models import ModelConfig
from worldgen.proposals import generate_domain_proposals
from worldgen.review import accept_proposal, reject_proposal
from worldgen.utils import read_json, utc_now, write_json
from worldgen.world import init_world

NOW = "2026-01-01T00:00:00Z"
MODEL = ModelConfig(model="ollama/test")


@pytest.fixture(autouse=True)
def _handler() -> None:
    register_construct_handler()


def _entity(world: Path, eid: str, label: str, *, status: str = "candidate", aliases: list[str] | None = None) -> None:
    write_json(
        world / "entities" / f"{eid}.json",
        {
            "id": eid,
            "kind": "Entity",
            "contract_version": CONTRACT_VERSION,
            "created_at": NOW,
            "status": status,
            "label": label,
            "normalized_label": label.lower(),
            "aliases": aliases or [],
            "source_ids": ["src-1"],
        },
    )


def _evidence(world: Path, evid: str, excerpt: str, source_id: str = "src-1") -> None:
    write_json(
        world / "evidence" / f"{evid}.json",
        {
            "id": evid,
            "kind": "Evidence",
            "contract_version": CONTRACT_VERSION,
            "created_at": NOW,
            "status": "recorded",
            "source_id": source_id,
            "source_reference": f"ref-{evid}",
            "excerpt": excerpt,
            "observed_at": NOW,
        },
    )


def _rel(
    world: Path, rid: str, a: str, b: str, evidence: list[str], basis: str = "explicit", status: str = "candidate"
) -> None:
    write_json(
        world / "relationships" / f"{rid}.json",
        {
            "id": rid,
            "kind": "Relationship",
            "contract_version": CONTRACT_VERSION,
            "created_at": NOW,
            "status": status,
            "from_entity_id": a,
            "to_entity_id": b,
            "relationship_type": "hosts" if basis == "explicit" else "co_mentioned",
            "relationship_basis": basis,
            "evidence_ids": evidence,
        },
    )


def _assertion(world: Path, aid: str, subject: str, obj: str, evidence: list[str], status: str = "candidate") -> None:
    write_json(
        world / "assertions" / f"{aid}.json",
        {
            "id": aid,
            "kind": "Assertion",
            "contract_version": CONTRACT_VERSION,
            "created_at": NOW,
            "status": status,
            "subject_entity_id": subject,
            "predicate": "is",
            "object_text": obj,
            "evidence_ids": evidence,
            "interpretation_level": "source_claim",
            "source_id": "src-1",
        },
    )


def _source(world: Path, sid: str) -> None:
    write_json(
        world / "sources" / "manifests" / f"{sid}.json",
        {
            "id": sid,
            "kind": "Source",
            "contract_version": CONTRACT_VERSION,
            "created_at": NOW,
            "status": "ingested",
            "source_type": "notes",
            "display_name": sid,
            "origin": f"/tmp/{sid}",
            "content_hash": "abc",
        },
    )


def _home_world(tmp_path: Path) -> Path:
    """Proxmox hosts Plex and the NAS; the NAS is also tied to a backup job; plus two storage assertions."""
    world = tmp_path / "w"
    init_world(world, name="Home", description="lab")
    _source(world, "src-1")
    _source(world, "src-2")
    for eid, label in [
        ("e-prox", "Proxmox"),
        ("e-plex", "Plex"),
        ("e-nas", "NAS"),
        ("e-backup", "Backup Job"),
        ("e-router", "Router"),
        ("e-switch", "Switch"),
        ("e-ups", "UPS"),
    ]:
        _entity(world, eid, label)
    _evidence(world, "ev-1", "Proxmox hosts Plex and the NAS share")
    _evidence(world, "ev-2", "Plex stores media on the NAS")
    _evidence(world, "ev-3", "The Backup Job copies the NAS nightly")
    _evidence(world, "ev-4", "Backup Job verified the NAS snapshot", source_id="src-2")
    _evidence(world, "ev-5", "NAS is storage", source_id="src-2")
    _evidence(world, "ev-6", "Backup Job is storage tooling")
    _rel(world, "r-prox-plex", "e-prox", "e-plex", ["ev-1"])
    _rel(world, "r-prox-nas", "e-prox", "e-nas", ["ev-1"])
    _rel(world, "r-plex-nas", "e-plex", "e-nas", ["ev-2"])
    _rel(world, "r-backup-nas-a", "e-backup", "e-nas", ["ev-3"], basis="co_occurrence")
    _rel(world, "r-backup-nas-b", "e-backup", "e-nas", ["ev-4"], basis="co_occurrence")
    _assertion(world, "a-nas", "e-nas", "storage", ["ev-5"])
    _assertion(world, "a-backup", "e-backup", "storage", ["ev-6"])
    return world


def _proposals(world: Path) -> list[dict[str, Any]]:
    return [
        read_json(p)
        for p in sorted((world / "proposals").glob("*.json"))
        if read_json(p).get("proposal_type") == PROPOSAL_TYPE
    ]


def _all_ids(world: Path, folder: str) -> set[str]:
    return {p.stem for p in (world / folder).glob("*.json")}


def _no_model(*_args: Any, **_kwargs: Any) -> dict[str, Any]:
    raise AssertionError("model must not be called")


def test_fixture_world_is_valid(tmp_path: Path) -> None:
    assert validate_world(_home_world(tmp_path)) == []


def test_handler_registered_on_import() -> None:
    assert review._ACCEPTANCE_HANDLERS[PROPOSAL_TYPE] is constructs._on_accept


# --- deterministic candidates -------------------------------------------------


def test_candidates_are_deterministic_and_sorted(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    first = generate_construct_candidates(world)
    second = generate_construct_candidates(world)
    assert first == second
    assert first
    assert all(c["discovery_method"] == "deterministic" for c in first)
    assert len({c["id"] for c in first}) == len(first)


def test_every_candidate_cites_existing_refs_and_members(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    entities = _all_ids(world, "entities")
    rels = _all_ids(world, "relationships")
    assertions = _all_ids(world, "assertions")
    evidence = _all_ids(world, "evidence")
    for cand in generate_construct_candidates(world):
        assert len(cand["member_entity_ids"]) >= 2
        assert cand["member_entity_ids"] == sorted(cand["member_entity_ids"])
        assert set(cand["member_entity_ids"]) <= entities
        assert set(cand["supporting_relationship_ids"]) <= rels
        assert set(cand["supporting_assertion_ids"]) <= assertions
        assert set(cand["supporting_evidence_ids"]) <= evidence
        assert (
            cand["supporting_relationship_ids"] or cand["supporting_assertion_ids"] or cand["supporting_evidence_ids"]
        )
        for member in cand["members"]:
            assert member["entity_id"] in cand["member_entity_ids"]
            assert (
                member["supporting_relationship_ids"]
                or member["supporting_assertion_ids"]
                or member["supporting_evidence_ids"]
            )


def test_explicit_relationships_outrank_co_occurrence(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    cands = generate_construct_candidates(world)
    by_basis = {c["basis"]: c for c in cands}
    explicit = by_basis["explicit_relationships"]
    co = by_basis["co_occurrence"]
    assert set(explicit["member_entity_ids"]) == {"e-nas", "e-plex", "e-prox"}
    assert explicit["support_basis"]["explicit"] == 3
    assert co["support_basis"]["co_occurrence"] == 2
    assert explicit["support_score"] > co["support_score"]
    assert cands.index(explicit) < cands.index(co)
    assert sorted(co["member_entity_ids"]) == ["e-backup", "e-nas"]


def test_co_occurrence_ignored_when_pair_has_explicit_relationship(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _rel(world, "r-backup-nas-explicit", "e-backup", "e-nas", ["ev-3"], basis="explicit")
    bases = [c["basis"] for c in generate_construct_candidates(world)]
    assert "co_occurrence" not in bases


def test_single_co_mention_is_not_enough(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    (world / "relationships" / "r-backup-nas-b.json").unlink()
    bases = [c["basis"] for c in generate_construct_candidates(world)]
    assert "co_occurrence" not in bases


def test_overlapping_memberships_are_allowed_and_reported(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    cands = generate_construct_candidates(world)
    nas_groups = [c for c in cands if "e-nas" in c["member_entity_ids"]]
    assert len(nas_groups) >= 3  # explicit group, co-occurrence group, shared assertion group
    explicit = next(c for c in cands if c["basis"] == "explicit_relationships")
    assert explicit["overlaps"]
    for overlap in explicit["overlaps"]:
        assert overlap["shared_entity_ids"]
        other = next(c for c in cands if c["id"] == overlap["construct_id"])
        assert set(overlap["shared_entity_ids"]) == set(explicit["member_entity_ids"]) & set(other["member_entity_ids"])


def test_shared_assertion_classification(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    cand = next(c for c in generate_construct_candidates(world) if c["basis"] == "shared_assertion")
    assert cand["label"] == "storage"
    assert cand["member_entity_ids"] == ["e-backup", "e-nas"]
    assert cand["supporting_assertion_ids"] == ["a-backup", "a-nas"]
    assert cand["epistemic_status"] == {"candidate": 2}
    assert cand["source_distribution"]["total_sources"] == 2


def test_evidence_required_ungrounded_groups_are_dropped(tmp_path: Path) -> None:
    world = tmp_path / "w"
    init_world(world, name="W", description="d")
    _source(world, "src-1")
    _entity(world, "e-a", "Orphan Alpha")
    _entity(world, "e-b", "Orphan Beta")  # shared token "orphan" but no relationship/assertion/evidence at all
    assert generate_construct_candidates(world) == []
    # Relationship with no (existing) evidence still cites a relationship ref; assertion groups need refs too.
    _rel(world, "r-ab", "e-a", "e-b", ["ev-missing"])
    _entity(world, "e-c", "Orphan Gamma")
    _rel(world, "r-ac", "e-a", "e-c", [])
    for cand in generate_construct_candidates(world):
        assert set(cand["supporting_evidence_ids"]) <= _all_ids(world, "evidence")


def test_rejected_and_superseded_records_are_ignored(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _entity(world, "e-prox", "Proxmox", status="rejected")
    for cand in generate_construct_candidates(world):
        assert "e-prox" not in cand["member_entity_ids"]
        assert "r-prox-plex" not in cand["supporting_relationship_ids"]


def test_shared_label_token_group_needs_member_support(tmp_path: Path) -> None:
    world = tmp_path / "w"
    init_world(world, name="W", description="d")
    _source(world, "src-1")
    _entity(world, "e-1", "Media Server")
    _entity(world, "e-2", "Media Library")
    _entity(world, "e-3", "Media Archive")  # no support at all -> excluded from the group
    _evidence(world, "ev-1", "The Media Server streams the Media Library")
    _rel(world, "r-12", "e-1", "e-2", ["ev-1"], basis="co_occurrence")
    cand = next(c for c in generate_construct_candidates(world) if c["basis"] == "shared_label_term")
    assert cand["label"] == "media"
    assert cand["member_entity_ids"] == ["e-1", "e-2"]
    assert cand["excluded_entity_ids"] == ["e-3"]


# --- propose_constructs: deterministic ---------------------------------------


def test_propose_constructs_deterministic_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(constructs, "complete_with_litellm", _no_model)
    world = _home_world(tmp_path)
    entities_before = _all_ids(world, "entities")
    ids = propose_constructs(world)
    assert ids
    assert _all_ids(world, "entities") == entities_before  # constructs never invent entities
    proposals = _proposals(world)
    assert sorted(p["id"] for p in proposals) == sorted(ids)
    for proposal in proposals:
        path = world / "proposals" / f"{proposal['id']}.json"
        assert validate_record(proposal, path) == []
        assert proposal["status"] == "proposed"
        assert proposal["proposal_type"] == PROPOSAL_TYPE
        body = proposal["body"]
        assert body["discovery_method"] == "deterministic"
        assert "model" not in body
        assert body["member_entity_ids"]
        assert proposal["evidence_ids"] == body["supporting_evidence_ids"]
    assert validate_world(world) == []


def test_proposal_ids_are_stable_from_label_and_sorted_members(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    cands = {c["id"]: c for c in generate_construct_candidates(world)}
    ids = propose_constructs(world)
    assert set(ids) <= set(cands)
    cand = cands[ids[0]]
    expected = constructs.construct_id(cand["label"].upper() + "  ", list(reversed(cand["member_entity_ids"])))
    assert expected == cand["id"]


def test_max_constructs_limits_new_proposals(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ids = propose_constructs(world, max_constructs=2)
    assert len(ids) == 2
    assert ids == [c["id"] for c in generate_construct_candidates(world)][:2]
    more = propose_constructs(world, max_constructs=2)
    assert 1 <= len(more) <= 2
    assert not set(more) & set(ids)


def test_overlapping_proposals_both_written_with_overlap_refs(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    propose_constructs(world)
    proposals = _proposals(world)
    nas = [p for p in proposals if "e-nas" in p["body"]["member_entity_ids"]]
    assert len(nas) >= 3
    assert any(p["body"]["overlaps"] for p in nas)


def test_domain_proposals_still_work_alongside_constructs(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    propose_constructs(world)
    domain_ids = generate_domain_proposals(world)
    assert len(domain_ids) == 2
    for pid in domain_ids:
        assert read_json(world / "proposals" / f"{pid}.json")["proposal_type"] == "organizational_structure"


# --- incremental behavior -----------------------------------------------------


def test_rerun_skips_duplicates(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    first = propose_constructs(world)
    snapshot = {p["id"]: p for p in _proposals(world)}
    assert propose_constructs(world) == []
    assert {p["id"]: p for p in _proposals(world)} == snapshot
    assert len(first) == len(snapshot)


def test_rejected_construct_is_not_reproposed(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ids = propose_constructs(world)
    reject_proposal(world, ids[0], decision_note="no")
    assert propose_constructs(world) == []
    assert read_json(world / "proposals" / f"{ids[0]}.json")["status"] == "rejected"


def test_membership_change_supersedes_old_proposed_and_accepted(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ids = propose_constructs(world)
    old = next(p for p in _proposals(world) if p["body"]["basis"] == "explicit_relationships" and p["id"] in ids)
    other_active = next(p for p in _proposals(world) if p["id"] != old["id"])
    accept_proposal(world, other_active["id"])

    # Grow the explicit group: UPS joins Proxmox's neighbourhood.
    _evidence(world, "ev-7", "Proxmox runs on the UPS")
    _rel(world, "r-prox-ups", "e-prox", "e-ups", ["ev-7"])
    new_ids = propose_constructs(world)

    replacement = next(
        p for p in _proposals(world) if p["id"] in new_ids and p["body"]["basis"] == "explicit_relationships"
    )
    assert "e-ups" in replacement["body"]["member_entity_ids"]
    assert old["id"] in replacement["body"]["supersedes"]
    superseded_old = read_json(world / "proposals" / f"{old['id']}.json")
    assert superseded_old["status"] == "superseded"
    assert superseded_old["superseded_by"] == replacement["id"]
    assert validate_record(superseded_old, world / "proposals" / f"{old['id']}.json") == []
    # Unrelated accepted construct is untouched by supersession of the changed one.
    assert read_json(world / "proposals" / f"{other_active['id']}.json")["status"] in {"accepted", "superseded"}

    # And a third run is quiet again.
    assert propose_constructs(world) == []


def test_accepted_construct_is_superseded_when_membership_changes(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ids = propose_constructs(world)
    explicit = next(p for p in _proposals(world) if p["body"]["basis"] == "explicit_relationships")
    accept_proposal(world, explicit["id"])
    _evidence(world, "ev-7", "Proxmox runs on the UPS")
    _rel(world, "r-prox-ups", "e-prox", "e-ups", ["ev-7"])
    new_ids = propose_constructs(world)
    assert any(pid not in ids for pid in new_ids)
    assert read_json(world / "proposals" / f"{explicit['id']}.json")["status"] == "superseded"


# --- model stage ---------------------------------------------------------------


def _model_construct(**overrides: Any) -> dict[str, Any]:
    construct: dict[str, Any] = {
        "label": "Media Delivery",
        "kind": "capability",
        "description": "Serving media from storage",
        "member_entity_ids": ["e-plex", "e-nas"],
        "supporting_relationship_ids": ["r-plex-nas"],
        "supporting_assertion_ids": [],
        "supporting_evidence_ids": ["ev-2"],
        "alternatives": ["Treat Plex as an application, NAS as infrastructure"],
        "caveats": ["Only one note links them"],
        "uncertainty": "medium",
    }
    construct.update(overrides)
    return construct


def test_model_construct_written_with_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _home_world(tmp_path)
    prompts: list[str] = []

    def fake(config: ModelConfig, prompt: str) -> dict[str, Any]:
        prompts.append(prompt)
        return {"constructs": [_model_construct()]}

    monkeypatch.setattr(constructs, "complete_with_litellm", fake)
    ids = propose_constructs(world, model=MODEL)
    proposal = next(p for p in _proposals(world) if p["body"]["discovery_method"] == "model")
    assert proposal["id"] in ids
    assert proposal["approach"] == "model_assisted"
    body = proposal["body"]
    assert body["model"]["model"] == "ollama/test"
    assert body["kind"] == "capability"
    assert body["label"] == "Media Delivery"
    assert body["alternatives"] == ["Treat Plex as an application, NAS as infrastructure"]
    assert body["caveats"] == ["Only one note links them"]
    assert body["uncertainty"] == "medium"
    assert body["supporting_relationship_ids"] == ["r-plex-nas"]
    assert body["support_basis"]["explicit"] == 1
    assert validate_record(proposal, world / "proposals" / f"{proposal['id']}.json") == []
    assert len(prompts) == 1
    assert "r-plex-nas" in prompts[0]  # bounded candidate evidence is shown to the model
    # Deterministic candidates are still written alongside the model's.
    assert any(p["body"]["discovery_method"] == "deterministic" for p in _proposals(world))


def test_model_invalid_refs_are_rejected(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _rel(world, "r-router-switch", "e-router", "e-switch", ["ev-2"])
    good = _model_construct()
    payload = {
        "constructs": [
            good,
            _model_construct(label="Bad Entity", member_entity_ids=["e-plex", "e-ghost"]),
            _model_construct(label="Bad Evidence", supporting_evidence_ids=["ev-ghost"]),
            _model_construct(label="Bad Rel", supporting_relationship_ids=["r-ghost"]),
            _model_construct(label="Bad Assertion", supporting_assertion_ids=["a-ghost"]),
            _model_construct(
                label="Unrelated Evidence", supporting_evidence_ids=["ev-6"], supporting_relationship_ids=[]
            ),
            _model_construct(label="Unrelated Rel", supporting_relationship_ids=["r-router-switch"]),
            _model_construct(label="No Refs", supporting_relationship_ids=[], supporting_evidence_ids=[]),
            _model_construct(label="Solo", member_entity_ids=["e-plex"]),
            _model_construct(label="Dup Members", member_entity_ids=["e-plex", "e-plex"]),
            _model_construct(label="", member_entity_ids=["e-plex", "e-nas"]),
            _model_construct(label="Bad Kind", kind="nonsense"),
            _model_construct(label="Bad Types", alternatives="not a list"),
            "not an object",
        ]
    }
    accepted, rejected = validate_model_constructs(world, payload)
    assert [c["label"] for c in accepted] == ["Media Delivery"]
    assert len(rejected) == 13
    assert all(item["reason"] for item in rejected)


def test_model_rejected_constructs_never_written(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _home_world(tmp_path)
    monkeypatch.setattr(
        constructs,
        "complete_with_litellm",
        lambda *_a, **_k: {"constructs": [_model_construct(label="Ghost", member_entity_ids=["e-plex", "e-ghost"])]},
    )
    propose_constructs(world, model=MODEL)
    assert all(p["body"]["label"] != "Ghost" for p in _proposals(world))
    assert all(p["body"]["discovery_method"] == "deterministic" for p in _proposals(world))


def test_model_unsupported_member_is_excluded_not_invented(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    construct = _model_construct(member_entity_ids=["e-plex", "e-nas", "e-router"])
    accepted, rejected = validate_model_constructs(world, {"constructs": [construct]})
    assert not rejected
    assert accepted[0]["member_entity_ids"] == ["e-nas", "e-plex"]
    assert accepted[0]["excluded_entity_ids"] == ["e-router"]


def test_model_failure_falls_back_to_deterministic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _home_world(tmp_path)

    def boom(*_a: Any, **_k: Any) -> dict[str, Any]:
        raise RuntimeError("ollama down")

    monkeypatch.setattr(constructs, "complete_with_litellm", boom)
    ids = propose_constructs(world, model=MODEL)
    assert ids
    for proposal in _proposals(world):
        assert proposal["body"]["discovery_method"] == "deterministic"
        assert "RuntimeError" in proposal["body"]["model_error"]


def test_model_bad_schema_payload_falls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _home_world(tmp_path)
    monkeypatch.setattr(constructs, "complete_with_litellm", lambda *_a, **_k: {"constructs": "nope"})
    ids = propose_constructs(world, model=MODEL)
    assert ids
    assert all("model_error" in p["body"] for p in _proposals(world))


def test_model_construct_supersedes_on_membership_change(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _home_world(tmp_path)
    monkeypatch.setattr(constructs, "complete_with_litellm", lambda *_a, **_k: {"constructs": [_model_construct()]})
    propose_constructs(world, model=MODEL)
    old = next(p for p in _proposals(world) if p["body"]["discovery_method"] == "model")
    wider = _model_construct(
        member_entity_ids=["e-plex", "e-nas", "e-prox"],
        supporting_relationship_ids=["r-plex-nas", "r-prox-nas"],
    )
    monkeypatch.setattr(constructs, "complete_with_litellm", lambda *_a, **_k: {"constructs": [wider]})
    ids = propose_constructs(world, model=MODEL)
    new = next(p for p in _proposals(world) if p["id"] in ids and p["body"]["discovery_method"] == "model")
    assert old["id"] in new["body"]["supersedes"]
    assert read_json(world / "proposals" / f"{old['id']}.json")["status"] == "superseded"


# --- acceptance ------------------------------------------------------------------


def test_accept_stamps_metadata_and_creates_no_entities(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ids = propose_constructs(world)
    before = {folder: _all_ids(world, folder) for folder in ("entities", "relationships", "assertions", "evidence")}
    world_before = read_json(world / "world.json")
    accepted = accept_proposal(world, ids[0], decision_note="looks right")
    assert accepted["status"] == "accepted"
    stamp = accepted["body"]["acceptance"]
    assert stamp["proposal_id"] == ids[0]
    assert stamp["accepted_at"]
    assert accepted["decision"]["note"] == "looks right"
    assert {folder: _all_ids(world, folder) for folder in before} == before
    assert read_json(world / "world.json") == world_before
    persisted = read_json(world / "proposals" / f"{ids[0]}.json")
    assert persisted == accepted
    assert validate_record(persisted, world / "proposals" / f"{ids[0]}.json") == []


def test_accept_refuses_dangling_references(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ids = propose_constructs(world)
    path = world / "proposals" / f"{ids[0]}.json"
    proposal = read_json(path)
    proposal["body"]["member_entity_ids"] = [*proposal["body"]["member_entity_ids"], "e-ghost"]
    write_json(path, proposal)
    with pytest.raises(ValueError, match="e-ghost"):
        accept_proposal(world, ids[0])
    assert read_json(path)["status"] == "proposed"
    assert "acceptance" not in read_json(path)["body"]


def test_accept_refuses_malformed_body(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    pid = "proposal-malformed"
    write_json(
        world / "proposals" / f"{pid}.json",
        {
            "id": pid,
            "kind": "Proposal",
            "contract_version": CONTRACT_VERSION,
            "created_at": utc_now(),
            "status": "proposed",
            "title": "x",
            "proposal_type": PROPOSAL_TYPE,
            "approach": "test",
            "evidence_ids": [],
            "body": {},
        },
    )
    with pytest.raises(ValueError):
        accept_proposal(world, pid)
    assert read_json(world / "proposals" / f"{pid}.json")["status"] == "proposed"
