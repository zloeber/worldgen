from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from home_infra import FIXTURE_DIR, build_home_infra_world, load_answers, load_seed
from worldgen import characterize, constructs, models
from worldgen.cli import main
from worldgen.contracts import validate_world
from worldgen.recipes import run_recipe
from worldgen.utils import read_json

ENV = {"WORLDGEN_MODEL": "", "WORLDGEN_MODEL_API_BASE": "", "OLLAMA_API_BASE": "", "OPENAI_API_BASE": ""}
TASK = "Plex is down: restore the media library from the NAS backup"


@pytest.fixture(autouse=True)
def _no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any attempt to reach a model fails loudly; the whole workflow must be deterministic."""

    def _refuse(*_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("no model call is allowed in the home-infra workflow")

    for module in (models, characterize, constructs):
        if hasattr(module, "complete_with_litellm"):
            monkeypatch.setattr(module, "complete_with_litellm", _refuse)


def _cli(*args: str) -> Any:
    result = CliRunner().invoke(main, list(args), env=ENV)
    assert result.exit_code == 0, result.output
    return result


def _json(*args: str) -> Any:
    return json.loads(_cli(*args).output)


def test_fixture_world_is_valid_and_rich(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "w")
    assert validate_world(world) == []
    seed = load_seed()
    for folder, key in [
        ("entities", "entities"),
        ("relationships", "relationships"),
        ("observations", "observations"),
        ("evidence", "evidence"),
        ("assertions", "assertions"),
    ]:
        assert len(list((world / folder).glob("*.json"))) == len(seed[key]) > 3
    bases = {read_json(p)["relationship_basis"] for p in (world / "relationships").glob("*.json")}
    assert bases == {"explicit", "co_occurrence"}
    statuses = {read_json(p)["status"] for p in (world / "assertions").glob("*.json")}
    assert {"candidate", "conflicting", "accepted"} <= statuses
    assert "definition" not in read_json(world / "world.json")


def test_characterize_template_constructs_context_end_to_end(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "w")
    path = str(world)
    answers = FIXTURE_DIR / "answers.json"
    assert load_answers()["agent_constraints"]

    # 1. characterize: a proposal first; world.json is untouched until a human accepts it.
    proposed = _json("characterize", path, "--answers-json", str(answers))
    assert proposed["status"] == "proposed"
    assert "definition" not in read_json(world / "world.json")
    assert CliRunner().invoke(main, ["definition", "show", path]).exit_code != 0
    accepted = _json("review", "accept", path, proposed["proposal_id"], "--note", "reviewed")
    assert accepted["status"] == "accepted"
    definition = _json("definition", "show", path)
    assert definition["purpose"].startswith("Model my home lab")
    assert definition["agent_constraints"] == load_answers()["agent_constraints"]
    assert definition["template_applications"] == []

    # 2. template: proposal first, then an inspectable, hashed application record.
    applied = _json("template", "apply", path, "home-infrastructure")
    assert applied["status"] == "proposed"
    assert read_json(world / "world.json")["definition"]["template_applications"] == []
    _cli("review", "accept", path, applied["proposal_id"])
    definition = _json("definition", "show", path)
    (application,) = definition["template_applications"]
    assert application["template_id"] == "home-infrastructure"
    assert application["source"] == "bundled"
    assert len(application["content_hash"]) == 64
    assert application["accepted_contributions"]["relationship_types"]
    # the template never overwrote the characterization
    assert definition["purpose"].startswith("Model my home lab")

    # 3. constructs: deterministic proposals over the seeded explicit relationships; nothing is auto-accepted.
    discovered = _json("constructs", "discover", path)["proposal_ids"]
    assert discovered
    listed = _json("constructs", "list", path)
    assert {row["status"] for row in listed} == {"proposed"}
    assert {row["discovery_method"] for row in listed} == {"deterministic"}
    plex_group = next(row for row in listed if row["label"] == "Plex group")
    detail = _json("constructs", "show", path, plex_group["id"])
    members = set(detail["body"]["member_entity_ids"])
    assert {"e-plex", "e-nas", "e-proxmox"} <= members
    assert detail["body"]["supporting_evidence_ids"]
    # re-running discovery is incremental: no duplicate proposals
    assert _json("constructs", "discover", path)["proposal_ids"] == []

    # 4. compile context before accepting constructs: unreviewed constructs stay out.
    before = _json("context", "compile", path, TASK)
    assert before["counts"]["constructs"] == 0

    _cli("review", "accept", path, plex_group["id"])
    assert [r["id"] for r in _json("constructs", "list", path, "--status", "accepted")] == [plex_group["id"]]

    # 5. compile context for the sysadmin task.
    summary = _json("context", "compile", path, TASK)
    assert summary["counts"]["constructs"] == 1
    ctx = read_json(world / "contexts" / f"{summary['context_id']}.json")
    markdown = (world / summary["markdown_path"]).read_text(encoding="utf-8")

    assert ctx["construct_ids"] == [plex_group["id"]]
    assert {"e-plex", "e-nas", "e-backup", "e-proxmox"} <= set(ctx["entity_ids"])
    assert "e-router" not in ctx["entity_ids"]  # unrelated infrastructure stays out
    assert ctx["agent_constraints"] == load_answers()["agent_constraints"]
    assert ctx["world_definition"]["purpose"].startswith("Model my home lab")
    assert "Never reboot the NAS without asking" in markdown

    # provenance and uncertainty survive: conflicting backup claims are shown side by side, never merged.
    assert {"a-backup-nightly", "a-backup-weekly"} <= set(ctx["assertion_ids"])
    assert ctx["conflicts"] == [{"assertion_ids": ["a-backup-nightly", "a-backup-weekly"], "counterparts_omitted": []}]
    statuses = {a["id"]: a["status"] for a in ctx["assertions"]}
    assert statuses["a-backup-nightly"] == statuses["a-backup-weekly"] == "conflicting"
    assert statuses["a-plex-media"] == "accepted"
    assert {"ev-media", "ev-backup"} <= set(ctx["evidence_ids"])
    assert "## Conflicts" in markdown and "candidate" in markdown and "Plex stores its media library" in markdown
    assert any(
        r["id"] == "r-backup-proxmox-co" and r["relationship_basis"] == "co_occurrence" for r in ctx["relationships"]
    )

    # the same state compiles to the same artifact, and the world stays contract-valid.
    assert _json("context", "compile", path, TASK)["context_id"] == summary["context_id"]
    assert validate_world(world) == []
    shown = _cli("context", "show", path, summary["context_id"], "--format", "markdown").output
    assert shown == markdown


def test_recipe_path_matches_services_without_network(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "w")
    for recipe_id, inputs in [
        ("characterize-world", {"answers": load_answers()}),
        ("apply-template", {"template_id": "home-infrastructure"}),
        ("discover-constructs", {}),
        ("compile-context", {"purpose": TASK}),
    ]:
        execution = run_recipe(world, recipe_id, inputs)
        assert execution["status"] == "completed", (recipe_id, execution.get("failure"))
    # recipes only propose: the definition is absent until the proposals are accepted.
    assert "definition" not in read_json(world / "world.json")
    assert validate_world(world) == []
