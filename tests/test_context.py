from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from click.testing import CliRunner

from test_constructs import NOW, _assertion, _entity, _home_world
from worldgen import context as context_mod
from worldgen.cli import main
from worldgen.context import compile_context, get_context
from worldgen.contracts import CONTRACT_VERSION, validate_record, validate_world
from worldgen.recipes import compose_workflow, ensure_recipe_catalog, recipe_catalog_by_id, run_recipe
from worldgen.utils import read_json, write_json
from worldgen.world import init_world


def _reasons(ctx: dict[str, Any], kind: str, record_id: str) -> list[str]:
    for item in ctx["selection_reasons"]:
        if item["kind"] == kind and item["id"] == record_id:
            return item["reasons"]
    raise AssertionError(f"no selection reason for {kind} {record_id}")


def _set_definition(world: Path, **definition: Any) -> None:
    record = read_json(world / "world.json")
    record["definition"] = {"version": "1.0.0", **definition}
    write_json(world / "world.json", record)


def _construct(world: Path, cid: str, label: str, members: list[str], status: str = "accepted") -> None:
    write_json(
        world / "proposals" / f"{cid}.json",
        {
            "id": cid,
            "kind": "Proposal",
            "contract_version": CONTRACT_VERSION,
            "created_at": NOW,
            "status": status,
            "title": f"Construct: {label}",
            "proposal_type": "semantic_construct",
            "approach": "deterministic_candidates",
            "evidence_ids": ["ev-5"],
            "body": {
                "kind": "capability",
                "label": label,
                "description": f"{label} grouping",
                "member_entity_ids": members,
                "supporting_evidence_ids": ["ev-5"],
                "caveats": ["grouping may be coincidental"],
                "alternatives": [],
                "discovery_method": "deterministic",
                "basis": "explicit_relationships",
            },
        },
    )


# --- selection ----------------------------------------------------------------------------------


def test_compile_writes_valid_context_files(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ctx = compile_context(world, "restore Plex media")
    json_path = world / "contexts" / f"{ctx['id']}.json"
    md_path = world / "contexts" / f"{ctx['id']}.md"
    assert json_path.is_file() and md_path.is_file()
    assert read_json(json_path) == ctx
    assert ctx["kind"] == "Context"
    assert ctx["contract_version"] == "1.0.0"
    assert validate_record(ctx, json_path) == []
    assert validate_world(world) == []
    assert ctx["purpose"] == "restore Plex media"


def test_selects_task_entity_and_explicit_neighbours_with_reasons(tmp_path: Path) -> None:
    ctx = compile_context(_home_world(tmp_path), "restore Plex media")
    assert ctx["entity_ids"] == ["e-nas", "e-plex", "e-prox"]
    assert "name_match:plex" in _reasons(ctx, "entity", "e-plex")
    assert any(r.startswith("explicit_relationship:") for r in _reasons(ctx, "entity", "e-nas"))
    assert all(_reasons(ctx, "entity", e) for e in ctx["entity_ids"])
    assert ctx["task_terms"] == ["media", "plex", "restore"]


def test_unrelated_records_are_excluded(tmp_path: Path) -> None:
    ctx = compile_context(_home_world(tmp_path), "restore Plex media")
    for unrelated in ("e-router", "e-switch", "e-ups", "e-backup"):
        assert unrelated not in ctx["entity_ids"]
    assert "a-backup" not in ctx["assertion_ids"]


def test_no_match_yields_empty_context_with_missing_knowledge(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ctx = compile_context(world, "quarterly tax filing")
    assert ctx["entity_ids"] == [] and ctx["assertion_ids"] == []
    assert any("no records matched" in note.lower() for note in ctx["missing_knowledge"])
    assert validate_world(world) == []


def test_explicit_entity_ids_are_seeds(tmp_path: Path) -> None:
    ctx = compile_context(_home_world(tmp_path), "general upkeep", entity_ids=["e-ups"])
    assert ctx["entity_ids"] == ["e-ups"]
    assert _reasons(ctx, "entity", "e-ups") == ["explicit_entity_ref"]
    assert ctx["compilation"]["input_entity_ids"] == ["e-ups"]


def test_unknown_entity_ref_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="e-nope"):
        compile_context(_home_world(tmp_path), "x upkeep", entity_ids=["e-nope"])


def test_empty_purpose_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="purpose"):
        compile_context(_home_world(tmp_path), "   ")


