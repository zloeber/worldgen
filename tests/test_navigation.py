"""World navigation and addressing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from home_infra import build_home_infra_world
from worldgen.cli import main
from worldgen.contracts import validate_world
from worldgen.indexer import rebuild_index
from worldgen.interop import canonical_to_jsonld
from worldgen.navigation import (
    AddressError,
    branch_session,
    checkpoint_session,
    compare,
    complete_session,
    expand,
    focus,
    locate,
    remember,
    resolve_address,
    resume_session,
    retire_session,
    run_scenario,
    simulate,
    start_session,
    traverse,
)
from worldgen.navigation.demo import narrative
from worldgen.utils import read_json, write_json
from worldgen.world import init_world


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


def test_story_records_addressable(world: Path) -> None:
    """Story, Passage, and Playthrough records are navigable."""
    from worldgen.utils import utc_now

    write_json(
        world / "stories" / "tale.json",
        {
            "id": "tale",
            "kind": "Story",
            "contract_version": "1.0.0",
            "created_at": utc_now(),
            "status": "writing",
            "title": "The Tale",
            "premise": "Navigation test story.",
            "start_passage_id": "p-start",
        },
    )
    write_json(
        world / "stories" / "passages" / "p-start.json",
        {
            "id": "p-start",
            "kind": "Passage",
            "contract_version": "1.0.0",
            "created_at": utc_now(),
            "status": "accepted",
            "story_id": "tale",
            "title": "The Beginning",
            "body_markdown": "Once.",
            "is_start": True,
            "choices": [],
        },
    )

    story = resolve_address(world, "story/tale")
    assert story["resolution_method"] == "exact"
    assert story["canonical"] == {"kind": "Story", "id": "tale"}

    passage = resolve_address(world, "passage/p-start")
    assert passage["resolution_method"] == "exact"
    assert passage["canonical"] == {"kind": "Passage", "id": "p-start"}

    located = locate(world, "tale")
    assert located["destination"]["canonical"] == {"kind": "Story", "id": "tale"}


def test_exact_alias_and_relative_resolution(world: Path) -> None:
    exact = resolve_address(world, "entity/e-nas")
    assert exact["resolution_method"] == "exact"
    assert exact["canonical"] == {"kind": "Entity", "id": "e-nas"}
    assert exact["address"].endswith("/entity/e-nas")

    alias = resolve_address(world, "entity/storage box")
    assert alias["resolution_method"] == "alias"
    assert alias["canonical"]["id"] == "e-nas"

    missing = resolve_address(world, "entity/does-not-exist")
    assert missing["resolution_method"] == "unresolved"
    assert missing["canonical"] is None

    scoped = resolve_address(world, "entity/e-backup", current=exact["address"])
    assert scoped["resolution_method"] == "exact"
    assert scoped["navigational_context"]["scoped"] is True
    assert scoped["canonical"]["id"] == "e-backup"
    assert scoped["world_id"] == exact["world_id"]


def test_ambiguous_address_is_not_selected(world: Path) -> None:
    for name in ("left", "right"):
        record = read_json(world / "entities" / "e-nas.json")
        record["id"] = f"e-box-{name}"
        record["label"] = name
        record["normalized_label"] = name
        record["aliases"] = ["shared-box"]
        write_json(world / "entities" / f"{record['id']}.json", record)
    resolved = resolve_address(world, "entity/shared-box")
    assert resolved["resolution_method"] == "ambiguous"
    assert resolved["canonical"] is None
    assert len(resolved["alternatives"]) == 2


def test_invalid_address_and_cross_world_isolation(tmp_path: Path, world: Path) -> None:
    with pytest.raises(AddressError):
        resolve_address(world, "../entities/e-nas")
    with pytest.raises(AddressError):
        resolve_address(world, "world://bad id/entity/e-nas")
    other = init_world(tmp_path / "other", name="Other World", description="A second world")
    other_id = read_json(other / "world.json")["id"]
    crossed = resolve_address(world, f"world://{other_id}/entity/e-nas")
    assert crossed["resolution_method"] == "cross_world"
    assert crossed["canonical"] is None


def test_identity_survives_a_new_construct(world: Path) -> None:
    before = resolve_address(world, "entity/e-nas")
    write_json(
        world / "proposals" / "proposal-later.json",
        {
            "id": "proposal-later",
            "kind": "Proposal",
            "contract_version": "1.0.0",
            "created_at": "2026-01-01T00:00:00Z",
            "status": "accepted",
            "title": "Later grouping",
            "proposal_type": "semantic_construct",
            "approach": "Organizational interpretation added after the entity existed.",
            "evidence_ids": ["ev-media"],
            "body": {
                "label": "Storage",
                "kind": "system",
                "member_entity_ids": ["e-nas", "e-backup"],
                "supporting_evidence_ids": ["ev-media"],
            },
        },
    )
    after = resolve_address(world, "entity/e-nas")
    assert after["canonical"] == before["canonical"]
    assert any(item["id"] == "proposal-later" for item in after["coordinates"]["structural"])


def test_traverse_direction_cycle_filter_and_ranking(world: Path) -> None:
    outgoing = traverse(world, "entity/e-nas", depth=1, direction="outgoing")
    assert {step["to_id"] for path in outgoing["path"] for step in path["steps"]} == {"e-backup"}
    incoming = traverse(world, "entity/e-nas", depth=1, direction="incoming", relationship_types=["depends_on"])
    assert {step["to_id"] for path in incoming["path"] for step in path["steps"]} == {"e-plex"}
    walked = traverse(world, "entity/e-router", depth=3)
    assert any(note.startswith("cycle") for note in walked["uncertainty"])
    for path in walked["path"]:
        assert path["score_reasons"]
        assert all(step["reason"] for step in path["steps"])
    no_evidence = traverse(world, "entity/e-nas", depth=1, require_evidence=True)
    assert no_evidence["path"]
    record = read_json(world / "relationships" / "r-nas-backup.json")
    record["status"] = "rejected"
    write_json(world / "relationships" / "r-nas-backup.json", record)
    filtered = traverse(world, "entity/e-nas", depth=1, direction="outgoing")
    assert filtered["path"] == []
    assert any(item["reason"] == "status rejected excluded" for item in filtered["excluded"])


def test_focus_reports_exclusions_and_keeps_history(world: Path) -> None:
    expanded = expand(world, "entity/e-nas", direction="related", depth=1)
    assert "e-backup" in expanded["scope"]["added"]["entity_ids"]
    assert expanded["scope"]["applied"] is False
    budget = expand(world, "entity/e-nas", direction="related", depth=1, token_budget=1)
    assert budget["excluded"]
    assert any("token budget" in item["reason"] for item in budget["excluded"])
    before = (world / "entities" / "e-nas.json").read_bytes()
    focused = focus(world, "entity/e-plex", "entity/e-nas")
    assert focused["discovered"][0]["id"] == "e-nas"
    assert (world / "entities" / "e-nas.json").read_bytes() == before


def test_compare_does_not_treat_omission_as_conflict(world: Path) -> None:
    result = compare(world, "entity/e-nas", "entity/e-backup")
    assert "e-nas" in result["scope"]["left_only_entities"]
    assert "e-backup" in result["scope"]["right_only_entities"]
    assert all(item["reason"] == "present on one side only" for item in result["scope"]["omissions"])
    assert "a-backup-failing" not in {item["id"] for item in result["scope"]["omissions"]}
    nightly = next(
        item
        for item in result["scope"]["conflicting_assertions"]
        if "a-backup-nightly" in (item["left"], item["right"])
    )
    assert nightly["reason"] == "declared conflicts_with"


def test_simulation_branches_without_touching_parent_or_entities(world: Path) -> None:
    from worldgen.navigation import materialize_context

    made = materialize_context(
        world,
        purpose="Home network",
        entity_ids=["e-nas"],
        register_name="Home network",
        prepare=True,
    )
    parent_path = world / "context_registry" / f"{made['registry_context_id']}.json"
    parent_bytes = parent_path.read_bytes()
    entity_bytes = (world / "entities" / "e-nas.json").read_bytes()
    branch = simulate(
        world, made["registry_context_id"], "The primary NAS is unavailable", expires_at="2026-12-31T00:00:00Z"
    )
    assert branch["scope"]["reality"] == "hypothetical"
    assert branch["scope"]["expires_at"] == "2026-12-31T00:00:00Z"
    assert parent_path.read_bytes() == parent_bytes
    assert (world / "entities" / "e-nas.json").read_bytes() == entity_bytes
    stored = read_json(world / "context_registry" / f"{branch['scope']['branch_id']}.json")
    assert stored["reality"] == "hypothetical"
    assert stored["lineage"]["parent_id"] == made["registry_context_id"]


def test_session_resume_uses_events_not_a_transcript(world: Path) -> None:
    session = start_session(world, task="Inspect storage", agent="agent-a", start="entity/e-nas")
    other = branch_session(world, session["id"], task="Inspect storage elsewhere")
    assert other["parent_session_id"] == session["id"]
    located = locate(world, "entity/e-backup")
    remember(world, session["id"], located)
    checkpoint_session(world, session["id"], note="at the backup job")
    completed = complete_session(world, session["id"])
    assert completed["status"] == "completed"
    resumed = resume_session(world, session["id"])
    assert resumed["session"]["status"] == "active"
    assert resumed["replay"]["current_address"].endswith("/entity/e-backup")
    retire_session(world, session["id"])
    with pytest.raises(ValueError):
        resume_session(world, session["id"])


def test_model_suggestions_are_checked_and_optional(world: Path) -> None:
    def broken(_prompt: str) -> dict:
        raise RuntimeError("offline")

    fallback = locate(world, "NAS", completer=broken)
    assert fallback["execution"]["strategy"] == "deterministic_fallback"
    assert fallback["destination"]["canonical"]["id"] == "e-nas"

    def messy(_prompt: str) -> dict:
        return {
            "candidates": [
                {"type": "entity", "id": "does-not-exist", "reason": "guess"},
                "nope",
                {"type": "entity", "id": "e-ups", "reason": "nearby"},
            ]
        }

    mixed = locate(world, "NAS", completer=messy)
    assert mixed["destination"]["canonical"]["id"] == "e-nas"
    assert any(item.get("reason") == "unknown id" for item in mixed["excluded"])
    assert mixed["execution"]["deterministic"] is False

    plain = locate(world, "NAS")
    assert plain["execution"]["deterministic"] is True


def test_navigation_records_stay_out_of_canonical_indexes(world: Path) -> None:
    report = run_scenario(world)
    errors = validate_world(world)
    assert errors == []
    rebuild_index(world)
    import sqlite3

    conn = sqlite3.connect(world / "indexes" / "sqlite" / "world.db")
    kinds = {row[0] for row in conn.execute("select distinct kind from records")}
    conn.close()
    assert "navigation_session" not in kinds
    exported = json.dumps(canonical_to_jsonld(world))
    assert report["session_id"] not in exported
    assert "a-backup-failing" in exported


def test_backup_investigation_scenario(world: Path) -> None:
    report = run_scenario(world)
    assert report["located_id"] == "e-nas"
    assert report["alias_id"] == "e-nas"
    assert report["relative_method"] == "exact"
    assert report["relative_scoped"] is True
    assert "e-backup" in report["traverse_targets"]
    assert report["traverse_reasons"]
    assert "high" in report["reflection_priorities"]
    assert "e-nas" in report["focused_entities"] and "e-backup" in report["focused_entities"]
    assert any(item not in report["focused_entities"] for item in report["focused_excluded"])
    assert report["preparation_status"] == "prepared"
    assert report["cache_status"] == "absent"
    assert report["branch_reality"] == "hypothetical"
    assert report["completed_status"] == "completed"
    assert report["resumed_status"] == "active"
    assert "a-backup-failing" in report["relevant_changes"]
    assert report["needs_refresh"] is True
    assert report["registry_stale"] is False
    assert report["new_assertion_omission"]
    assert report["new_assertion_in_conflicts"] is False
    assert report["replay_questions"] == ["Is the backup destination healthy?"]
    text = narrative(report)
    assert "omission" in text
    assert report["session_id"] in text


def test_navigate_traverse_cli_include_co_occurrence(world: Path) -> None:
    """CLI traverse exposes the co-occurrence opt-in that the engine already supports.

    Regression: home-network's only relationships are co_occurrence basis, so without
    the flag CLI traversal walked zero paths everywhere.
    """
    runner = CliRunner()
    default = runner.invoke(main, ["navigate", "traverse", str(world), "entity/e-backup", "--depth", "2", "--json"])
    assert default.exit_code == 0, default.output
    opted = runner.invoke(
        main,
        ["navigate", "traverse", str(world), "entity/e-backup", "--depth", "2", "--include-co-occurrence", "--json"],
    )
    assert opted.exit_code == 0, opted.output
    default_paths = json.loads(default.output)["path"]
    opted_paths = json.loads(opted.output)["path"]
    assert len(opted_paths) > len(default_paths), "--include-co-occurrence must walk more paths"
    co_steps = [
        step for item in opted_paths for step in item["steps"] if step.get("relationship_id") == "r-backup-proxmox-co"
    ]
    assert co_steps, "the fixture's co_occurrence relationship must appear when opted in"


def test_navigate_cli_resolve_and_demo(world: Path) -> None:
    runner = CliRunner()
    resolved = runner.invoke(main, ["navigate", "resolve", str(world), "entity/e-nas", "--json"])
    assert resolved.exit_code == 0
    assert json.loads(resolved.output)["canonical"]["id"] == "e-nas"
    missing = runner.invoke(main, ["navigate", "resolve", str(world), "entity/missing"])
    assert missing.exit_code == 2
    started = runner.invoke(
        main,
        ["navigate", "session", "start", str(world), "--task", "Look at storage", "--json"],
    )
    assert started.exit_code == 0
    assert json.loads(started.output)["task"] == "Look at storage"
    demo = runner.invoke(main, ["navigate", "demo", str(world)])
    assert demo.exit_code == 0, demo.output
    assert "Located e-nas" in demo.output
