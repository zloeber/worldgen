from __future__ import annotations

import json
from pathlib import Path

from click.testing import CliRunner

from worldgen.cli import main
from worldgen.recipes import ensure_recipe_catalog, recipe_catalog_by_id, run_recipe
from worldgen.utils import read_json, write_json
from worldgen.world import init_world

ENV = {"WORLDGEN_MODEL": "", "WORLDGEN_MODEL_API_BASE": "", "OLLAMA_API_BASE": "", "OPENAI_API_BASE": ""}
ANSWERS = {"purpose": "Track my research notes", "boundaries": ["no private journals"]}


def _world(tmp_path: Path) -> Path:
    world_path = tmp_path / "world"
    init_world(world_path, name="Demo World", description="Demo")
    return world_path


def _answers_file(tmp_path: Path, answers: object = ANSWERS) -> Path:
    path = tmp_path / "answers.json"
    path.write_text(json.dumps(answers), encoding="utf-8")
    return path


def _invoke(*args: str):
    return CliRunner().invoke(main, list(args), env=ENV)


def test_recipe_catalog_includes_implemented_characterize_world(tmp_path: Path) -> None:
    definition = recipe_catalog_by_id(_world(tmp_path))["characterize-world"]
    assert definition["version"] == "1.0.0"
    assert definition["implementation_status"] == "implemented"
    assert definition["inputs"]["required"] == ["answers"]
    assert definition["inputs"]["optional"] == ["model", "model_api_base"]
    assert definition["depends_on"] == []


def test_ensure_catalog_overwrites_planned_and_adds_missing(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    path = world_path / "recipes" / "definitions" / "characterize-world@1.0.0.json"
    stale = read_json(path)
    stale["implementation_status"] = "planned"
    write_json(path, stale)
    ensure_recipe_catalog(world_path)
    assert read_json(path)["implementation_status"] == "implemented"

    path.unlink()
    ensure_recipe_catalog(world_path)
    assert path.is_file()


def test_ensure_catalog_keeps_implemented_on_disk_definition(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    path = world_path / "recipes" / "definitions" / "characterize-world@1.0.0.json"
    custom = read_json(path)
    custom["name"] = "Customized"
    write_json(path, custom)
    ensure_recipe_catalog(world_path)
    assert read_json(path)["name"] == "Customized"


def test_recipe_proposes_without_accepting(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    execution = run_recipe(world_path, "characterize-world", {"answers": ANSWERS})
    assert execution["status"] == "completed", execution["failure"]
    proposal_id = execution["outputs"]["proposal_id"]
    proposal = read_json(world_path / "proposals" / f"{proposal_id}.json")
    assert proposal["status"] == "proposed"
    assert "definition" not in read_json(world_path / "world.json")


def test_recipe_rejects_non_object_answers(tmp_path: Path) -> None:
    execution = run_recipe(_world(tmp_path), "characterize-world", {"answers": ["nope"]})
    assert execution["status"] == "failed"


def test_cli_characterize_then_accept_and_show(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    result = _invoke("characterize", str(world_path), "--answers-json", str(_answers_file(tmp_path)))
    assert result.exit_code == 0, result.output
    proposal_id = json.loads(result.output)["proposal_id"]

    shown = _invoke("definition", "show", str(world_path))
    assert shown.exit_code != 0  # nothing accepted yet

    accepted = _invoke("review", "accept", str(world_path), proposal_id, "--note", "looks right")
    assert accepted.exit_code == 0, accepted.output
    assert read_json(world_path / "proposals" / f"{proposal_id}.json")["decision"]["note"] == "looks right"

    shown = _invoke("definition", "show", str(world_path))
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.output)["purpose"] == "Track my research notes"


def test_cli_characterize_accept_flag(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    result = _invoke("characterize", str(world_path), "--answers-json", str(_answers_file(tmp_path)), "--accept")
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    assert payload["status"] == "accepted"
    assert read_json(world_path / "world.json")["definition"]["boundaries"] == ["no private journals"]


def test_cli_review_reject_leaves_definition_unset(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    result = _invoke("characterize", str(world_path), "--answers-json", str(_answers_file(tmp_path)))
    proposal_id = json.loads(result.output)["proposal_id"]
    rejected = _invoke("review", "reject", str(world_path), proposal_id, "--note", "no")
    assert rejected.exit_code == 0, rejected.output
    assert read_json(world_path / "proposals" / f"{proposal_id}.json")["status"] == "rejected"
    assert "definition" not in read_json(world_path / "world.json")
    again = _invoke("review", "accept", str(world_path), proposal_id)
    assert again.exit_code != 0


def test_cli_characterize_errors_are_clean(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    assert _invoke("characterize", str(world_path), "--answers-json", str(bad)).exit_code != 0
    not_object = _answers_file(tmp_path, ["x"])
    assert _invoke("characterize", str(world_path), "--answers-json", str(not_object)).exit_code != 0
    unknown = _answers_file(tmp_path, {"bogus": "x"})
    result = _invoke("characterize", str(world_path), "--answers-json", str(unknown))
    assert result.exit_code != 0
    assert "Traceback" not in result.output
    assert _invoke("review", "accept", str(world_path), "missing-id").exit_code != 0


def test_review_topic_syntax_still_works(tmp_path: Path) -> None:
    world_path = _world(tmp_path)
    assert _invoke("index", str(world_path)).exit_code == 0
    legacy = _invoke("review", str(world_path), "proposals")
    assert legacy.exit_code == 0, legacy.output
    shown = _invoke("review", "show", str(world_path), "conflicts")
    assert shown.exit_code == 0, shown.output
    assert _invoke("review", "--help").exit_code == 0