def test_assertion_text_selects_subjects(tmp_path: Path) -> None:
    ctx = compile_context(_home_world(tmp_path), "storage")
    assert {"e-nas", "e-backup"} <= set(ctx["entity_ids"])
    assert "assertion_match:a-nas" in _reasons(ctx, "entity", "e-nas")
    assert {"a-nas", "a-backup"} <= set(ctx["assertion_ids"])


def test_rejected_and_superseded_records_are_excluded(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ghost = read_json(world / "entities" / "e-plex.json")
    ghost.update(id="e-plex-old", label="Plex Legacy", status="rejected")
    write_json(world / "entities" / "e-plex-old.json", ghost)
    ctx = compile_context(world, "Plex legacy")
    assert "e-plex-old" not in ctx["entity_ids"]


def test_explicit_relationships_outrank_co_occurrence(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ctx = compile_context(world, "NAS", max_entities=3)
    assert ctx["entity_ids"] == ["e-nas", "e-plex", "e-prox"]
    assert ctx["excluded"]["entity_ids_over_limit"] == ["e-backup"]
    full = compile_context(world, "NAS")
    assert "e-backup" in full["entity_ids"]
    assert any(r.startswith("co_occurrence_relationship:") for r in _reasons(full, "entity", "e-backup"))


def test_two_hop_explicit_proximity(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ctx = compile_context(world, "Plex")
    assert "e-prox" in ctx["entity_ids"]
    write_json(
        world / "relationships" / "r-prox-router.json",
        {
            "id": "r-prox-router",
            "kind": "Relationship",
            "contract_version": CONTRACT_VERSION,
            "created_at": NOW,
            "status": "candidate",
            "from_entity_id": "e-prox",
            "to_entity_id": "e-router",
            "relationship_type": "uses",
            "relationship_basis": "explicit",
            "evidence_ids": ["ev-1"],
        },
    )
    two_hop = compile_context(world, "Plex")
    assert "e-router" in two_hop["entity_ids"]
    assert [r.split(":")[0] for r in _reasons(two_hop, "entity", "e-router")] == ["explicit_relationship_2hop"]
    # A 2-hop neighbour ranks below direct and 1-hop records when the limit bites.
    tight = compile_context(world, "Plex", max_entities=3)
    assert "e-router" not in tight["entity_ids"]
    assert tight["excluded"]["entity_ids_over_limit"] == ["e-router"]


# --- limits -------------------------------------------------------------------------------------


def test_max_entities_limit_and_truncation_recorded(tmp_path: Path) -> None:
    ctx = compile_context(_home_world(tmp_path), "NAS", max_entities=2)
    assert len(ctx["entity_ids"]) == 2
    assert "e-nas" in ctx["entity_ids"]  # the directly named entity always survives the cut
    assert len(ctx["excluded"]["entity_ids_over_limit"]) == 2
    assert ctx["compilation"]["limits"] == {"max_entities": 2, "max_assertions": 80}
    assert any("max_entities" in note for note in ctx["missing_knowledge"])


def test_max_assertions_limit(tmp_path: Path) -> None:
    ctx = compile_context(_home_world(tmp_path), "storage", max_assertions=1)
    assert len(ctx["assertion_ids"]) == 1
    assert len(ctx["excluded"]["assertion_ids_over_limit"]) == 1


def test_invalid_limits_are_rejected(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    for kwargs in ({"max_entities": 0}, {"max_assertions": 0}, {"max_entities": True}):
        with pytest.raises(ValueError):
            compile_context(world, "Plex", **kwargs)


# --- provenance / epistemic / temporal ---------------------------------------------------------


def test_provenance_and_epistemic_fields_preserved(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ctx = compile_context(world, "storage")
    nas = next(a for a in ctx["assertions"] if a["id"] == "a-nas")
    assert nas["status"] == "candidate"
    assert nas["interpretation_level"] == "source_claim"
    assert nas["evidence_ids"] == ["ev-5"]
    assert nas["source_id"] == "src-1"
    evidence = {e["id"]: e for e in ctx["evidence"]}
    assert evidence["ev-5"]["excerpt"] == "NAS is storage"
    assert evidence["ev-5"]["source_id"] == "src-2"
    assert "ev-5" in ctx["evidence_ids"]
    assert any("not verified" in note.lower() for note in ctx["epistemic_notes"])
    md = (world / "contexts" / f"{ctx['id']}.md").read_text(encoding="utf-8")
    for needle in ("candidate", "source_claim", "NAS is storage", "ev-5", "src-2"):
        assert needle in md


def test_temporal_fields_preserved(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    record = read_json(world / "assertions" / "a-nas.json")
    record.update(valid_from="2025-01-01T00:00:00Z", valid_until="2026-06-01T00:00:00Z", confidence=0.4)
    write_json(world / "assertions" / "a-nas.json", record)
    ctx = compile_context(world, "storage")
    nas = next(a for a in ctx["assertions"] if a["id"] == "a-nas")
    assert nas["valid_from"] == "2025-01-01T00:00:00Z"
    assert nas["valid_until"] == "2026-06-01T00:00:00Z"
    assert nas["confidence"] == 0.4
    md = (world / "contexts" / f"{ctx['id']}.md").read_text(encoding="utf-8")
    assert "2025-01-01T00:00:00Z" in md and "2026-06-01T00:00:00Z" in md
    assert all(e["observed_at"] == NOW for e in ctx["evidence"])
    assert NOW in md


def test_conflicts_are_surfaced_not_flattened(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _assertion(world, "a-nas-cold", "e-nas", "cold storage", ["ev-5"], status="conflicting")
    for aid, other in (("a-nas", "a-nas-cold"), ("a-nas-cold", "a-nas")):
        record = read_json(world / "assertions" / f"{aid}.json")
        record["conflicts_with"] = [other]
        write_json(world / "assertions" / f"{aid}.json", record)
    tight = compile_context(world, "NAS", max_assertions=1)
    assert len(tight["assertion_ids"]) == 1
    assert tight["conflicts"][0]["counterparts_omitted"]  # the missing side of the conflict is reported
    full = compile_context(world, "NAS")
    assert {"a-nas", "a-nas-cold"} <= set(full["assertion_ids"])
    assert full["conflicts"] == [{"assertion_ids": ["a-nas", "a-nas-cold"], "counterparts_omitted": []}]
    md = (world / "contexts" / f"{full['id']}.md").read_text(encoding="utf-8")
    assert "## Conflicts" in md and "a-nas-cold" in md


def test_conflicting_counterpart_pulled_in_under_tight_limit(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _assertion(world, "a-nas-cold", "e-nas", "cold storage", ["ev-5"], status="conflicting")
    record = read_json(world / "assertions" / "a-nas-cold.json")
    record["conflicts_with"] = ["a-nas"]
    write_json(world / "assertions" / "a-nas-cold.json", record)
    ctx = compile_context(world, "NAS", max_assertions=2)
    assert {"a-nas", "a-nas-cold"} == set(ctx["assertion_ids"])
    assert "conflicts_with:a-nas" in _reasons(ctx, "assertion", "a-nas-cold")


def test_assertion_without_resolvable_evidence_is_reported(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    record = read_json(world / "assertions" / "a-nas.json")
    record["evidence_ids"] = ["ev-gone"]
    write_json(world / "assertions" / "a-nas.json", record)
    ctx = compile_context(world, "storage")
    assert any("a-nas" in note and "evidence" in note for note in ctx["missing_knowledge"])


# --- constructs ---------------------------------------------------------------------------------


def test_accepted_construct_matching_task_adds_members(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _construct(world, "construct-media", "Media serving", ["e-ups", "e-switch"])
    ctx = compile_context(world, "troubleshoot media serving")
    assert ctx["construct_ids"] == ["construct-media"]
    assert {"e-ups", "e-switch"} <= set(ctx["entity_ids"])
    assert _reasons(ctx, "entity", "e-ups") == ["member_of_construct:construct-media"]
    construct = ctx["constructs"][0]
    assert construct["status"] == "accepted"
    assert construct["caveats"] == ["grouping may be coincidental"]


def test_unaccepted_construct_is_not_used(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _construct(world, "construct-media", "Media serving", ["e-ups", "e-switch"], status="proposed")
    ctx = compile_context(world, "troubleshoot media serving")
    assert ctx["construct_ids"] == []
    assert "e-ups" not in ctx["entity_ids"]


def test_construct_containing_selected_entity_is_included_without_expanding(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _construct(world, "construct-homeops", "Operations", ["e-plex", "e-router"])
    ctx = compile_context(world, "Plex")
    assert ctx["construct_ids"] == ["construct-homeops"]
    assert "e-router" not in ctx["entity_ids"]
    assert ctx["constructs"][0]["members_in_context"] == ["e-plex"]
    assert _reasons(ctx, "construct", "construct-homeops") == ["contains_selected_entity"]


# --- definition + constraints -------------------------------------------------------------------


def test_definition_orientation_and_agent_constraints_included(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _set_definition(
        world,
        purpose="Run the home lab",
        scope="Home network and servers",
        boundaries=["No work systems"],
        agent_constraints=["Never reboot the NAS", "Ask before deleting backups"],
        open_questions=["Who owns the UPS?"],
        terminology=[{"term": "NAS", "aliases": ["storage box"], "definition": "Network attached storage"}],
    )
    ctx = compile_context(world, "restore Plex media")
    assert ctx["agent_constraints"] == ["Never reboot the NAS", "Ask before deleting backups"]
    assert ctx["world_definition"]["purpose"] == "Run the home lab"
    assert ctx["world_definition"]["boundaries"] == ["No work systems"]
    assert "agent_constraints" not in ctx["world_definition"]
    md = (world / "contexts" / f"{ctx['id']}.md").read_text(encoding="utf-8")
    assert "## Agent constraints" in md
    assert "Never reboot the NAS" in md and "Run the home lab" in md and "Who owns the UPS?" in md


def test_terminology_alias_expands_task_matching(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    _set_definition(world, terminology=[{"term": "NAS", "aliases": ["storage box"]}])
    ctx = compile_context(world, "back up the storage box")
    assert "e-nas" in ctx["entity_ids"]


def test_missing_definition_is_reported(tmp_path: Path) -> None:
    ctx = compile_context(_home_world(tmp_path), "restore Plex media")
    assert ctx["world_definition"] is None
    assert ctx["agent_constraints"] == []
    assert any("no accepted world definition" in note.lower() for note in ctx["missing_knowledge"])


# --- deterministic serialization ----------------------------------------------------------------


def test_recompile_is_byte_identical(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    first = compile_context(world, "restore Plex media")
    json_path = world / "contexts" / f"{first['id']}.json"
    md_path = world / "contexts" / f"{first['id']}.md"
    json_bytes, md_bytes = json_path.read_bytes(), md_path.read_bytes()
    second = compile_context(world, "restore Plex media")
    assert second == first
    assert json_path.read_bytes() == json_bytes
    assert md_path.read_bytes() == md_bytes


def test_same_state_in_two_worlds_compiles_identically(tmp_path: Path) -> None:
    a = compile_context(_home_world(tmp_path / "a"), "restore Plex media")
    b = compile_context(_home_world(tmp_path / "b"), "restore Plex media")
    strip = lambda c: {k: v for k, v in c.items() if k not in {"created_at", "compilation"}}  # noqa: E731
    assert strip(a) == strip(b)
    assert a["compilation"]["state_fingerprint"] == b["compilation"]["state_fingerprint"]
    assert a["id"] == b["id"]


def test_json_is_sorted_and_ids_are_stable_sorted(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ctx = compile_context(world, "NAS")
    text = (world / "contexts" / f"{ctx['id']}.json").read_text(encoding="utf-8")
    assert text == json.dumps(ctx, indent=2, sort_keys=True) + "\n"
    for key in ("entity_ids", "assertion_ids", "evidence_ids", "relationship_ids"):
        assert ctx[key] == sorted(ctx[key])


def test_state_change_changes_id_and_fingerprint(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    before = compile_context(world, "restore Plex media")
    _entity(world, "e-extra", "Extra")
    unchanged_selection = compile_context(world, "restore Plex media")
    assert unchanged_selection["compilation"]["state_fingerprint"] != before["compilation"]["state_fingerprint"]
    assert unchanged_selection["id"] != before["id"]
    assert (world / "contexts" / f"{before['id']}.json").is_file()


def test_different_purpose_or_limits_change_id(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ids = {
        compile_context(world, "Plex")["id"],
        compile_context(world, "NAS")["id"],
        compile_context(world, "Plex", max_entities=2)["id"],
    }
    assert len(ids) == 3


def test_compile_does_not_mutate_canonical_records(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    before = {p: p.read_bytes() for p in world.rglob("*.json") if "contexts" not in p.parts}
    compile_context(world, "restore Plex media")
    after = {p: p.read_bytes() for p in world.rglob("*.json") if "contexts" not in p.parts}
    assert before == after


def test_get_context_roundtrip_and_errors(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ctx = compile_context(world, "Plex")
    assert get_context(world, ctx["id"]) == ctx
    with pytest.raises(FileNotFoundError):
        get_context(world, "context-missing")
    with pytest.raises(FileNotFoundError):
        get_context(world, "../world")


# --- recipe -------------------------------------------------------------------------------------


def test_recipe_is_implemented_without_reconcile_claims(tmp_path: Path) -> None:
    init_world(tmp_path / "w", name="W", description="d")
    definition = recipe_catalog_by_id(tmp_path / "w")["compile-context"]
    assert definition["implementation_status"] == "implemented"
    assert definition["depends_on"] == ["ingest-source"]
    assert definition["inputs"]["required"] == ["purpose"]
    order = compose_workflow(tmp_path / "w", ["compile-context"])
    assert order == ["seed-foundation", "ingest-source", "compile-context"]
    assert "reconcile-claims" not in order


def test_ensure_catalog_promotes_planned_compile_context(tmp_path: Path) -> None:
    world = tmp_path / "w"
    init_world(world, name="W", description="d")
    path = world / "recipes" / "definitions" / "compile-context@1.0.0.json"
    stale = read_json(path)
    stale.update(implementation_status="planned", depends_on=["ingest-source", "reconcile-claims"])
    write_json(path, stale)
    ensure_recipe_catalog(world)
    fresh = read_json(path)
    assert fresh["implementation_status"] == "implemented"
    assert fresh["depends_on"] == ["ingest-source"]


def test_recipe_runs_compile_context(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    execution = run_recipe(world, "compile-context", {"purpose": "restore Plex media", "max_entities": 5})
    assert execution["status"] == "completed", execution.get("failure")
    outputs = execution["outputs"]
    ctx = get_context(world, outputs["context_id"])
    assert ctx["compilation"]["limits"]["max_entities"] == 5
    assert outputs["context_path"] == f"contexts/{ctx['id']}.json"
    assert outputs["markdown_path"] == f"contexts/{ctx['id']}.md"
    assert any(f.startswith("contexts/") for f in execution["proposed_mutations"])


def test_recipe_requires_purpose_and_validates_inputs(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    assert run_recipe(world, "compile-context", {})["status"] == "failed"
    assert run_recipe(world, "compile-context", {"purpose": "Plex", "max_entities": 0})["status"] == "failed"
    assert run_recipe(world, "compile-context", {"purpose": "Plex", "entity_ids": "e-plex"})["status"] == "failed"
    ok = run_recipe(world, "compile-context", {"purpose": "x", "entity_ids": ["e-ups"]})
    assert ok["status"] == "completed", ok.get("failure")


# --- CLI ----------------------------------------------------------------------------------------


def _invoke(*args: str):
    return CliRunner().invoke(main, list(args))


def test_cli_compile_and_show(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    compiled = _invoke("context", "compile", str(world), "restore Plex media", "--max-entities", "5")
    assert compiled.exit_code == 0, compiled.output
    summary = json.loads(compiled.output)
    assert summary["context_path"] == f"contexts/{summary['context_id']}.json"
    assert summary["counts"]["entities"] == 3

    shown = _invoke("context", "show", str(world), summary["context_id"])
    assert shown.exit_code == 0, shown.output
    info = json.loads(shown.output)
    assert info["purpose"] == "restore Plex media"
    assert info["selection_reasons"]
    assert info["compilation"]["limits"]["max_entities"] == 5

    full = _invoke("context", "show", str(world), summary["context_id"], "--format", "json")
    assert json.loads(full.output)["id"] == summary["context_id"]
    md = _invoke("context", "show", str(world), summary["context_id"], "--format", "markdown")
    assert md.exit_code == 0 and md.output.startswith("# Context:")


def test_cli_compile_entity_ids_and_errors(tmp_path: Path) -> None:
    world = _home_world(tmp_path)
    ok = _invoke("context", "compile", str(world), "upkeep", "--entity-id", "e-ups")
    assert ok.exit_code == 0, ok.output
    assert json.loads(ok.output)["counts"]["entities"] == 1
    bad = _invoke("context", "compile", str(world), "upkeep", "--entity-id", "e-nope")
    assert bad.exit_code != 0 and "e-nope" in bad.output and "Traceback" not in bad.output
    assert _invoke("context", "compile", str(world), "   ").exit_code != 0
    assert _invoke("context", "compile", str(world), "x", "--max-entities", "0").exit_code != 0
    missing = _invoke("context", "show", str(world), "context-nope")
    assert missing.exit_code != 0 and "context not found" in missing.output
    assert "Traceback" not in missing.output


def test_module_exposes_compiler() -> None:
    assert callable(context_mod.compile_context)
