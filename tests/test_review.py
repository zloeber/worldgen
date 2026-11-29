from __future__ import annotations

from pathlib import Path

import pytest

from worldgen import review
from worldgen.contracts import CONTRACT_VERSION, validate_record
from worldgen.review import accept_proposal, reject_proposal
from worldgen.utils import read_json, utc_now, write_json
from worldgen.world import init_world


def _write_proposal(world: Path, proposal_type: str, body: dict, *, pid: str | None = None) -> str:
    pid = pid or f"proposal-test-{proposal_type}"
    write_json(
        world / "proposals" / f"{pid}.json",
        {
            "id": pid,
            "kind": "Proposal",
            "contract_version": CONTRACT_VERSION,
            "created_at": utc_now(),
            "status": "proposed",
            "title": "Test",
            "proposal_type": proposal_type,
            "approach": "test",
            "evidence_ids": [],
            "body": body,
        },
    )
    return pid


def _world(tmp_path: Path) -> Path:
    world = tmp_path / "w"
    init_world(world, name="W", description="d")
    return world


def test_new_proposal_types_validate(tmp_path: Path) -> None:
    world = _world(tmp_path)
    for ptype in ("world_characterization", "template_application", "semantic_construct"):
        pid = _write_proposal(world, ptype, {})
        path = world / "proposals" / f"{pid}.json"
        assert validate_record(read_json(path), path) == []


def test_unknown_proposal_type_still_rejected(tmp_path: Path) -> None:
    world = _world(tmp_path)
    pid = _write_proposal(world, "not_a_type", {})
    path = world / "proposals" / f"{pid}.json"
    assert validate_record(read_json(path), path) != []


def test_accept_and_reject_update_status(tmp_path: Path) -> None:
    world = _world(tmp_path)
    pid = _write_proposal(world, "organizational_structure", {"candidate_domains": []})
    accepted = accept_proposal(world, pid, decision_note="ok")
    assert accepted["status"] == "accepted"
    assert accepted["decision"]["note"] == "ok"
    assert accepted["decision"]["decided_at"]
    persisted = read_json(world / "proposals" / f"{pid}.json")
    assert persisted == accepted
    assert validate_record(persisted, world / "proposals" / f"{pid}.json") == []

    pid2 = _write_proposal(world, "organizational_structure", {}, pid="proposal-test-reject")
    rejected = reject_proposal(world, pid2, decision_note="no")
    assert rejected["status"] == "rejected"
    assert rejected["decision"]["note"] == "no"


def test_decision_note_optional(tmp_path: Path) -> None:
    world = _world(tmp_path)
    pid = _write_proposal(world, "organizational_structure", {})
    accepted = accept_proposal(world, pid)
    assert accepted["decision"]["note"] is None


def test_refuses_non_proposed_status(tmp_path: Path) -> None:
    world = _world(tmp_path)
    pid = _write_proposal(world, "organizational_structure", {})
    accept_proposal(world, pid)
    with pytest.raises(ValueError, match="not 'proposed'"):
        accept_proposal(world, pid)
    with pytest.raises(ValueError, match="not 'proposed'"):
        reject_proposal(world, pid)


def test_missing_proposal_raises(tmp_path: Path) -> None:
    world = _world(tmp_path)
    with pytest.raises(FileNotFoundError):
        accept_proposal(world, "proposal-nope")


def test_registered_handler_called_on_accept_only(tmp_path: Path) -> None:
    world = _world(tmp_path)
    calls: list[tuple[Path, str]] = []

    def handler(world_path: Path, proposal: dict) -> None:
        calls.append((world_path, proposal["id"]))

    previous = review._ACCEPTANCE_HANDLERS.get("world_characterization")
    review.register_acceptance_handler("world_characterization", handler)
    try:
        pid = _write_proposal(world, "world_characterization", {})
        accept_proposal(world, pid)
        assert calls == [(world, pid)]

        pid2 = _write_proposal(world, "world_characterization", {}, pid="proposal-test-wc-reject")
        reject_proposal(world, pid2)
        assert calls == [(world, pid)]
    finally:
        review._ACCEPTANCE_HANDLERS.pop("world_characterization", None)
        if previous is not None:
            review._ACCEPTANCE_HANDLERS["world_characterization"] = previous


