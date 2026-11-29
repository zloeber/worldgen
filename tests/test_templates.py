from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from worldgen import review, templates
from worldgen.characterize import propose_characterization, validate_definition
from worldgen.contracts import validate_record
from worldgen.review import accept_proposal, reject_proposal
from worldgen.templates import (
    BUNDLED_ROOT,
    SUGGESTION_FIELDS,
    list_templates,
    load_template,
    propose_template_application,
    register_template_handler,
)
from worldgen.utils import read_json, write_json
from worldgen.world import init_world


@pytest.fixture(autouse=True)
def _handler() -> None:
    register_template_handler()


def _world(tmp_path: Path) -> Path:
    world = tmp_path / "w"
    init_world(world, name="Home", description="lab")
    return world


def _write_local(world: Path, template_id: str, version: str, **overrides: Any) -> Path:
    template: dict[str, Any] = {
        "id": template_id,
        "version": version,
        "name": f"Local {template_id}",
        "description": "local copy",
        **{field: [f"local {field}"] for field in SUGGESTION_FIELDS},
        **overrides,
    }
    path = world / "templates" / template_id / version / "template.json"
    write_json(path, template)
    return path


def test_handler_registered_on_import() -> None:
    assert review._ACCEPTANCE_HANDLERS["template_application"] is templates._on_accept


def test_bundled_root_is_package_dir() -> None:
    assert BUNDLED_ROOT == Path(templates.__file__).parent / "bundled_templates"
    assert (BUNDLED_ROOT / "home-infrastructure" / "1.0.0" / "template.json").is_file()


def test_module_path_does_not_collide_with_data_dir() -> None:
    assert templates.__file__.endswith("templates.py")
    package_dir = Path(templates.__file__).parent
    assert not (package_dir / "templates").exists()
    assert (package_dir / "bundled_templates" / "home-infrastructure" / "1.0.0" / "template.json").is_file()


def test_list_bundled(tmp_path: Path) -> None:
    entries = list_templates(_world(tmp_path))
    assert [(e["id"], e["version"]) for e in entries] == [("home-infrastructure", "1.0.0")]
    entry = entries[0]
    assert entry["source"] == "bundled"
    assert entry["overridden"] is False
    assert entry["overrides_bundled"] is False
    assert len(entry["content_hash"]) == 64
    assert Path(entry["path"]).is_file()


def test_load_bundled_template_has_all_suggestion_fields(tmp_path: Path) -> None:
    template = load_template(_world(tmp_path), "home-infrastructure")
    assert template["id"] == "home-infrastructure"
    assert template["version"] == "1.0.0"
    assert template["name"] and template["description"]
    for field in SUGGESTION_FIELDS:
        assert isinstance(template[field], list) and template[field], field
    assert template["resolution"]["source"] == "bundled"
    assert template["resolution"]["content_hash"] == list_templates(_world(tmp_path / "x"))[0]["content_hash"]


def test_suggestion_fields_cover_contract() -> None:
    assert set(SUGGESTION_FIELDS) == {
        "concepts",
        "relationship_types",
        "characterization_questions",
        "source_types",
        "operational_concerns",
        "example_agent_tasks",
        "context_hints",
        "related_recipes",
    }


def test_load_unknown_template_or_version(tmp_path: Path) -> None:
    world = _world(tmp_path)
    with pytest.raises(FileNotFoundError):
        load_template(world, "nope")
    with pytest.raises(FileNotFoundError):
        load_template(world, "home-infrastructure", "9.9.9")


def test_template_id_cannot_traverse(tmp_path: Path) -> None:
    world = _world(tmp_path)
    with pytest.raises(ValueError):
        load_template(world, "../w")
    with pytest.raises(ValueError):
        load_template(world, "home-infrastructure", "../1.0.0")


def test_local_template_listed_and_loaded(tmp_path: Path) -> None:
    world = _world(tmp_path)
    _write_local(world, "my-lab", "0.1.0")
    entries = {(e["id"], e["version"]): e for e in list_templates(world)}
    assert set(entries) == {("home-infrastructure", "1.0.0"), ("my-lab", "0.1.0")}
    assert entries[("my-lab", "0.1.0")]["source"] == "local"
    assert entries[("my-lab", "0.1.0")]["overrides_bundled"] is False
    assert load_template(world, "my-lab")["concepts"] == ["local concepts"]


