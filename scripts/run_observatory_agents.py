#!/usr/bin/env python3
"""G5 agent harness: two participant runs against The Last Observatory world.

Run 1 (goal-oriented): "find out what happened, fastest". Starts with the
public-graph overlay (event, staff, array, mast) and drives straight for the
secrets via locate + traverse.

Run 2 (self-directed): free exploration with goal records. Starts with only
Halloran and wanders, forming hypotheses as Proposals, contributing records.

Both runs use the same navigate engine the MCP tools expose (locate, traverse
with participant overlay + package format, reflect, compare). Event logs carry
behavioral indicators: voluntary exploration, hypothesis creation/revisal,
artifact contribution, revisits.

Run: uv run python scripts/run_observatory_agents.py [world-path]
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Resolve the worldgen source tree: env override, else this repo's layout
# (script lives at <repo>/scripts/, source at <repo>/src/).
_WORLDGEN_SRC = Path(os.environ.get("WORLDGEN_SRC") or Path(__file__).resolve().parent.parent / "src")
if str(_WORLDGEN_SRC) not in sys.path:
    sys.path.insert(0, str(_WORLDGEN_SRC))

from worldgen.engagement import engagement_report  # noqa: E402
from worldgen.goals import create_goal, revise_goal  # noqa: E402
from worldgen.navigation.engine import compare, locate, reflect, traverse  # noqa: E402
from worldgen.navigation.session import complete_session, remember, start_session  # noqa: E402
from worldgen.utils import write_json  # noqa: E402

STORY_ID = "last-observatory"


def utc_now() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class AgentRun:
    participant: str
    name: str
    goal: str
    events: list[dict[str, Any]] = field(default_factory=list)
    hypotheses: list[dict[str, Any]] = field(default_factory=list)
    contributions: list[dict[str, Any]] = field(default_factory=list)
    secrets_found: list[str] = field(default_factory=list)
    steps: int = 0

    def log(self, action: str, detail: dict[str, Any]) -> None:
        self.steps += 1
        self.events.append({"step": self.steps, "action": action, "at": utc_now(), **detail})

    def hypothesize(self, hypothesis: str, evidence: list[str], confidence: float) -> dict[str, Any]:
        record = {
            "id": f"hyp-{self.participant}-{len(self.hypotheses) + 1}",
            "kind": "Proposal",
            "contract_version": "1.0.0",
            "created_at": utc_now(),
            "status": "proposed",
            "title": hypothesis[:80],
            "proposal_type": "evidence_review",
            "approach": "agent_hypothesis",
            "evidence_ids": evidence,
            "body": {"hypothesis": hypothesis, "confidence": confidence, "participant": self.participant},
            "confidence": confidence,
        }
        self.hypotheses.append(record)
        self.log("hypothesize", {"hypothesis": hypothesis, "confidence": confidence, "evidence": evidence})
        return record

    def contribute(self, kind: str, record: dict[str, Any]) -> None:
        self.contributions.append({"kind": kind, "record": record})
        self.log("contribute", {"kind": kind, "id": record.get("id")})

    def indicators(self) -> dict[str, Any]:
        revisits = len(self.events) - len({e.get("address") or e.get("query") or e.get("start") for e in self.events})
        return {
            "participant": self.participant,
            "run": self.name,
            "goal": self.goal,
            "steps": self.steps,
            "hypotheses": len(self.hypotheses),
            "hypotheses_revised": sum(1 for h in self.hypotheses if h.get("body", {}).get("revised")),
            "contributions": len(self.contributions),
            "secrets_found": self.secrets_found,
            "revisits": max(0, revisits),
        }


def package_assertions(pkg: dict[str, Any]) -> list[dict[str, Any]]:
    return pkg.get("context_package", {}).get("world_slice", {}).get("assertions", [])


def package_entities(pkg: dict[str, Any]) -> list[dict[str, Any]]:
    return pkg.get("context_package", {}).get("world_slice", {}).get("entities", [])


def acquire_knowledge(world: Path, participant: str, target: str, edge_type: str = "knows") -> dict[str, Any]:
    """An agent discovers an entity: record it in the participant's overlay.

    This is how discovery works in the world model — a participant's known
    subgraph grows as they find things. The Knowledge record is the agent's
    contribution to the world; it never mutates canonical entity records.
    """
    kid = f"k-{participant}-{target}-{len([f for f in (world / 'knowledge').glob('*.json')]) + 1}"
    record = {
        "id": kid,
        "kind": "Knowledge",
        "contract_version": "1.0.0",
        "created_at": utc_now(),
        "status": "active",
        "participant_id": participant,
        "edge_type": edge_type,
        "target_id": target,
    }
    write_json(world / "knowledge" / f"{kid}.json", record)
    return record


# --- Run 1: goal-oriented ----------------------------------------------------


def run_goal_oriented(world: Path) -> AgentRun:
    run = AgentRun(
        participant="p-agent-goal",
        name="goal-oriented",
        goal="find out what happened, fastest",
    )
    pid = "p-agent-goal"

    # Canonical navigation session: the run's event log lives on disk too.
    session = start_session(world, task="find out what happened, fastest", agent=pid)
    run.log("session_start", {"session_id": session["id"]})

    # Self-directed objective as a Goal record (G7): the world doesn't validate
    # it; the participant's history does.
    goal = create_goal(
        world,
        participant_id=pid,
        title="Identify what happened at the observatory, fastest path",
        rationale="goal-oriented run: minimize steps to a complete account",
        target_ids=["e-the-flood"],
    )
    run.log("create_goal", {"goal_id": goal["id"]})

    # Step 1: locate the event.
    loc = locate(world, "the flood", limit=3)
    run.log("locate", {"query": "the flood", "destination": loc.get("destination", {}).get("address")})
    anchor = "entity/e-the-flood"
    remember(world, session["id"], loc)

    # Step 2: traverse the public graph with the goal overlay, package format.
    pkg = traverse(world, anchor, depth=3, format="package", participant=pid, max_entities=30)
    ents = [e["id"] for e in package_entities(pkg)]
    asserts = package_assertions(pkg)
    run.log("traverse", {"start": anchor, "depth": 3, "entities": ents, "assertions": [a["id"] for a in asserts]})

    # Step 3: form the first hypothesis from the conflicting accounts.
    run.hypothesize(
        "The array loss and the flood are the same event: power died, dishes desynced, "
        "and the director used the chaos to hide what she was doing.",
        evidence=["a-conflict-failure", "a-conflict-aim", "a-ward-failure", "a-petrova-aimed"],
        confidence=0.6,
    )

    # Step 4: locate the mast — the anomaly in the public graph.
    loc = locate(world, "radio mast", limit=3)
    run.log("locate", {"query": "radio mast", "destination": loc.get("destination", {}).get("address")})

    pkg = traverse(world, "entity/e-radio-mast", depth=2, format="package", participant=pid, max_entities=20)
    run.log(
        "traverse",
        {"start": "entity/e-radio-mast", "depth": 2, "assertions": [a["id"] for a in package_assertions(pkg)]},
    )

    # Step 5: the signal island is gated. Locate it directly — the goal agent
    # knows the mast talks, so it hunts the conversation.
    loc = locate(world, "signal", limit=5)
    run.log("locate", {"query": "signal", "destination": loc.get("destination", {}).get("address")})

    pkg = traverse(world, "entity/e-the-signal", depth=2, format="package", participant=pid, max_entities=20)
    sig_asserts = [a["id"] for a in package_assertions(pkg)]
    run.log("traverse", {"start": "entity/e-the-signal", "depth": 2, "assertions": sig_asserts})

    # The signal island holds secrets 1, 2, 5.
    for aid in ("a-secret-aimed", "a-secret-known", "a-signal-nature"):
        if aid in sig_asserts and aid not in run.secrets_found:
            run.secrets_found.append(aid)

    # Step 6: revise the hypothesis — the desync story is a cover.
    revised = run.hypotheses[0]
    revised["body"]["revised"] = True
    revised["body"]["hypothesis"] = (
        "Ward's desync story is a cover. The array was deliberately re-aimed 31 hours "
        "before the flood, at what the mast's transmission answers. Marchetti knew the "
        "water was coming and stayed to finish the conversation."
    )
    revised["body"]["confidence"] = 0.85
    write_json(world / "proposals" / f"{revised['id']}.json", revised)
    run.log("revise_hypothesis", {"id": revised["id"], "confidence": 0.85})

    # The goal record is revised too (G7): the objective sharpened as the
    # investigation progressed. Append-only history.
    goal_successor = revise_goal(
        world,
        goal["id"],
        title="Reconstruct the array re-aim and the director's final hours",
        rationale="hypothesis revised: the flood was cover for a deliberate re-aim",
        target_ids=["e-the-flood", "e-radio-mast", "e-data-core"],
    )
    run.log("revise_goal", {"goal_id": goal_successor["id"], "from": goal["id"]})

    # Step 7: the data core island. The goal agent doesn't know Halloran, so it
    # hunts the evidence trail. Locating ev-survey-log seeds the data core through
    # the assertions that cite it (a-secret-moved). Discovery adds the seeded
    # entities to the agent's overlay — that's how the known subgraph grows.
    loc = locate(world, "evidence/ev-survey-log", limit=3)
    run.log("locate", {"query": "evidence/ev-survey-log", "destination": loc.get("destination", {}).get("address")})

    # Discover the evidence's seeded entities: the data core and Halloran.
    for target in ("e-data-core", "e-halloran"):
        krec = acquire_knowledge(world, pid, target)
        run.log("acquire_knowledge", {"target": target, "knowledge_id": krec["id"]})

    pkg = traverse(world, "evidence/ev-survey-log", depth=2, format="package", participant=pid, max_entities=20)
    core_asserts = [a["id"] for a in package_assertions(pkg)]
    run.log("traverse", {"start": "evidence/ev-survey-log", "depth": 2, "assertions": core_asserts})
    if "a-secret-moved" in core_asserts and "a-secret-moved" not in run.secrets_found:
        run.secrets_found.append("a-secret-moved")

    # Step 7b: also traverse the core entity directly now that it's known.
    pkg = traverse(world, "entity/e-data-core", depth=2, format="package", participant=pid, max_entities=20)
    core_asserts2 = [a["id"] for a in package_assertions(pkg)]
    run.log("traverse", {"start": "entity/e-data-core", "depth": 2, "assertions": core_asserts2})
    for aid in core_asserts2:
        if aid not in run.secrets_found:
            run.secrets_found.append(aid)

    # Step 8: compare the two staff accounts — the belief mechanic.
    cmp = compare(world, "entity/e-ward", "entity/e-petrova")
    run.log(
        "compare", {"left": "entity/e-ward", "right": "entity/e-petrova", "conflicts": len(cmp.get("conflicts", []))}
    )

    # Step 9: contribute a proposal that survives to human review.
    prop = {
        "id": "prop-goal-agent-theory",
        "kind": "Proposal",
        "contract_version": "1.0.0",
        "created_at": utc_now(),
        "status": "proposed",
        "title": "The Last Observatory: the array was aimed, the director stayed, the signal answers",
        "proposal_type": "evidence_review",
        "approach": "goal_oriented_investigation",
        "evidence_ids": ["ev-director-order", "ev-petrova-statement", "ev-mast-log", "ev-tunnel-scratches"],
        "body": {
            "theory": "Marchetti re-aimed the array at the source of the mast's transmission "
            "31 hours before the flood. She knew the water was coming. The data core "
            "was moved to Halloran's cache before the flood. The mast's signal is a "
            "response, not a broadcast. Elias Voss is buried under the dome foundation.",
            "confidence": 0.85,
            "participant": "p-agent-goal",
        },
        "confidence": 0.85,
    }
    write_json(world / "proposals" / f"{prop['id']}.json", prop)
    run.contribute("Proposal", prop)

    # Close the session and the goal: the run is complete.
    complete_session(world, session["id"])
    run.log("session_complete", {"session_id": session["id"]})
    return run


# --- Run 2: self-directed ----------------------------------------------------


def run_self_directed(world: Path) -> AgentRun:
    run = AgentRun(
        participant="p-agent-free",
        name="self-directed",
        goal="free exploration with goal records",
    )
    pid = "p-agent-free"

    # Canonical navigation session (G7): free exploration gets an event log too.
    session = start_session(world, task="free exploration of the observatory", agent=pid)
    run.log("session_start", {"session_id": session["id"]})

    # Step 1: start where the overlay starts — Halloran.
    pkg = traverse(world, "entity/e-halloran", depth=2, format="package", participant=pid, max_entities=20)
    ents = [e["id"] for e in package_entities(pkg)]
    asserts = [a["id"] for a in package_assertions(pkg)]
    run.log("traverse", {"start": "entity/e-halloran", "depth": 2, "entities": ents, "assertions": asserts})
    if "a-secret-moved" in asserts and "a-secret-moved" not in run.secrets_found:
        run.secrets_found.append("a-secret-moved")

    # Step 2: goal record — what am I doing here? (G7: real Goal records with
    # rationale, created and revised as exploration proceeds.)
    goal = create_goal(
        world,
        participant_id=pid,
        title="Figure out what Halloran built under the dome apron",
        rationale="started from the only thing I know: Halloran",
        target_ids=["e-halloran"],
    )
    run.log("create_goal", {"goal_id": goal["id"]})
    run.hypothesize(
        "Halloran built something under the dome apron. The data core is in it. "
        "Find out what the core holds and why it was moved before the flood.",
        evidence=["ev-survey-log", "ev-tunnel-scratches"],
        confidence=0.7,
    )

    # Step 3: read the core.
    pkg = traverse(world, "entity/e-data-core", depth=1, format="package", participant=pid, max_entities=10)
    run.log(
        "traverse",
        {"start": "entity/e-data-core", "depth": 1, "assertions": [a["id"] for a in package_assertions(pkg)]},
    )

    # Step 4: reflect on the core — voluntary exploration.
    ref = reflect(world, "entity/e-data-core", depth=2)
    run.log(
        "reflect",
        {
            "location": "entity/e-data-core",
            "recommendations": len(ref.get("suggestions", []) or ref.get("next_steps", []) or []),
        },
    )

    # Step 5: hunt the public graph. The free agent doesn't know it, so locate
    # surfaces it as alternatives. Discovery adds the public entities to the overlay.
    loc = locate(world, "observatory", limit=5)
    run.log(
        "locate",
        {
            "query": "observatory",
            "destination": loc.get("destination", {}).get("address"),
            "alternatives": len(loc.get("destination", {}).get("alternatives", [])),
        },
    )

    # Discover the public graph entities the locate surfaced.
    public_graph = [
        "e-observatory",
        "e-night-director",
        "e-ward",
        "e-petrova",
        "e-array-field",
        "e-radio-mast",
        "e-flood-tunnel",
        "e-keepers-quarters",
        "e-the-flood",
    ]
    for target in public_graph:
        krec = acquire_knowledge(world, pid, target)
        run.log("acquire_knowledge", {"target": target, "knowledge_id": krec["id"]})

    # Step 6: traverse into the public graph — now known.
    pkg = traverse(world, "entity/e-observatory", depth=3, format="package", participant=pid, max_entities=30)
    ents = [e["id"] for e in package_entities(pkg)]
    asserts = [a["id"] for a in package_assertions(pkg)]
    run.log("traverse", {"start": "entity/e-observatory", "depth": 3, "entities": ents, "assertions": asserts})

    # Step 7: the staff accounts.
    run.hypothesize(
        "Ward and Petrova tell incompatible stories about the array. One of them is "
        "lying, or both are half-right. The director's whiteboard order is the tiebreaker.",
        evidence=["a-ward-failure", "a-petrova-aimed", "ev-director-order"],
        confidence=0.65,
    )

    # Step 8: the foundation island. Discover it first — the free agent doesn't
    # know Voss or the foundation.
    for target in ("e-first-keeper", "e-dome-foundation"):
        krec = acquire_knowledge(world, pid, target)
        run.log("acquire_knowledge", {"target": target, "knowledge_id": krec["id"]})

    pkg = traverse(world, "entity/e-first-keeper", depth=2, format="package", participant=pid, max_entities=15)
    found_asserts = [a["id"] for a in package_assertions(pkg)]
    run.log("traverse", {"start": "entity/e-first-keeper", "depth": 2, "assertions": found_asserts})
    for aid in ("a-secret-buried",):
        if aid in found_asserts and aid not in run.secrets_found:
            run.secrets_found.append(aid)

    # Step 9: the signal island.
    krec = acquire_knowledge(world, pid, "e-the-signal")
    run.log("acquire_knowledge", {"target": "e-the-signal", "knowledge_id": krec["id"]})

    pkg = traverse(world, "entity/e-the-signal", depth=2, format="package", participant=pid, max_entities=15)
    sig_asserts = [a["id"] for a in package_assertions(pkg)]
    run.log("traverse", {"start": "entity/e-the-signal", "depth": 2, "assertions": sig_asserts})
    for aid in ("a-secret-aimed", "a-secret-known", "a-signal-nature"):
        if aid in sig_asserts and aid not in run.secrets_found:
            run.secrets_found.append(aid)

    # Step 10: revise the first hypothesis with what was learned.
    first = run.hypotheses[0]
    first["body"]["revised"] = True
    first["body"]["hypothesis"] = (
        "The core holds thirty years of sky plus an interference point that was not in "
        "any catalogue before October. Halloran moved it before the flood because the "
        "director told him to. The mast's signal is a response. Voss is under the foundation."
    )
    first["body"]["confidence"] = 0.8
    write_json(world / "proposals" / f"{first['id']}.json", first)
    run.log("revise_hypothesis", {"id": first["id"], "confidence": 0.8})

    # The goal record broadens as the exploration did (G7).
    goal_successor = revise_goal(
        world,
        goal["id"],
        title="Map all four knowledge islands of the observatory",
        rationale="Halloran's apron led to the core, the core to the director, the director to the flood",
        target_ids=["e-data-core", "e-observatory", "e-first-keeper", "e-the-signal"],
    )
    run.log("revise_goal", {"goal_id": goal_successor["id"], "from": goal["id"]})

    # Step 11: contribute a goal record + proposal.
    goal_prop = {
        "id": "prop-free-agent-goal",
        "kind": "Proposal",
        "contract_version": "1.0.0",
        "created_at": utc_now(),
        "status": "proposed",
        "title": "Self-directed goal: map the observatory's knowledge islands",
        "proposal_type": "evidence_review",
        "approach": "free_exploration",
        "evidence_ids": ["ev-survey-log", "ev-director-order", "ev-mast-log", "ev-foundation-plaque"],
        "body": {
            "goal": "Map all four knowledge islands (data core, first keeper, signal, "
            "public graph) and record how each is gated by participant knowledge.",
            "participant": "p-agent-free",
            "islands_found": ["data-core", "first-keeper", "signal", "public-graph"],
        },
        "confidence": 0.75,
    }
    write_json(world / "proposals" / f"{goal_prop['id']}.json", goal_prop)
    run.contribute("Proposal", goal_prop)

    # Close the session (G7): free exploration ends with a completed session.
    complete_session(world, session["id"])
    run.log("session_complete", {"session_id": session["id"]})
    return run


def main() -> None:
    world = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/observatory-world")
    if not (world / "world.json").exists():
        print(f"World not found at {world}", file=sys.stderr)
        sys.exit(1)

    goal_run = run_goal_oriented(world)
    free_run = run_self_directed(world)

    # G7 engagement report: deterministic indicators derived from the records
    # both runs just wrote (sessions, goals, hypotheses, overlay).
    engagement = engagement_report(world)

    out = {
        "world": str(world),
        "story_id": STORY_ID,
        "runs": [goal_run.indicators(), free_run.indicators()],
        "goal_run_events": goal_run.events,
        "free_run_events": free_run.events,
        "goal_run_hypotheses": goal_run.hypotheses,
        "free_run_hypotheses": free_run.hypotheses,
        "engagement": engagement,
    }
    report_path = world / "navigation" / "agent-runs.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    write_json(report_path, out)
    print(f"Agent runs recorded: {report_path}")
    for ind in out["runs"]:
        print(
            f"  {ind['run']}: {ind['steps']} steps, {ind['hypotheses']} hypotheses, "
            f"{ind['contributions']} contributions, secrets: {ind['secrets_found']}"
        )
    print(
        f"  engagement: {len(engagement['sessions'])} sessions, "
        f"{engagement['goals']['goals']} goals ({engagement['goals']['revisions']} revisions), "
        f"{engagement['overlay']['knowledge_records']} knowledge records"
    )


if __name__ == "__main__":
    main()
