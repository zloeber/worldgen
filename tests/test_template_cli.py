from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from worldgen.cli import main
from worldgen.recipes import ensure_recipe_catalog, recipe_catalog_by_id, run_recipe
from worldgen.utils import read_json, write_json
from worldgen.world import init_world

TEMPLATE_ID = "home-infrastructure"


def _world(tmp_path: Path) -> Path:
    world_path = tmp_path / "world"
    init_world(world_path, name="Demo World", description="Demo")
    return world_path


def _invoke(*args: str):
    return CliRunner().invoke(main, list(args))


def _proposal(world_path: Path, proposal_id: str) -> dict:
    return read_json(world_path / "proposals" / f"{proposal_id}.json")


def test_template_list(tmp_path: Path) -> None:
    result = _invoke("template", "list", str(_world(tmp_path)))
    assert result.exit_code == 0, result.output
    rows = json.loads(result.output)
    assert any(row["id"] == TEMPLATE_ID and row["version"] == "1.0.0" for row in rows)
    assert all("template" not in row for row in rows)


def test_template_show_latest_and_version(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    result = _invoke("template", "show", str(world_path), TEMPLATE_ID)
    assert result.exit_code == 0, result.output
    shown = json.loads(result.output)
    assert shown["id"] == TEMPLATE_ID
    assert shown["resolution"]["source"] == "bundled"
    pinned = json.loads(_invoke("template", "show", str(world_path), TEMPLATE_ID, "--version", "1.0.0").output)
    assert pinned["version"] == "1.0.0"


def test_template_show_errors_are_clean(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    missing = _invoke("template", "show", str(world_path), "nope")
    assert missing.exit_code != 0
    assert "template not found" in missing.output
    assert "Traceback" not in missing.output
    bad_version = _invoke("template", "show", str(world_path), TEMPLATE_ID, "--version", "9.9.9")
    assert bad_version.exit_code != 0
    assert "template not found" in bad_version.output
    traversal = _invoke("template", "show", str(world_path), "../evil")
    assert traversal.exit_code != 0
    assert "Traceback" not in traversal.output


def test_template_apply_proposes_without_accepting(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    result = _invoke("template", "apply", str(world_path), TEMPLATE_ID)
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "proposed"
    proposal = _proposal(world_path, payload["proposal_id"])
    assert proposal["proposal_type"] == "template_application"
    assert proposal["status"] == "proposed"
    assert "definition" not in read_json(world_path / "world.json")


def test_template_apply_accept_flag(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    result = _invoke("template", "apply", str(world_path), TEMPLATE_ID, "--accept")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "accepted"
    applications = read_json(world_path / "world.json")["definition"]["template_applications"]
    assert [a["template_id"] for a in applications] == [TEMPLATE_ID]


def test_template_apply_contribution_keys(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    result = _invoke(
        "template",
        "apply",
        str(world_path),
        TEMPLATE_ID,
        "--contribution-key",
        "concepts",
        "--contribution-key",
        "relationship_types",
    )
    assert result.exit_code == 0, result.output
    body = _proposal(world_path, json.loads(result.output)["proposal_id"])["body"]
    assert set(body["accepted_contributions"]) == {"concepts", "relationship_types"}
    assert "characterization_questions" in body["proposed_contributions"]


def test_template_apply_errors_are_clean(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    unknown_key = _invoke("template", "apply", str(world_path), TEMPLATE_ID, "--contribution-key", "bogus")
    assert unknown_key.exit_code != 0
    assert "unknown contribution keys" in unknown_key.output
    assert "Traceback" not in unknown_key.output
    missing = _invoke("template", "apply", str(world_path), "nope")
    assert missing.exit_code != 0
    assert "template not found" in missing.output


def test_recipe_catalog_includes_implemented_apply_template(tmp_path: Path) -> None:
    definition = recipe_catalog_by_id(_world(tmp_path))["apply-template"]
    assert definition["version"] == "1.0.0"
    assert definition["implementation_status"] == "implemented"
    assert definition["inputs"]["required"] == ["template_id"]
    assert definition["inputs"]["optional"] == ["version", "accepted_contribution_keys"]
    assert definition["depends_on"] == []


def test_ensure_catalog_promotes_planned_apply_template(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    path = world_path / "recipes" / "definitions" / "apply-template@1.0.0.json"
    stale = read_json(path)
    stale["implementation_status"] = "planned"
    write_json(path, stale)
    ensure_recipe_catalog(world_path)
    assert read_json(path)["implementation_status"] == "implemented"


def test_recipe_proposes_without_accepting(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    execution = run_recipe(world_path, "apply-template", {"template_id": TEMPLATE_ID})
    assert execution["status"] == "completed", execution.get("failure")
    proposal = _proposal(world_path, execution["outputs"]["proposal_id"])
    assert proposal["status"] == "proposed"
    assert "definition" not in read_json(world_path / "world.json")


def test_recipe_honors_version_and_contribution_keys(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    execution = run_recipe(
        world_path,
        "apply-template",
        {"template_id": TEMPLATE_ID, "version": "1.0.0", "accepted_contribution_keys": ["concepts"]},
    )
    assert execution["status"] == "completed", execution.get("failure")
    body = _proposal(world_path, execution["outputs"]["proposal_id"])["body"]
    assert body["template"]["version"] == "1.0.0"
    assert set(body["accepted_contributions"]) == {"concepts"}


def test_recipe_requires_template_id_and_fails_on_unknown(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    assert run_recipe(world_path, "apply-template", {})["status"] == "failed"
    assert run_recipe(world_path, "apply-template", {"template_id": "nope"})["status"] == "failed"
    bad_keys = run_recipe(
        world_path, "apply-template", {"template_id": TEMPLATE_ID, "accepted_contribution_keys": "concepts"}
    )
    assert bad_keys["status"] == "failed"
