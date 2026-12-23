"""G5 Last Observatory PoC: participant-divergent context packages.

Proves the mission's central success criterion: two participants traversing the
same address receive different context packages, with the difference driven by
their knowledge overlays (secrets surface as exclusions, not as data).
"""

from __future__ import annotations

from pathlib import Path

import pytest
from scripts.build_observatory_world import build_world

from worldgen.contracts import validate_world
from worldgen.epistemics import known_subgraph
from worldgen.navigation.engine import locate, traverse


@pytest.fixture(scope="module")
def world(tmp_path_factory) -> Path:
    return build_world(tmp_path_factory.mktemp("observatory") / "observatory-world")


def test_world_validates(world: Path) -> None:
    errors = validate_world(world)
    assert not errors, [f"{e.path}: {e.message}" for e in errors]


def test_three_participants_registered(world: Path) -> None:
    from worldgen.navigation.catalog import load_catalog

    catalog = load_catalog(world)
    participants = catalog.of_kind("Participant")
    assert set(participants) == {"p-human-player", "p-agent-goal", "p-agent-free"}


def test_knowledge_overlays_diverge(world: Path) -> None:
    from worldgen.navigation.catalog import load_catalog

    catalog = load_catalog(world)
    human = known_subgraph(catalog, "p-human-player")
    goal = known_subgraph(catalog, "p-agent-goal")
    free = known_subgraph(catalog, "p-agent-free")

    # The free agent starts with almost nothing: only Halloran.
    assert free["seeds"] == ["e-halloran"]
    assert set(free["reachable"]) == {"e-halloran", "e-data-core", "e-tunnel-cache"}

    # The goal agent knows the public graph and the signal island (via the mast),
    # but not Halloran or the data-core island.
    assert "e-halloran" not in goal["reachable"]
    assert "e-data-core" not in goal["reachable"]
    assert "e-the-signal" in goal["reachable"]

    # The human player knows the public graph AND Halloran (and through him the
    # cache island) AND the signal island (via the mast), but not the foundation.
    assert "e-halloran" in human["reachable"]
    assert "e-tunnel-cache" in human["reachable"]
    assert "e-the-signal" in human["reachable"]
    assert "e-dome-foundation" not in human["reachable"]


def test_same_address_different_packages(world: Path) -> None:
    """Success criterion: two participants at the same address get different packages."""
    human = traverse(world, "entity/e-observatory", depth=3, format="package", participant="p-human-player")
    goal = traverse(world, "entity/e-observatory", depth=3, format="package", participant="p-agent-goal")

    human_entities = {e["id"] for e in human["context_package"]["world_slice"]["entities"]}
    goal_entities = {e["id"] for e in goal["context_package"]["world_slice"]["entities"]}

    # Both see the public graph from the observatory.
    assert {"e-observatory", "e-night-director", "e-ward", "e-petrova"} <= human_entities
    assert {"e-observatory", "e-night-director", "e-ward", "e-petrova"} <= goal_entities

    # The free agent, starting from the same address, sees nothing: they don't know it.
    free = traverse(world, "entity/e-observatory", depth=3, format="package", participant="p-agent-free")
    assert free["context_package"]["world_slice"]["entities"] == []
    assert any("not known to participant" in e.get("reason", "") for e in free.get("excluded", []))


