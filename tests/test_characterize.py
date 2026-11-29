from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from worldgen import characterize
from worldgen.characterize import (
    DEFINITION_VERSION,
    build_definition_from_answers,
    get_world_definition,
    propose_characterization,
    register_characterization_handler,
    validate_definition,
)
from worldgen.contracts import validate_record
from worldgen.models import ModelConfig
from worldgen.review import accept_proposal, reject_proposal
from worldgen.utils import read_json, write_json
from worldgen.world import init_world

ANSWERS: dict[str, Any] = {
    "purpose": "represent home network for troubleshooting",
    "scope": "LAN devices and services",
    "boundaries": ["no cloud SaaS credentials"],
    "intended_uses": ["incident triage"],
    "terminology": [{"term": "gw", "aliases": ["gateway"]}],
    "source_expectations": ["router config exports"],
    "agent_constraints": ["do not change firewall rules"],
    "assumptions": ["IPv4 primary"],
    "open_questions": ["Where is DNS authoritative?"],
}


@pytest.fixture(autouse=True)
def _handler() -> None:
    # test_review swaps/pops handlers; make registration explicit and idempotent.
    register_characterization_handler()


def _world(tmp_path: Path) -> Path:
    world = tmp_path / "w"
    init_world(world, name="Home", description="lab")
    return world


def test_handler_registered_on_import() -> None:
    from worldgen import review

    assert review._ACCEPTANCE_HANDLERS["world_characterization"] is characterize._on_accept


def test_build_definition_from_answers() -> None:
    definition = build_definition_from_answers(ANSWERS)
    assert definition["version"] == DEFINITION_VERSION == "1.0.0"
    for key in ("purpose", "scope", "boundaries", "intended_uses", "terminology"):
        assert definition[key] == ANSWERS[key]
    assert definition["template_applications"] == []
    assert definition["provenance"]["method"] == "deterministic"
    assert definition["updated_at"]


def test_missing_optional_fields_ok() -> None:
    definition = build_definition_from_answers({"purpose": "just a purpose"})
    assert definition["purpose"] == "just a purpose"
    assert definition["scope"] == ""
    assert definition["boundaries"] == []
    assert definition["terminology"] == []
    assert definition["template_applications"] == []


def test_invalid_answers_rejected() -> None:
    with pytest.raises(ValueError, match="unknown"):
        build_definition_from_answers({"purpose": "x", "bogus": 1})
    with pytest.raises(ValueError, match="boundaries"):
        build_definition_from_answers({"boundaries": "not a list"})
    with pytest.raises(ValueError, match="terminology"):
        build_definition_from_answers({"terminology": [{"aliases": ["x"]}]})
    with pytest.raises(ValueError, match="at least one"):
        build_definition_from_answers({})


def test_deterministic_characterization_proposal_and_accept(tmp_path: Path) -> None:
    world = _world(tmp_path)
    assert get_world_definition(world) is None
    pid = propose_characterization(world, ANSWERS)
    path = world / "proposals" / f"{pid}.json"
    proposal = read_json(path)
    assert proposal["proposal_type"] == "world_characterization"
    assert proposal["status"] == "proposed"
    assert validate_record(proposal, path) == []
    # Proposing never auto-accepts.
    assert get_world_definition(world) is None
    assert "definition" not in read_json(world / "world.json")

    accept_proposal(world, pid)
    definition = get_world_definition(world)
    assert definition["purpose"] == ANSWERS["purpose"]
    assert definition["version"] == "1.0.0"
    assert definition["provenance"]["proposal_id"] == pid
    assert read_json(path)["status"] == "accepted"


def test_reject_does_not_write_definition(tmp_path: Path) -> None:
    world = _world(tmp_path)
    pid = propose_characterization(world, ANSWERS)
    reject_proposal(world, pid)
    assert get_world_definition(world) is None


def test_update_creates_new_proposal_and_replaces_on_accept(tmp_path: Path) -> None:
    world = _world(tmp_path)
    first = propose_characterization(world, ANSWERS)
    accept_proposal(world, first)
    second = propose_characterization(world, {**ANSWERS, "purpose": "updated purpose"})
    again = propose_characterization(world, {**ANSWERS, "purpose": "updated purpose"})
    assert len({first, second, again}) == 3
    assert get_world_definition(world)["purpose"] == ANSWERS["purpose"]
    assert read_json(world / "proposals" / f"{first}.json")["status"] == "accepted"
    accept_proposal(world, second)
    definition = get_world_definition(world)
    assert definition["purpose"] == "updated purpose"
    assert definition["provenance"]["proposal_id"] == second


