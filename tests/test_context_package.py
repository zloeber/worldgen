"""G3 context-package mode: traverse --format package, budgets, staleness fingerprint."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from home_infra import build_home_infra_world
from worldgen.navigation.cli import navigate_group
from worldgen.navigation.engine import traverse


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


def _package(world: Path, **kwargs) -> dict:
    result = traverse(world, "entity/e-nas", depth=2, format="package", **kwargs)
    assert result["context_package"]["record_type"] == "context_package"
    return result


def test_package_shape_and_contents(world: Path) -> None:
    result = _package(world)
    package = result["context_package"]
    assert package["anchor"]["resolution_method"] not in ("unresolved",)
    assert package["anchor"]["address"] == result["starting_address"]
    slice_ = package["world_slice"]
    assert slice_["world_id"] == result["world_id"]
    assert slice_["entities"], "package should carry entity records"
    assert slice_["relationships"]
    assert slice_["assertions"]
    used = package["budget_used"]
    assert used["entities"] == len(slice_["entities"])
    assert used["paths"] == len(result["path"])
    assert used["entities"] <= used["paths"] * 3 + 1  # sanity: bounded relative to walk
    assert package["epistemic_note"]
    assert len(package["state_fingerprint"]) == 16


def test_package_default_result_format_unchanged(world: Path) -> None:
    result = traverse(world, "entity/e-nas", depth=2)
    assert "context_package" not in result
    assert "state_fingerprint" in result


def test_package_respects_max_entities_budget(world: Path) -> None:
    full = _package(world)
    capped = _package(world, max_entities=2)
    used_full = full["context_package"]["budget_used"]["entities"]
    used_capped = capped["context_package"]["budget_used"]["entities"]
    assert used_capped <= 2
    assert used_capped < used_full
    assert capped["dropped"]["entity_ids"], "dropped entities must be accounted for"
    assert any("max_entities" in item["reason"] for item in capped["excluded"])


def test_package_max_assertions_drops_and_excludes(world: Path) -> None:
    full = _package(world)
    capped = _package(world, max_assertions=1)
    assert capped["context_package"]["budget_used"]["assertions"] <= 1
    dropped = capped["dropped"]["assertion_ids"]
    full_assertions = full["context_package"]["budget_used"]["assertions"]
    if full_assertions > 1:
        assert dropped
        assert any("max_assertions" in item["reason"] for item in capped["excluded"])
        kept_ids = {record["id"] for record in capped["context_package"]["world_slice"]["assertions"]}
        assert dropped and not (kept_ids & set(dropped))


def test_package_fingerprint_changes_when_world_changes(world: Path) -> None:
    before = _package(world)
    path = world / "entities" / "e-nas.json"
    record = json.loads(path.read_text())
    record["label"] = "NAS Renamed"
    path.write_text(json.dumps(record, indent=2))
    after = _package(world)
    assert before["context_package"]["state_fingerprint"] != after["context_package"]["state_fingerprint"]


def test_package_with_participant_restricts_slice(world: Path) -> None:
    from worldgen.utils import write_json

    write_json(
        world / "participants" / "p-zach.json",
        {
            "id": "p-zach",
            "kind": "Participant",
            "contract_version": "1.0.0",
            "created_at": "2026-12-22T00:00:00Z",
            "status": "active",
            "display_name": "Zach",
            "participant_kind": "human",
        },
    )
    write_json(
        world / "knowledge" / "k-zach-nas.json",
        {
            "id": "k-zach-nas",
            "kind": "Knowledge",
            "contract_version": "1.0.0",
            "created_at": "2026-12-22T00:00:00Z",
            "status": "active",
            "participant_id": "p-zach",
            "target_id": "e-nas",
            "edge_type": "knows",
            "via_evidence_ids": [],
            "contradicted_by": [],
        },
    )
    result = _package(world, participant="p-zach")
    package = result["context_package"]
    assert result["participant"] == "p-zach"
    entity_ids = {record["id"] for record in package["world_slice"]["entities"]}
    assert "e-nas" in entity_ids
    reachable = set(result["participant_view"]["reachable"])
    assert entity_ids <= reachable | {"e-nas"}


def test_package_invalid_format_raises(world: Path) -> None:
    with pytest.raises(ValueError, match="format must be"):
        traverse(world, "entity/e-nas", format="banana")


def test_cli_package_output(world: Path) -> None:
    runner = CliRunner()
    human = runner.invoke(
        navigate_group,
        ["traverse", str(world), "entity/e-nas", "--depth", "2", "--format", "package", "--max-entities", "3"],
    )
    assert human.exit_code == 0, human.output
    assert "package: 3 entities" in human.output
    assert "fingerprint:" in human.output
    json_result = runner.invoke(
        navigate_group,
        ["traverse", str(world), "entity/e-nas", "--depth", "2", "--format", "package", "--json"],
    )
    assert json_result.exit_code == 0, json_result.output
    payload = json.loads(json_result.output)
    assert payload["context_package"]["record_type"] == "context_package"
    assert payload["context_package"]["budget_used"]["entities"] >= 1