def test_secret_gating_by_overlay(world: Path) -> None:
    """Secrets surface only for participants whose overlay reaches their subject."""
    # The free agent, at Halloran, immediately holds the moved-core secret.
    free = traverse(world, "entity/e-halloran", depth=2, format="package", participant="p-agent-free")
    free_assertions = {a["id"] for a in free["context_package"]["world_slice"]["assertions"]}
    assert "a-secret-moved" in free_assertions

    # The goal agent, at the observatory, does not hold it (no path to the core island).
    goal = traverse(world, "entity/e-observatory", depth=4, format="package", participant="p-agent-goal")
    goal_assertions = {a["id"] for a in goal["context_package"]["world_slice"]["assertions"]}
    assert "a-secret-moved" not in goal_assertions

    # The signal island secrets ARE reachable by the goal agent and human player
    # (the signal connects to the public mast), but NOT by the free agent at start.
    human = traverse(world, "entity/e-observatory", depth=4, format="package", participant="p-human-player")
    human_assertions = {a["id"] for a in human["context_package"]["world_slice"]["assertions"]}
    assert "a-signal-nature" in human_assertions
    assert "a-secret-aimed" in human_assertions

    # The free agent at the observatory knows nothing — no signal secrets.
    free_obs = traverse(world, "entity/e-observatory", depth=4, format="package", participant="p-agent-free")
    free_obs_assertions = {a["id"] for a in free_obs["context_package"]["world_slice"]["assertions"]}
    assert "a-signal-nature" not in free_obs_assertions

    # The foundation island secret is gated from everyone at start.
    assert "a-secret-buried" not in human_assertions
    assert "a-secret-buried" not in goal_assertions


def test_belief_conflicts_recorded(world: Path) -> None:
    """Belief mechanics: believes edges with contradicted_by, disagreement preserved."""
    from worldgen.navigation.catalog import load_catalog

    catalog = load_catalog(world)
    beliefs = [r for r in catalog.of_kind("Knowledge").values() if r.get("edge_type") == "believes"]
    assert len(beliefs) == 2
    for belief in beliefs:
        assert belief.get("contradicted_by"), f"belief {belief['id']} has no contradicted_by"
        # The contradiction points at a real assertion.
        for cid in belief["contradicted_by"]:
            assert cid in catalog.of_kind("Assertion")


def test_locate_finds_secret_assertion(world: Path) -> None:
    """Discovery path: locating evidence text resolves to the secret assertion."""
    result = locate(world, "survey log")
    assert result["destination"]["type"] == "assertion"
    assert result["destination"]["ident"] == "a-secret-moved"


def test_no_canonical_mutation_by_traversal(world: Path) -> None:
    """Success criterion: participant actions never mutate canonical records."""
    import hashlib

    def digest() -> str:
        h = hashlib.sha256()
        for path in sorted(world.rglob("*.json")):
            if path.name == "agent-runs.json":
                continue
            h.update(path.read_bytes())
        return h.hexdigest()

    before = digest()
    traverse(world, "entity/e-observatory", depth=3, format="package", participant="p-human-player")
    traverse(world, "entity/e-halloran", depth=2, format="package", participant="p-agent-free")
    locate(world, "survey log")
    assert digest() == before


def test_agent_runs_diverge(world: Path) -> None:
    """Success criterion: goal-oriented and self-directed runs discover different secrets."""
    import subprocess
    import sys

    script = Path(__file__).resolve().parent.parent / "scripts" / "run_observatory_agents.py"
    subprocess.run(
        [sys.executable, str(script), str(world)],
        capture_output=True,
        text=True,
        check=True,
    )
    import json

    report = json.loads((world / "navigation" / "agent-runs.json").read_text())
    goal, free = report["runs"]

    # Both runs contribute at least one Proposal that survives to human review.
    assert goal["contributions"] >= 1
    assert free["contributions"] >= 1

    # Both runs create and revise hypotheses.
    assert goal["hypotheses"] >= 1 and goal["hypotheses_revised"] >= 1
    assert free["hypotheses"] >= 1 and free["hypotheses_revised"] >= 1

    # The runs discover different secrets: the goal agent misses the buried keeper
    # (it never discovers the foundation island), the self-directed agent finds all.
    assert "a-secret-buried" not in goal["secrets_found"]
    assert "a-secret-buried" in free["secrets_found"]
    assert set(goal["secrets_found"]) < set(free["secrets_found"])

    # The goal agent's hypothesis was revised from the desync cover story to the
    # deliberate re-aim theory.
    goal_hyps = report["goal_run_hypotheses"]
    assert any(h["body"].get("revised") for h in goal_hyps)
