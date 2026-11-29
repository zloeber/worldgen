from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from test_constructs import _home_world, _no_model
from worldgen import constructs
from worldgen.cli import main
from worldgen.recipes import compose_workflow, ensure_recipe_catalog, recipe_catalog_by_id, run_recipe
from worldgen.utils import read_json, write_json
from worldgen.world import init_world


def _invoke(*args: str):
    return CliRunner().invoke(main, list(args))


def _construct_files(world: Path) -> list[dict[str, Any]]:
    return [
        read_json(p)
        for p in sorted((world / "proposals").glob("*.json"))
        if read_json(p).get("proposal_type") == constructs.PROPOSAL_TYPE
    ]


def test_recipe_catalog_includes_implemented_discover_constructs(tmp_path: Path) -> None:
    init_world(tmp_path / "w", name="W", description="d")
    definition = recipe_catalog_by_id(tmp_path / "w")["discover-constructs"]
    assert definition["version"] == "1.0.0"
    assert definition["implementation_status"] == "implemented"
    assert definition["inputs"]["required"] == []
    assert definition["inputs"]["optional"] == ["model", "model_api_base", "max_constructs"]
    assert definition["depends_on"] == ["ingest-source"]


def test_discover_constructs_workflow_does_not_pull_in_discover_domains(tmp_path: Path) -> None:
    init_world(tmp_path / "w", name="W", description="d")
    order = compose_workflow(tmp_path / "w", ["discover-constructs"])
    assert order == ["seed-foundation", "ingest-source", "discover-constructs"]
    assert "discover-domains" not in order


def test_ensure_catalog_promotes_planned_discover_constructs(tmp_path: Path) -> None:
    world = tmp_path / "w"
    init_world(world, name="W", description="d")
    path = world / "recipes" / "definitions" / "discover-constructs@1.0.0.json"
    stale = read_json(path)
    stale["implementation_status"] = "planned"
    write_json(path, stale)
    ensure_recipe_catalog(world)
    assert read_json(path)["implementation_status"] == "implemented"


def test_recipe_writes_proposed_constructs_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(constructs, "complete_with_litellm", _no_model)
    world = _home_world(tmp_path)
    execution = run_recipe(world, "discover-constructs", {})
    assert execution["status"] == "completed", execution.get("failure")
    ids = execution["outputs"]["proposal_ids"]
    assert ids
    assert {p["id"] for p in _construct_files(world)} == set(ids)
    assert all(p["status"] == "proposed" for p in _construct_files(world))


def test_recipe_honors_max_constructs(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    execution = run_recipe(world, "discover-constructs", {"max_constructs": 1})
    assert execution["status"] == "completed", execution.get("failure")
    assert len(execution["outputs"]["proposal_ids"]) == 1


def test_recipe_rejects_bad_max_constructs(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    assert run_recipe(world, "discover-constructs", {"max_constructs": "many"})["status"] == "failed"
    assert run_recipe(world, "discover-constructs", {"max_constructs": 0})["status"] == "failed"
    assert run_recipe(world, "discover-constructs", {"max_constructs": True})["status"] == "failed"


def test_recipe_passes_model_and_records_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def fake(config, _prompt):
        seen.append(config)
        return {"constructs": []}

    monkeypatch.setattr(constructs, "complete_with_litellm", fake)
    world = _home_world(tmp_path)
    execution = run_recipe(
        world, "discover-constructs", {"model": "ollama/test", "model_api_base": "http://localhost:11434"}
    )
    assert execution["status"] == "completed", execution.get("failure")
    assert seen[0].model == "ollama/test"
    assert seen[0].api_base == "http://localhost:11434"
    assert execution["runtime"]["model_metadata"]["model"] == "ollama/test"


def test_cli_discover_list_show(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(constructs, "complete_with_litellm", _no_model)
    world = _home_world(tmp_path)
    discovered = _invoke("constructs", "discover", str(world), "--max-constructs", "2")
    assert discovered.exit_code == 0, discovered.output
    ids = json.loads(discovered.output)["proposal_ids"]
    assert len(ids) == 2

    listed = _invoke("constructs", "list", str(world))
    assert listed.exit_code == 0, listed.output
    rows = json.loads(listed.output)
    assert {r["id"] for r in rows} == set(ids)
    assert all({"id", "label", "kind", "status", "basis", "member_count", "support_score"} <= set(r) for r in rows)

    shown = _invoke("constructs", "show", str(world), ids[0])
    assert shown.exit_code == 0, shown.output
    proposal = json.loads(shown.output)
    assert proposal["id"] == ids[0]
    assert proposal["proposal_type"] == constructs.PROPOSAL_TYPE


def test_cli_list_status_filter_and_empty(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    assert json.loads(_invoke("constructs", "list", str(world)).output) == []
    ids = json.loads(_invoke("constructs", "discover", str(world), "--max-constructs", "1").output)["proposal_ids"]
    assert _invoke("review", "reject", str(world), ids[0]).exit_code == 0
    rejected = json.loads(_invoke("constructs", "list", str(world), "--status", "rejected").output)
    assert [r["id"] for r in rejected] == [ids[0]]
    assert json.loads(_invoke("constructs", "list", str(world), "--status", "proposed").output) == []


def test_cli_show_errors_are_clean(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    missing = _invoke("constructs", "show", str(world), "nope")
    assert missing.exit_code != 0
    assert "construct not found" in missing.output
    assert "Traceback" not in missing.output
    traversal = _invoke("constructs", "show", str(world), "../world")
    assert traversal.exit_code != 0
    assert "Traceback" not in traversal.output


def test_cli_show_refuses_non_construct_proposal(tmp_path: Path) -> None:
    from worldgen.proposals import generate_domain_proposals

    world = _home_world(tmp_path)
    domain_ids = generate_domain_proposals(world)
    assert domain_ids
    result = _invoke("constructs", "show", str(world), domain_ids[0])
    assert result.exit_code != 0
    assert "construct not found" in result.output


def test_cli_discover_does_not_call_model_without_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(constructs, "complete_with_litellm", _no_model)
    monkeypatch.delenv("WORLDGEN_MODEL", raising=False)
    result = _invoke("constructs", "discover", str(_home_world(tmp_path)))
    assert result.exit_code == 0, result.output


def test_cli_discover_model_options(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    def fake(config, _prompt):
        seen.append(config)
        return {"constructs": []}

    monkeypatch.setattr(constructs, "complete_with_litellm", fake)
    result = _invoke(
        "constructs",
        "discover",
        str(_home_world(tmp_path)),
        "--model",
        "ollama/test",
        "--model-api-base",
        "http://localhost:11434",
    )
    assert result.exit_code == 0, result.output
    assert seen[0].model == "ollama/test"
    assert seen[0].api_base == "http://localhost:11434"


def test_cli_discover_rejects_bad_max(tmp_path: Path) -> None:
    result = _invoke("constructs", "discover", str(_home_world(tmp_path)), "--max-constructs", "0")
    assert result.exit_code != 0
    assert "Traceback" not in result.output


def test_propose_command_still_generates_domains(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    result = _invoke("propose", str(world))
    assert result.exit_code == 0, result.output
    assert not _construct_files(world)


def test_accepting_construct_via_cli_registers_handler(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ids = json.loads(_invoke("constructs", "discover", str(world), "--max-constructs", "1").output)["proposal_ids"]
    accepted = _invoke("review", "accept", str(world), ids[0])
    assert accepted.exit_code == 0, accepted.output
    assert "acceptance" in read_json(world / "proposals" / f"{ids[0]}.json")["body"]