def test_local_overrides_bundled_same_id_version(tmp_path: Path) -> None:
    world = _world(tmp_path)
    bundled_hash = list_templates(world)[0]["content_hash"]
    _write_local(world, "home-infrastructure", "1.0.0")
    entries = list_templates(world)
    assert len(entries) == 1
    entry = entries[0]
    assert entry["source"] == "local"
    assert entry["overrides_bundled"] is True
    assert entry["overridden"] is True
    assert entry["content_hash"] != bundled_hash
    assert entry["path"] == str(world / "templates" / "home-infrastructure" / "1.0.0" / "template.json")
    template = load_template(world, "home-infrastructure", "1.0.0")
    assert template["concepts"] == ["local concepts"]
    assert template["resolution"]["overrides_bundled"] is True


def test_default_version_picks_highest(tmp_path: Path) -> None:
    world = _world(tmp_path)
    _write_local(world, "home-infrastructure", "1.10.0")
    _write_local(world, "home-infrastructure", "1.2.0")
    assert load_template(world, "home-infrastructure")["version"] == "1.10.0"
    assert load_template(world, "home-infrastructure", "1.0.0")["resolution"]["source"] == "bundled"


def test_invalid_template_rejected(tmp_path: Path) -> None:
    world = _world(tmp_path)
    path = _write_local(world, "bad", "1.0.0", concepts="not a list")
    with pytest.raises(ValueError, match="concepts"):
        load_template(world, "bad")
    path.write_text(json.dumps({"id": "other", "version": "1.0.0"}), encoding="utf-8")
    with pytest.raises(ValueError):
        load_template(world, "bad")


def test_propose_application_writes_proposal_and_does_not_mutate_world(tmp_path: Path) -> None:
    world = _world(tmp_path)
    before = (world / "world.json").read_text(encoding="utf-8")
    proposal_id = propose_template_application(world, "home-infrastructure")
    assert (world / "world.json").read_text(encoding="utf-8") == before
    proposal = read_json(world / "proposals" / f"{proposal_id}.json")
    assert validate_record(proposal, world / "proposals" / f"{proposal_id}.json") == []
    assert proposal["proposal_type"] == "template_application"
    assert proposal["status"] == "proposed"
    body = proposal["body"]
    assert body["template"]["id"] == "home-infrastructure"
    assert body["template"]["version"] == "1.0.0"
    assert body["template"]["source"] == "bundled"
    assert len(body["template"]["content_hash"]) == 64
    assert set(body["proposed_contributions"]) == set(SUGGESTION_FIELDS)
    assert body["accepted_contributions"] == body["proposed_contributions"]


def test_accepted_contribution_keys_subset(tmp_path: Path) -> None:
    world = _world(tmp_path)
    proposal_id = propose_template_application(
        world, "home-infrastructure", accepted_contribution_keys=["concepts", "context_hints"]
    )
    body = read_json(world / "proposals" / f"{proposal_id}.json")["body"]
    assert set(body["proposed_contributions"]) == set(SUGGESTION_FIELDS)
    assert set(body["accepted_contributions"]) == {"concepts", "context_hints"}
    assert body["accepted_contributions"]["concepts"] == body["proposed_contributions"]["concepts"]
    with pytest.raises(ValueError, match="unknown contribution keys"):
        propose_template_application(world, "home-infrastructure", accepted_contribution_keys=["bogus"])


def test_accept_creates_definition_shell_with_provenance(tmp_path: Path) -> None:
    world = _world(tmp_path)
    assert "definition" not in read_json(world / "world.json")
    proposal_id = propose_template_application(world, "home-infrastructure")
    accept_proposal(world, proposal_id)
    definition = read_json(world / "world.json")["definition"]
    validate_definition(definition)  # shell remains a valid definition
    assert definition["purpose"] == ""
    assert definition["provenance"]["method"] == "template_only"
    assert definition["provenance"]["proposal_id"] == proposal_id
    [application] = definition["template_applications"]
    assert application["template_id"] == "home-infrastructure"
    assert application["version"] == "1.0.0"
    assert application["source"] == "bundled"
    assert len(application["content_hash"]) == 64
    assert application["proposal_id"] == proposal_id
    assert application["applied_at"]
    assert application["proposed_contributions"]["concepts"]
    assert application["accepted_contributions"] == application["proposed_contributions"]
    assert read_json(world / "proposals" / f"{proposal_id}.json")["status"] == "accepted"


