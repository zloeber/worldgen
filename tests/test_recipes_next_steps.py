"""New recipe runners: prepare-context, reconcile-claims, navigate-context, and staged-write rollback."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from home_infra import build_home_infra_world
from worldgen.cli import main
from worldgen.contracts import validate_world
from worldgen.recipes import list_execution_history, run_recipe
from worldgen.utils import read_json


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


def test_prepare_context_recipe_registers_and_prepares(world: Path) -> None:
    execution = run_recipe(
        world,
        "prepare-context",
        {"name": "NAS restore", "entity_ids": ["e-nas", "e-backup"], "note": "restore media library"},
    )
    assert execution["status"] == "completed", execution.get("failure")
    outputs = execution["outputs"]
    assert outputs["preparation_status"] == "prepared"
    assert outputs["cache_status"] == "absent"  # metadata-only default never claims a cache
    assert outputs["cache_backend"] == "metadata-only"
    manifest = read_json(world / outputs["registry_path"])
    assert manifest["record_type"] == "context_registry"
    assert manifest["preparation_status"] == "prepared"
    assert manifest["composition"]["entity_ids"] == ["e-backup", "e-nas"]  # registry sorts composition ids
    # a normal recipe execution record exists
    history = list_execution_history(world)
    assert any(item["recipe_id"] == "prepare-context" and item["status"] == "completed" for item in history)
    assert validate_world(world) == []


def test_prepare_context_free_text_task_goes_to_note(world: Path) -> None:
    execution = run_recipe(
        world,
        "prepare-context",
        {"name": "NAS restore", "entity_ids": ["e-nas"], "task": "restore media library after disk failure"},
    )
    assert execution["status"] == "completed", execution.get("failure")
    manifest = read_json(world / execution["outputs"]["registry_path"])
    assert manifest["composition"]["note"] == "restore media library after disk failure"


def test_prepare_context_requires_name(world: Path) -> None:
    execution = run_recipe(world, "prepare-context", {})
    assert execution["status"] == "failed"
    assert "name" in (execution["failure"] or "")


def test_reconcile_claims_recipe(world: Path) -> None:
    execution = run_recipe(world, "reconcile-claims", {})
    assert execution["status"] == "completed", execution.get("failure")
    counts = execution["outputs"]["counts"]
    assert counts["proposals"] > 0
    assert counts["conflicts"] >= 1
    assert counts["supersessions"] >= 1
    assert execution["outputs"]["conflict_proposal_ids"]
    assert execution["outputs"]["supersession_proposal_ids"]
    assert validate_world(world) == []


def test_navigate_context_recipe(world: Path) -> None:
    execution = run_recipe(world, "navigate-context", {"query": "NAS backup restore", "depth": 2})
    assert execution["status"] == "completed", execution.get("failure")
    outputs = execution["outputs"]
    assert outputs["located"] == "e-nas"
    package = outputs["context_package"]
    assert package["record_type"] == "context_package"
    assert package["world_slice"]["entities"]
    estimate = outputs["token_estimate"]
    assert estimate["tokens"] > 0
    assert estimate["method"]  # tiktoken:<enc> or fallback-split
    assert isinstance(estimate["estimated"], bool)


def test_navigate_context_unresolved_query(world: Path) -> None:
    # an address-shaped query for a missing record still completes: the walk runs
    # empty, no package is emitted, and the miss is surfaced as uncertainty
    execution = run_recipe(world, "navigate-context", {"query": "entity/e-nonexistent"})
    assert execution["status"] == "completed", execution.get("failure")
    outputs = execution["outputs"]
    assert outputs["located"] is None
    assert outputs.get("context_package") is None
    assert outputs["traverse"]["paths"] == 0
    assert outputs["uncertainty"]


def test_failed_recipe_rolls_world_back(world: Path) -> None:
    before = {path: path.read_bytes() for path in sorted(world.rglob("*.json"))}
    # ingest a source that writes records, then blows up mid-interpretation:
    # a markdown repo whose extraction succeeds but whose world is then broken
    # by a post-write contract violation is covered elsewhere; here the source
    # type itself is invalid so ingest_source raises before writing anything.
    execution = run_recipe(
        world,
        "ingest-source",
        {"source_type": "does_not_exist", "source_name": "x", "source_path": str(world), "origin": "o"},
    )
    assert execution["status"] == "failed"
    after = {path: path.read_bytes() for path in sorted(world.rglob("*.json")) if "recipes/executions" not in str(path)}
    assert before == after, "failed recipe must leave canonical files byte-identical"


def test_recipe_validation_failure_rolls_back(tmp_path: Path) -> None:
    world = build_home_infra_world(tmp_path / "world")
    # break referential integrity: point an assertion at a missing entity
    assertion_path = world / "assertions" / "a-nas-storage.json"
    record = json.loads(assertion_path.read_text())
    record["subject_entity_id"] = "e-ghost"
    assertion_path.write_text(json.dumps(record))
    before = {
        path: path.read_bytes()
        for path in sorted(world.rglob("*.json"))
        if path != assertion_path and "recipes/executions" not in str(path)
    }
    execution = run_recipe(world, "discover-domains", {})
    assert execution["status"] == "failed"
    assert "validation" in (execution["failure"] or "")
    after = {
        path: path.read_bytes()
        for path in sorted(world.rglob("*.json"))
        if path != assertion_path and "recipes/executions" not in str(path)
    }
    assert before == after


def test_recipe_cli_runs_new_recipes(world: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(
        main,
        ["recipe", "run", str(world), "reconcile-claims", "--inputs-json", "{}"],
    )
    assert result.exit_code == 0, result.output
    executions = json.loads(result.output)
    assert executions[0]["recipe_id"] == "reconcile-claims"
    assert executions[0]["status"] == "completed"