def test_failing_handler_leaves_proposal_unchanged(tmp_path: Path) -> None:
    world = _world(tmp_path)

    def boom(world_path: Path, proposal: dict) -> None:
        raise RuntimeError("boom")

    review.register_acceptance_handler("semantic_construct", boom)
    try:
        pid = _write_proposal(world, "semantic_construct", {})
        with pytest.raises(RuntimeError):
            accept_proposal(world, pid)
        assert read_json(world / "proposals" / f"{pid}.json")["status"] == "proposed"
    finally:
        review._ACCEPTANCE_HANDLERS.pop("semantic_construct", None)


def test_accept_lazily_registers_handlers_after_they_are_cleared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from worldgen.characterize import get_world_definition, propose_characterization
    from worldgen.templates import propose_template_application

    world = _world(tmp_path)
    char_id = propose_characterization(world, {"purpose": "home lab", "scope": "LAN"})
    template_id = propose_template_application(world, "home-infrastructure")
    monkeypatch.setattr(review, "_ACCEPTANCE_HANDLERS", {})

    accept_proposal(world, char_id)
    assert get_world_definition(world)["purpose"] == "home lab"
    accept_proposal(world, template_id)
    [application] = get_world_definition(world)["template_applications"]
    assert application["proposal_id"] == template_id
    assert {"world_characterization", "template_application"} <= set(review._ACCEPTANCE_HANDLERS)

    body = {"label": "Empty"}  # fails the construct handler's validation -> proves it ran
    pid = _write_proposal(world, "semantic_construct", body)
    review._ACCEPTANCE_HANDLERS.clear()
    with pytest.raises(ValueError, match="member_entity_ids"):
        accept_proposal(world, pid)
    assert read_json(world / "proposals" / f"{pid}.json")["status"] == "proposed"


def test_accept_with_only_review_imported_still_applies_side_effects(tmp_path: Path) -> None:
    import subprocess
    import sys
    import textwrap

    from worldgen.characterize import propose_characterization
    from worldgen.templates import propose_template_application

    world = _world(tmp_path)
    char_id = propose_characterization(world, {"purpose": "home lab"})
    template_id = propose_template_application(world, "home-infrastructure")
    bad_construct = _write_proposal(world, "semantic_construct", {"label": "X"}, pid="proposal-test-bad-construct")
    script = textwrap.dedent(
        f"""
        import sys
        from pathlib import Path
        from worldgen.review import accept_proposal
        assert not {{"worldgen.characterize", "worldgen.templates", "worldgen.constructs"}} & set(sys.modules)
        world = Path({str(world)!r})
        accept_proposal(world, {char_id!r})
        accept_proposal(world, {template_id!r})
        try:
            accept_proposal(world, {bad_construct!r})
        except ValueError as exc:
            assert "member_entity_ids" in str(exc), exc
        else:
            raise SystemExit("construct handler did not run")
        """
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    definition = read_json(world / "world.json")["definition"]
    assert definition["purpose"] == "home lab"
    assert [a["proposal_id"] for a in definition["template_applications"]] == [template_id]
    assert read_json(world / "proposals" / f"{bad_construct}.json")["status"] == "proposed"


def test_missing_required_handler_raises_clear_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = _world(tmp_path)
    pid = _write_proposal(world, "semantic_construct", {})
    monkeypatch.setattr(review, "_ACCEPTANCE_HANDLERS", {})
    monkeypatch.setattr(review, "_LAZY_HANDLER_MODULES", {"semantic_construct": "worldgen.does_not_exist"})
    with pytest.raises(RuntimeError, match="no acceptance handler registered for 'semantic_construct'"):
        accept_proposal(world, pid)
    assert read_json(world / "proposals" / f"{pid}.json")["status"] == "proposed"