def test_reject_does_not_apply(tmp_path: Path) -> None:
    world = _world(tmp_path)
    proposal_id = propose_template_application(world, "home-infrastructure")
    reject_proposal(world, proposal_id)
    assert "definition" not in read_json(world / "world.json")


def test_accept_snapshots_accepted_subset(tmp_path: Path) -> None:
    world = _world(tmp_path)
    proposal_id = propose_template_application(world, "home-infrastructure", accepted_contribution_keys=["concepts"])
    accept_proposal(world, proposal_id)
    [application] = read_json(world / "world.json")["definition"]["template_applications"]
    assert set(application["accepted_contributions"]) == {"concepts"}
    assert set(application["proposed_contributions"]) == set(SUGGESTION_FIELDS)


def test_multi_apply_appends_with_distinct_provenance(tmp_path: Path) -> None:
    world = _world(tmp_path)
    _write_local(world, "my-lab", "0.1.0")
    first = propose_template_application(world, "home-infrastructure")
    second = propose_template_application(world, "my-lab")
    third = propose_template_application(world, "home-infrastructure")
    assert len({first, second, third}) == 3
    for proposal_id in (first, second, third):
        accept_proposal(world, proposal_id)
    applications = read_json(world / "world.json")["definition"]["template_applications"]
    assert [a["proposal_id"] for a in applications] == [first, second, third]
    assert [a["template_id"] for a in applications] == ["home-infrastructure", "my-lab", "home-infrastructure"]
    assert applications[1]["source"] == "local"
    assert applications[0]["content_hash"] != applications[1]["content_hash"]


def test_apply_after_characterization_preserves_definition(tmp_path: Path) -> None:
    world = _world(tmp_path)
    char_id = propose_characterization(world, {"purpose": "home network triage"})
    accept_proposal(world, char_id)
    tmpl_id = propose_template_application(world, "home-infrastructure")
    accept_proposal(world, tmpl_id)
    definition = read_json(world / "world.json")["definition"]
    assert definition["purpose"] == "home network triage"
    assert definition["provenance"]["proposal_id"] == char_id
    assert [a["proposal_id"] for a in definition["template_applications"]] == [tmpl_id]


def test_characterization_accepted_after_template_keeps_applications(tmp_path: Path) -> None:
    world = _world(tmp_path)
    tmpl_id = propose_template_application(world, "home-infrastructure")
    char_id = propose_characterization(world, {"purpose": "home network triage"})
    accept_proposal(world, tmpl_id)
    accept_proposal(world, char_id)
    definition = read_json(world / "world.json")["definition"]
    assert definition["purpose"] == "home network triage"
    assert [a["proposal_id"] for a in definition["template_applications"]] == [tmpl_id]


def test_no_silent_sync_after_template_changes(tmp_path: Path) -> None:
    world = _world(tmp_path)
    proposal_id = propose_template_application(world, "home-infrastructure")
    accept_proposal(world, proposal_id)
    world_before = (world / "world.json").read_text(encoding="utf-8")
    # A new local override of the same id/version appears later; the World must not change by itself.
    _write_local(world, "home-infrastructure", "1.0.0")
    list_templates(world)
    load_template(world, "home-infrastructure")
    assert (world / "world.json").read_text(encoding="utf-8") == world_before
    [application] = read_json(world / "world.json")["definition"]["template_applications"]
    assert application["source"] == "bundled"
    assert application["accepted_contributions"]["concepts"] != ["local concepts"]


def test_accept_uses_proposal_snapshot_not_current_template(tmp_path: Path) -> None:
    world = _world(tmp_path)
    proposal_id = propose_template_application(world, "home-infrastructure")
    _write_local(world, "home-infrastructure", "1.0.0")  # changes after proposing
    accept_proposal(world, proposal_id)
    [application] = read_json(world / "world.json")["definition"]["template_applications"]
    assert application["source"] == "bundled"
    assert application["accepted_contributions"]["concepts"] != ["local concepts"]


def test_invalid_proposal_body_aborts_accept(tmp_path: Path) -> None:
    world = _world(tmp_path)
    proposal_id = propose_template_application(world, "home-infrastructure")
    path = world / "proposals" / f"{proposal_id}.json"
    proposal = read_json(path)
    proposal["body"]["accepted_contributions"] = {"bogus": ["x"]}
    write_json(path, proposal)
    with pytest.raises(ValueError):
        accept_proposal(world, proposal_id)
    assert read_json(path)["status"] == "proposed"
    assert "definition" not in read_json(world / "world.json")
