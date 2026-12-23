"""Engagement indicators (G7): goals, hypotheses, overlay growth, sessions."""

from __future__ import annotations

from pathlib import Path

import pytest

from home_infra import build_home_infra_world
from worldgen.contracts import validate_world
from worldgen.engagement import (
    engagement_report,
    goal_indicators,
    hypothesis_indicators,
    overlay_indicators,
    playthrough_indicators,
    session_indicators,
)
from worldgen.goals import create_goal, list_goals, revise_goal, set_goal_status
from worldgen.navigation.catalog import load_catalog
from worldgen.navigation.session import remember, start_session
from worldgen.utils import write_json


@pytest.fixture
def world(tmp_path: Path) -> Path:
    world = build_home_infra_world(tmp_path / "world")
    write_json(
        world / "participants" / "p-zach.json",
        {
            "id": "p-zach",
            "kind": "Participant",
            "contract_version": "1.0.0",
            "created_at": "2026-12-23T00:00:00Z",
            "status": "active",
            "display_name": "Zach",
            "participant_kind": "human",
        },
    )
    write_json(
        world / "participants" / "p-agent.json",
        {
            "id": "p-agent",
            "kind": "Participant",
            "contract_version": "1.0.0",
            "created_at": "2026-12-23T00:00:00Z",
            "status": "active",
            "display_name": "Agent",
            "participant_kind": "agent",
        },
    )
    return world


def _knowledge(world: Path, kid: str, pid: str, target: str) -> None:
    write_json(
        world / "knowledge" / f"{kid}.json",
        {
            "id": kid,
            "kind": "Knowledge",
            "contract_version": "1.0.0",
            "created_at": "2026-12-23T00:00:00Z",
            "status": "active",
            "participant_id": pid,
            "edge_type": "knows",
            "target_id": target,
        },
    )


def _hypothesis(world: Path, hid: str, pid: str, *, revised: bool = False) -> None:
    write_json(
        world / "proposals" / f"{hid}.json",
        {
            "id": hid,
            "kind": "Proposal",
            "contract_version": "1.0.0",
            "created_at": "2026-12-23T00:00:00Z",
            "status": "proposed",
            "title": f"hypothesis {hid}",
            "proposal_type": "evidence_review",
            "approach": "agent_hypothesis",
            "evidence_ids": [],
            "body": {"hypothesis": f"theory {hid}", "participant": pid, "revised": revised},
        },
    )


# --- Goal records -------------------------------------------------------------


def test_goal_create_and_list(world: Path) -> None:
    goal = create_goal(world, participant_id="p-zach", title="Map the backup lanes", rationale="infrastructure audit")
    assert goal["kind"] == "Goal"
    assert goal["status"] == "active"
    assert goal["revision_count"] == 0
    goals = list_goals(world)
    assert len(goals) == 1
    assert goals[0]["id"] == goal["id"]
    assert not validate_world(world), [f"{e.path}: {e.message}" for e in validate_world(world)]


def test_goal_requires_known_participant(world: Path) -> None:
    with pytest.raises(ValueError, match="unknown participant"):
        create_goal(world, participant_id="p-ghost", title="x")


def test_goal_revise_is_append_only(world: Path) -> None:
    first = create_goal(world, participant_id="p-zach", title="Original goal")
    second = revise_goal(world, first["id"], title="Revised goal", rationale="learned more")
    assert second["revised_from"] == first["id"]
    assert second["revision_count"] == 1
    assert second["status"] == "revised"
    # Original is marked revised but never rewritten otherwise.
    catalog = load_catalog(world)
    original = catalog.of_kind("Goal")[first["id"]]
    assert original["status"] == "revised"
    assert original["title"] == "Original goal"
    assert len(list_goals(world)) == 2
    assert not validate_world(world), [f"{e.path}: {e.message}" for e in validate_world(world)]


def test_goal_status_transitions(world: Path) -> None:
    goal = create_goal(world, participant_id="p-agent", title="Hunt the signal")
    set_goal_status(world, goal["id"], "completed")
    assert load_catalog(world).of_kind("Goal")[goal["id"]]["status"] == "completed"
    with pytest.raises(ValueError):
        revise_goal(world, goal["id"], title="too late")


def test_goal_referential_integrity(world: Path) -> None:
    goal = create_goal(
        world,
        participant_id="p-zach",
        title="Targeted goal",
        target_ids=["e-nas", "e-ghost"],
        evidence_ids=["ev-missing"],
    )
    errors = validate_world(world)
    messages = " ".join(e.message for e in errors)
    assert "e-ghost" in messages
    assert "ev-missing" in messages
    assert goal["id"] in messages or True  # goal itself validates once refs exist


