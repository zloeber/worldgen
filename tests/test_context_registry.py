"""Context Registry: durable prepared-context metadata, distinct from compiled Contexts and from KV caches."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from click.testing import CliRunner

from worldgen.cli import main
from worldgen.context import compile_context
from worldgen.context_registry import (
    branch_context,
    cache_status,
    create_context,
    fingerprints_for,
    get_context_record,
    inspect_context,
    invalidate_context,
    list_contexts,
    plan_temporal_actions,
    prepare_context,
    render_context,
    restore_context,
    retire_context,
)
from worldgen.contracts import CONTRACT_VERSION, validate_world
from worldgen.indexer import rebuild_index
from worldgen.interop import canonical_to_jsonld
from worldgen.kv_cache import CAPABILITY_MATRIX, CacheReport, MetadataOnlyBackend
from worldgen.utils import read_json, write_json
from worldgen.world import init_world

NOW = "2026-12-02T00:00:00Z"
LABEL = "ZYX-REGISTRY-LABEL"


class MemoryBackend:
    """Test double with an explicit, evictable cache. Not a production backend."""

    name = "memory"

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def capabilities(self) -> dict:
        return {
            "backend": self.name,
            "probed": True,
            "cross_request_reuse": True,
            "cross_session_reuse": False,
            "cross_process_reuse": False,
            "persists_across_restart": False,
            "explicit_cache_identity": True,
            "shared_prefix_reuse": True,
            "inspection": True,
            "explicit_eviction": True,
            "exact_prefix_required": True,
            "notes": "in-memory test double",
        }

    def prepare(self, *, compatibility_fingerprint: str) -> CacheReport:
        reference = "mem:" + compatibility_fingerprint.removeprefix("sha256:")[:16]
        self.store[reference] = compatibility_fingerprint
        return CacheReport(
            backend=self.name,
            cached=True,
            compatible=True,
            cache_reference=reference,
            detail="stored compatibility key",
        )

    def inspect(self, cache_reference: str | None, *, compatibility_fingerprint: str | None) -> CacheReport:
        if not cache_reference or cache_reference not in self.store:
            return CacheReport(
                backend=self.name,
                cached=False,
                compatible=None,
                cache_reference=None,
                detail="cache miss",
            )
        compatible = self.store[cache_reference] == compatibility_fingerprint
        return CacheReport(
            backend=self.name,
            cached=True,
            compatible=compatible,
            cache_reference=cache_reference,
            detail="compatible" if compatible else "fingerprint mismatch",
        )

    def invalidate(self, cache_reference: str | None) -> CacheReport:
        if cache_reference:
            self.store.pop(cache_reference, None)
        return CacheReport(backend=self.name, cached=False, compatible=None, cache_reference=None, detail="invalidated")

    def release(self, cache_reference: str | None) -> CacheReport:
        return self.invalidate(cache_reference)


@pytest.fixture(autouse=True)
def _fixed_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORLDGEN_FIXED_TIME", NOW)


def _entity(world: Path, eid: str, label: str) -> None:
    write_json(
        world / "entities" / f"{eid}.json",
        {
            "id": eid,
            "kind": "Entity",
            "contract_version": CONTRACT_VERSION,
            "created_at": NOW,
            "status": "candidate",
            "label": label,
            "normalized_label": label.lower(),
            "aliases": [],
            "source_ids": [],
        },
    )


def _world(tmp_path: Path) -> Path:
    world = tmp_path / "world"
    init_world(world, name="Personal World", description="Registry fixture")
    _entity(world, "e-nas", LABEL)
    return world


def _invoke(*args: str):
    return CliRunner().invoke(main, list(args))


def test_register_is_durable_metadata_and_not_a_canonical_record(tmp_path: Path) -> None:
    world = _world(tmp_path)
    created = create_context(world, name="Jax Infrastructure", agent="jax", entity_ids=["e-nas"])
    assert created["schema_version"] == "1.0.0"
    assert "kind" not in created
    assert "contract_version" not in created
    assert created["registry_status"] == "registered"
    assert created["preparation_status"] == "unprepared"
    assert created["reality"] == "observed"
    assert created["inference"]["cache_status"] == "absent"
    assert created["inference"]["cache_reference"] is None
    assert created["sharing"] == {"mode": "isolated"}
    assert created["scope"]["world_id"].startswith("world-")
    assert created["scope"]["agent"] == "jax"
    path = world / "context_registry" / f"{created['id']}.json"
    assert read_json(path) == created
    assert LABEL not in path.read_text(encoding="utf-8")
    assert validate_world(world) == []

    db = sqlite3.connect(rebuild_index(world))
    indexed = [row[0] for row in db.execute("SELECT id FROM records")]
    assert created["id"] not in indexed
    graph_ids = [node["id"] for node in canonical_to_jsonld(world)["@graph"]]
    assert created["id"] not in graph_ids

    again = create_context(world, name="Jax Infrastructure", agent="jax", entity_ids=["e-nas"])
    assert again == created
    with pytest.raises(ValueError, match="different composition"):
        create_context(world, name="Jax Infrastructure", agent="jax", entity_ids=[])


def test_metadata_only_prepare_never_claims_a_cache(tmp_path: Path) -> None:
    world = _world(tmp_path)
    created = create_context(world, name="Ops", entity_ids=["e-nas"])
    prepared = prepare_context(world, created["id"], model="provider/model/rev1", tokenizer="tokenizer/rev1")
    assert prepared["preparation_status"] == "prepared"
    assert prepared["inference"]["cache_backend"] == "metadata-only"
    assert prepared["inference"]["cache_status"] == "absent"
    assert prepared["inference"]["cache_reference"] is None
    assert prepared["fingerprints"]["semantic"].startswith("sha256:")
    assert prepared["source_revisions"]["entities/e-nas.json"].startswith("sha256:")
    assert prepared["lifecycle"]["prepared_at"] == NOW

    inspected = inspect_context(world, created["id"])
    assert inspected["cache_status"] == "absent"
    assert inspected["reusable"] is False
    assert inspected["preparation_status"] == "prepared"
    assert "metadata-only" in inspected["detail"]

    restored = restore_context(world, created["id"])
    assert restored["cache_hit"] is False
    assert restored["reconstructed"] is True
    assert LABEL in render_context(world, get_context_record(world, created["id"]))


def test_fingerprints_separate_semantic_render_and_cache_identity(tmp_path: Path) -> None:
    world = _world(tmp_path)
    record = create_context(world, name="Ops", entity_ids=["e-nas"], include_world_definition=False)
    base = fingerprints_for(world, record, model="model-a", tokenizer="tok-a")
    rendered_again = fingerprints_for(world, record, model="model-b", tokenizer="tok-a")
    retokenized = fingerprints_for(world, record, model="model-a", tokenizer="tok-b")
    rerendered = fingerprints_for(world, record, model="model-a", tokenizer="tok-a", renderer_version="9.9.9")

    assert base["semantic"] == rendered_again["semantic"] == retokenized["semantic"] == rerendered["semantic"]
    assert base["rendered"] == rendered_again["rendered"] == retokenized["rendered"]
    assert base["rendered"] != rerendered["rendered"]
    assert (
        len(
            {
                base["cache_compatibility"],
                rendered_again["cache_compatibility"],
                retokenized["cache_compatibility"],
                rerendered["cache_compatibility"],
            }
        )
        == 4
    )

    _entity(world, "e-nas", "renamed-label")
    changed = fingerprints_for(world, record, model="model-a", tokenizer="tok-a")
    assert changed["semantic"] != base["semantic"]
    assert changed["rendered"] != base["rendered"]
    assert changed["cache_compatibility"] != base["cache_compatibility"]


def test_staleness_follows_referenced_inputs_only(tmp_path: Path) -> None:
    world = _world(tmp_path)
    backend = MemoryBackend()
    record = create_context(world, name="Ops", entity_ids=["e-nas"], include_world_definition=False)
    prepare_context(world, record["id"], model="m", tokenizer="t", backend=backend)
    stored = get_context_record(world, record["id"])["fingerprints"]["semantic"]

    _entity(world, "e-other", "unrelated")
    unrelated = inspect_context(world, record["id"], backend=backend)
    assert unrelated["preparation_status"] == "prepared"
    assert unrelated["reusable"] is True
    assert unrelated["cache_status"] == "present"

    definition = read_json(world / "world.json")
    definition["definition"] = {"version": "1.0.0", "purpose": "changed"}
    write_json(world / "world.json", definition)
    still = inspect_context(world, record["id"], backend=backend)
    assert still["preparation_status"] == "prepared"
    assert still["reusable"] is True

    _entity(world, "e-nas", "renamed-label")
    drifted = inspect_context(world, record["id"], backend=backend)
    assert drifted["preparation_status"] == "stale"
    assert drifted["reusable"] is False
    assert drifted["cache_status"] == "incompatible"
    assert get_context_record(world, record["id"])["fingerprints"]["semantic"] == stored


def test_evicted_cache_keeps_the_registration_reconstructable(tmp_path: Path) -> None:
    world = _world(tmp_path)
    backend = MemoryBackend()
    record = create_context(world, name="Ops", entity_ids=["e-nas"])
    prepare_context(world, record["id"], model="m", tokenizer="t", backend=backend)
    backend.store.clear()
    inspected = inspect_context(world, record["id"], backend=backend)
    assert inspected["preparation_status"] == "prepared"
    assert inspected["cache_status"] == "absent"
    assert inspected["reusable"] is False
    saved = get_context_record(world, record["id"])
    assert saved["inference"]["cache_reference"] is None
    restored = restore_context(world, record["id"], backend=backend)
    assert restored["reconstructed"] is True
    assert restored["cache_hit"] is False


def test_branch_is_hypothetical_and_does_not_mutate_canonical_state(tmp_path: Path) -> None:
    world = _world(tmp_path)
    parent = create_context(world, name="Ops", entity_ids=["e-nas"])
    prepare_context(world, parent["id"], model="m", tokenizer="t")
    before = {
        path: path.read_bytes() for path in world.rglob("*") if path.is_file() and "context_registry" not in path.parts
    }
    parent_bytes = (world / "context_registry" / f"{parent['id']}.json").read_bytes()

    child = branch_context(
        world,
        parent["id"],
        name="Deployment failure",
        scenario="The rollout fails closed.",
        expires_at="2026-12-03T00:00:00Z",
    )
    assert child["reality"] == "hypothetical"
    assert child["lineage"]["parent_id"] == parent["id"]
    assert child["lineage"]["scenario"] == "The rollout fails closed."
    assert child["preparation_status"] == "unprepared"
    assert child["inference"]["cache_reference"] is None
    assert child["id"] != parent["id"]
    after = {
        path: path.read_bytes() for path in world.rglob("*") if path.is_file() and "context_registry" not in path.parts
    }
    assert after == before
    assert (world / "context_registry" / f"{parent['id']}.json").read_bytes() == parent_bytes
    assert list((world / "assertions").glob("*.json")) == []

    expiring = branch_context(
        world,
        parent["id"],
        name="Short lived",
        scenario="This branch expires tomorrow.",
        expires_at="2026-12-03T00:00:00Z",
    )
    backend = MemoryBackend()
    prepared = prepare_context(world, expiring["id"], model="m", tokenizer="t", backend=backend)
    assert prepared["preparation_status"] == "prepared"
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setenv("WORLDGEN_FIXED_TIME", "2026-12-04T00:00:00Z")
    try:
        inspected = inspect_context(world, expiring["id"], backend=backend)
    finally:
        monkeypatch.undo()
    assert inspected["preparation_status"] == "stale"
    assert inspected["expired"] is True
    assert inspected["reusable"] is False


def test_invalidate_and_retire_drop_cache_use_without_deleting_metadata(tmp_path: Path) -> None:
    world = _world(tmp_path)
    backend = MemoryBackend()
    record = create_context(world, name="Ops", entity_ids=["e-nas"])
    prepare_context(world, record["id"], model="m", tokenizer="t", backend=backend)
    invalidated = invalidate_context(world, record["id"], backend=backend)
    assert invalidated["preparation_status"] == "invalidated"
    assert invalidated["inference"]["cache_status"] == "absent"
    assert backend.store == {}
    assert (world / "context_registry" / f"{record['id']}.json").is_file()

    retired = retire_context(world, record["id"], backend=backend)
    assert retired["registry_status"] == "retired"
    assert list_contexts(world)[0]["registry_status"] == "retired"
    with pytest.raises(ValueError, match="retired"):
        create_context(world, name="Ops", entity_ids=["e-nas"])


def test_secrets_are_rejected_in_registry_annotations(tmp_path: Path) -> None:
    world = _world(tmp_path)
    with pytest.raises(ValueError, match="secret"):
        create_context(world, name="Ops", note="api_key=supersecret")
    parent = create_context(world, name="Ops")
    with pytest.raises(ValueError, match="secret"):
        branch_context(world, parent["id"], name="Leak", scenario="password: hunter2")


def test_compiled_context_is_a_composition_reference(tmp_path: Path) -> None:
    world = _world(tmp_path)
    compiled = compile_context(world, f"inspect {LABEL}")
    record = create_context(world, name="Task", compiled_context_id=compiled["id"], include_world_definition=False)
    prepared = prepare_context(world, record["id"], model="m", tokenizer="t")
    assert prepared["composition"]["compiled_context_id"] == compiled["id"]
    assert f"contexts/{compiled['id']}.md" in prepared["source_revisions"]
    assert compiled["id"] in render_context(world, prepared)
    missing = world / "contexts" / f"{compiled['id']}.md"
    missing.unlink()
    inspected = inspect_context(world, record["id"])
    assert inspected["preparation_status"] == "stale"
    assert inspected["reconstructable"] is False


def test_capability_matrix_and_temporal_plan_do_not_require_a_backend_or_chronos(tmp_path: Path) -> None:
    meta = MetadataOnlyBackend().capabilities()
    assert meta["cross_request_reuse"] is False
    assert meta["persists_across_restart"] is False
    assert meta["explicit_cache_identity"] is False
    assert meta["probed"] is True
    for name in ("vllm-prefix", "sglang-radix", "lmcache", "ollama", "provider-prompt-cache"):
        entry = CAPABILITY_MATRIX[name]
        assert entry["probed"] is False
        assert "exact_prefix_required" in entry
        assert "notes" in entry
    assert plan_temporal_actions({"type": "agent_waking"}) == ["inspect", "restore"]
    assert plan_temporal_actions({"type": "prewarm"}) == ["prepare"]
    assert plan_temporal_actions({"type": "agent_dormant"}) == ["inspect"]
    with pytest.raises(ValueError, match="unknown temporal event"):
        plan_temporal_actions({"type": "not-an-event"})

    world = _world(tmp_path)
    record = create_context(world, name="Ops", entity_ids=["e-nas"])
    prepare_context(world, record["id"], model="m", tokenizer="t")
    status = cache_status(world)
    assert status["backend"]["backend"] == "metadata-only"
    assert status["contexts"][0]["cache_status"] == "absent"
    assert status["contexts"][0]["reusable"] is False


def test_registry_cli_distinguishes_recorded_metadata_from_live_cache(tmp_path: Path) -> None:
    world = _world(tmp_path)
    created = _invoke(
        "registry",
        "create",
        str(world),
        "--name",
        "Ops",
        "--agent",
        "jax",
        "--entity-id",
        "e-nas",
    )
    assert created.exit_code == 0, created.output
    summary = json.loads(created.output)
    context_id = summary["id"]
    listed = json.loads(_invoke("registry", "list", str(world)).output)
    assert listed[0]["id"] == context_id
    assert listed[0]["cache_status"] == "absent"

    prepared = _invoke("registry", "prepare", str(world), context_id, "--model", "model-a", "--tokenizer", "tok-a")
    assert prepared.exit_code == 0, prepared.output
    assert json.loads(prepared.output)["cache_status"] == "absent"

    shown = json.loads(_invoke("registry", "show", str(world), context_id).output)
    assert shown["inference"]["cache_status"] == "absent"
    assert "kind" not in shown

    inspected = json.loads(_invoke("registry", "inspect", str(world), context_id).output)
    assert inspected["reusable"] is False
    restored = json.loads(_invoke("registry", "restore", str(world), context_id).output)
    assert restored["cache_hit"] is False and restored["reconstructed"] is True

    branched = _invoke(
        "registry",
        "branch",
        str(world),
        context_id,
        "--name",
        "Failure",
        "--scenario",
        "Deployment fails closed.",
    )
    assert branched.exit_code == 0, branched.output
    assert json.loads(branched.output)["reality"] == "hypothetical"

    invalidated = json.loads(_invoke("registry", "invalidate", str(world), context_id).output)
    assert invalidated["preparation_status"] == "invalidated"
    overall = json.loads(_invoke("registry", "cache-status", str(world)).output)
    assert overall["backend"]["backend"] == "metadata-only"
    assert {row["cache_status"] for row in overall["contexts"]} == {"absent"}

    missing = _invoke("registry", "show", str(world), "missing")
    assert missing.exit_code != 0