def test_partial_followup_merges_instead_of_wiping_definition(tmp_path: Path) -> None:
    world = _world(tmp_path)
    accept_proposal(world, propose_characterization(world, ANSWERS))
    second = propose_characterization(world, {"agent_constraints": ["never reboot the NAS"]})
    # The proposal body itself is a sparse update; the merge happens on acceptance.
    assert read_json(world / "proposals" / f"{second}.json")["body"]["purpose"] == ""
    accept_proposal(world, second)
    definition = get_world_definition(world)
    assert definition["agent_constraints"] == ["never reboot the NAS"]
    for key in ("purpose", "scope", "boundaries", "intended_uses", "terminology", "source_expectations"):
        assert definition[key] == ANSWERS[key]
    assert definition["assumptions"] == ANSWERS["assumptions"]
    assert definition["open_questions"] == ANSWERS["open_questions"]
    assert definition["provenance"]["proposal_id"] == second
    assert definition["provenance"]["preserved_fields"]
    validate_definition(definition)


def test_followup_preserves_template_applications_without_duplicates(tmp_path: Path) -> None:
    world = _world(tmp_path)
    accept_proposal(world, propose_characterization(world, ANSWERS))
    application = {"template_id": "t", "version": "1.0.0", "proposal_id": "proposal-x"}
    world_json = read_json(world / "world.json")
    world_json["definition"]["template_applications"] = [application]
    write_json(world / "world.json", world_json)
    second = propose_characterization(world, {"scope": "LAN only"})
    proposal_path = world / "proposals" / f"{second}.json"
    proposal = read_json(proposal_path)
    proposal["body"]["template_applications"] = [application, {"template_id": "u", "proposal_id": "proposal-y"}]
    write_json(proposal_path, proposal)
    accept_proposal(world, second)
    definition = get_world_definition(world)
    assert definition["scope"] == "LAN only"
    assert definition["purpose"] == ANSWERS["purpose"]
    assert [a["proposal_id"] for a in definition["template_applications"]] == ["proposal-x", "proposal-y"]


def test_accept_rejects_invalid_body_and_leaves_proposal(tmp_path: Path) -> None:
    world = _world(tmp_path)
    pid = propose_characterization(world, ANSWERS)
    path = world / "proposals" / f"{pid}.json"
    proposal = read_json(path)
    proposal["body"]["injected"] = "nope"
    from worldgen.utils import write_json

    write_json(path, proposal)
    with pytest.raises(ValueError, match="unknown"):
        accept_proposal(world, pid)
    assert read_json(path)["status"] == "proposed"
    assert get_world_definition(world) is None


def test_model_cannot_invent_fields(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(tmp_path)
    prompts: list[str] = []

    def fake(config: ModelConfig, prompt: str) -> dict[str, Any]:
        prompts.append(prompt)
        return {
            "purpose": "Represent the home network for troubleshooting.",  # refinement of supplied field
            "boundaries": ["invented boundary"],  # user omitted -> must be dropped
            "assumptions": "not a list",  # invalid type -> ignored
            "secret_sauce": "invented key",  # unknown key -> dropped
            "provenance": {"proposal_id": "forged"},
        }

    monkeypatch.setattr(characterize, "complete_with_litellm", fake)
    answers = {"purpose": "home network", "assumptions": ["IPv4"]}
    pid = propose_characterization(world, answers, model=ModelConfig(model="ollama/x"))
    assert len(prompts) == 1
    body = read_json(world / "proposals" / f"{pid}.json")["body"]
    assert body["purpose"] == "Represent the home network for troubleshooting."
    assert body["boundaries"] == []
    assert body["assumptions"] == ["IPv4"]
    assert "secret_sauce" not in body
    assert body["provenance"]["method"] == "model_refined"
    assert body["provenance"]["model"] == "ollama/x"
    assert "proposal_id" not in body["provenance"] or body["provenance"]["proposal_id"] == pid
    accept_proposal(world, pid)
    assert get_world_definition(world)["boundaries"] == []
    assert get_world_definition(world)["provenance"]["proposal_id"] == pid


def test_model_failure_falls_back_to_deterministic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(tmp_path)

    def boom(config: ModelConfig, prompt: str) -> dict[str, Any]:
        raise RuntimeError("network down")

    monkeypatch.setattr(characterize, "complete_with_litellm", boom)
    pid = propose_characterization(world, ANSWERS, model=ModelConfig(model="ollama/x"))
    body = read_json(world / "proposals" / f"{pid}.json")["body"]
    assert body["purpose"] == ANSWERS["purpose"]
    assert body["provenance"]["method"] == "deterministic"


def test_deterministic_path_never_calls_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(tmp_path)

    def boom(*_: Any, **__: Any) -> dict[str, Any]:
        raise AssertionError("model must not be called")

    monkeypatch.setattr(characterize, "complete_with_litellm", boom)
    propose_characterization(world, ANSWERS)