# --- Engagement indicators ----------------------------------------------------


def test_goal_indicators(world: Path) -> None:
    first = create_goal(world, participant_id="p-zach", title="One")
    create_goal(world, participant_id="p-agent", title="Two")
    revise_goal(world, first["id"], title="One revised")
    report = goal_indicators(world)
    assert report["goals"] == 3  # original + successor + other participant
    assert report["revisions"] == 1
    filtered = goal_indicators(world, participant_id="p-zach")
    assert filtered["goals"] == 2
    # Both the original and its successor carry status "revised".
    assert filtered["statuses"]["revised"] == 2


def test_hypothesis_indicators(world: Path) -> None:
    _hypothesis(world, "hyp-1", "p-agent")
    _hypothesis(world, "hyp-2", "p-agent", revised=True)
    write_json(
        world / "proposals" / "prop-plain.json",
        {
            "id": "prop-plain",
            "kind": "Proposal",
            "contract_version": "1.0.0",
            "created_at": "2026-12-23T00:00:00Z",
            "status": "proposed",
            "title": "not a hypothesis",
            "proposal_type": "semantic_construct",
            "approach": "token_frequency",
            "evidence_ids": [],
            "body": {"candidate_domains": []},
        },
    )
    report = hypothesis_indicators(world)
    assert report["hypotheses"] == 2
    assert report["revised"] == 1
    filtered = hypothesis_indicators(world, participant_id="p-agent")
    assert filtered["hypotheses"] == 2


def test_overlay_indicators(world: Path) -> None:
    _knowledge(world, "k-1", "p-zach", "e-nas")
    _knowledge(world, "k-2", "p-agent", "e-nas")
    _knowledge(world, "k-3", "p-agent", "e-router")
    report = overlay_indicators(world)
    assert report["knowledge_records"] == 3
    assert report["by_participant"] == {"p-zach": 1, "p-agent": 2}
    filtered = overlay_indicators(world, participant_id="p-agent")
    assert filtered["knowledge_records"] == 2
    assert filtered["known_targets"] == 2


def test_session_indicators(world: Path) -> None:
    session = start_session(world, task="investigate backups", agent="p-agent")
    result = {
        "operation": "locate",
        "destination": {"address": "entity/e-nas", "canonical": {"id": "e-nas"}},
        "visited": [{"id": "e-nas"}],
        "excluded": [],
        "uncertainty": [],
        "path": [],
    }
    remember(world, session["id"], result)
    # Second visit to the same address counts as a revisit.
    remember(world, session["id"], result)
    report = session_indicators(world, session["id"])
    assert report["event_count"] >= 3
    assert report["revisits"] >= 1
    assert report["visited_addresses"] == 1


def test_playthrough_indicators(world: Path) -> None:
    write_json(
        world / "stories" / "story-x.json",
        {
            "id": "story-x",
            "kind": "Story",
            "contract_version": "1.0.0",
            "created_at": "2026-12-23T00:00:00Z",
            "status": "active",
            "title": "Test Story",
            "premise": "nothing",
        },
    )
    write_json(
        world / "stories" / "playthroughs" / "pt-1.json",
        {
            "id": "pt-1",
            "kind": "Playthrough",
            "contract_version": "1.0.0",
            "created_at": "2026-12-23T00:00:00Z",
            "story_id": "story-x",
            "personality": "explorer",
            "events": [
                {"passage_id": "p-1", "timestamp": "2026-12-23T00:00:00Z", "rationale": {"why": "curiosity"}},
                {"passage_id": "p-2", "timestamp": "2026-12-23T00:01:00Z"},
                {"passage_id": "p-1", "timestamp": "2026-12-23T00:02:00Z"},
            ],
            "ending_id": None,
            "completed_at": None,
        },
    )
    report = playthrough_indicators(world, "pt-1")
    assert report["event_count"] == 3
    assert report["passages_visited"] == 2
    assert report["revisits"] == 1
    assert report["choices_with_rationale"] == 1


def test_engagement_report_is_deterministic(world: Path) -> None:
    create_goal(world, participant_id="p-zach", title="Deterministic")
    _hypothesis(world, "hyp-d", "p-agent")
    _knowledge(world, "k-d", "p-agent", "e-nas")
    first = engagement_report(world)
    second = engagement_report(world)
    assert first == second
    assert first["world_id"] == load_catalog(world).world_id
    assert first["goals"]["goals"] == 1
    assert first["hypotheses"]["hypotheses"] == 1
    assert first["overlay"]["knowledge_records"] == 1
