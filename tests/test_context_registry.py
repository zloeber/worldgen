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
    extend_context,
    fingerprints_for,
    get_context_record,
    get_context_version,
    inspect_context,
    invalidate_context,
    list_contexts,
    list_versions,
    plan_temporal_actions,
    prepare_context,
    refresh_context,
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


@pytest.fixture(autouse=True)
def _registered_backends():
    from worldgen.kv_cache import _REGISTERED_BACKENDS, register_backend

    register_backend(MemoryBackend())
    yield
    _REGISTERED_BACKENDS.pop("memory", None)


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
    with pytest.raises(ValueError, match="different composition.*extend"):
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
    path = world / "context_registry" / f"{record['id']}.json"
    before = path.read_bytes()
    fingerprints = read_json(path)["fingerprints"]
    inspected = inspect_context(world, record["id"], backend=backend)
    assert inspected["preparation_status"] == "prepared"
    assert inspected["cache_status"] == "absent"
    assert inspected["cache_reference"] is None
    assert inspected["reusable"] is False
    assert inspected["observed_at"] == NOW
    assert path.read_bytes() == before
    restored = restore_context(world, record["id"], backend=backend)
    assert restored["reconstructed"] is True
    assert restored["cache_hit"] is False
    assert path.read_bytes() == before
    refreshed = refresh_context(world, record["id"], backend=backend)
    assert refreshed["cache_status"] == "absent"
    assert refreshed["cache_reference"] is None
    saved = get_context_record(world, record["id"])
    assert saved["inference"]["cache_reference"] is None
    assert saved["fingerprints"] == fingerprints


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


def test_restore_returns_the_rendered_prompt(tmp_path: Path) -> None:
    world = _world(tmp_path)
    record = create_context(world, name="Ops", entity_ids=["e-nas"])
    prepare_context(world, record["id"], model="m", tokenizer="t")
    head = get_context_record(world, record["id"])
    restored = restore_context(world, record["id"])
    rendered = render_context(world, head)
    assert restored["reconstructed"] is True
    assert restored["rendered"] == rendered
    assert restored["rendered_fingerprint"] == fingerprints_for(world, head)["rendered"]
    assert restored["rendered_fingerprint"].startswith("sha256:")
    assert "rendered" not in head


def test_restore_without_inputs_returns_null_rendered(tmp_path: Path) -> None:
    world = _world(tmp_path)
    record = create_context(world, name="Ops", entity_ids=["e-nas"], include_world_definition=False)
    prepare_context(world, record["id"], model="m", tokenizer="t")
    (world / "entities" / "e-nas.json").unlink()
    restored = restore_context(world, record["id"])
    assert restored["reconstructed"] is False
    assert restored["rendered"] is None
    assert restored["rendered_fingerprint"] is None
    assert restored["cache_hit"] is False


def test_registry_render_prints_prompt_text(tmp_path: Path) -> None:
    world = _world(tmp_path)
    created = json.loads(_invoke("registry", "create", str(world), "--name", "Ops", "--entity-id", "e-nas").output)
    rendered = _invoke("registry", "render", str(world), created["id"])
    assert rendered.exit_code == 0, rendered.output
    assert rendered.output.startswith("worldgen-prepared-context")
    assert not rendered.output.lstrip().startswith("{")


def test_registry_render_fails_when_an_input_is_missing(tmp_path: Path) -> None:
    world = _world(tmp_path)
    created = json.loads(
        _invoke(
            "registry",
            "create",
            str(world),
            "--name",
            "Ops",
            "--entity-id",
            "e-nas",
            "--no-world-definition",
        ).output
    )
    (world / "entities" / "e-nas.json").unlink()
    rendered = _invoke("registry", "render", str(world), created["id"])
    assert rendered.exit_code != 0
    restored = json.loads(_invoke("registry", "restore", str(world), created["id"]).output)
    assert restored["rendered"] is None
    assert restored["reconstructed"] is False


def test_inspect_and_cache_status_leave_the_head_unchanged(tmp_path: Path) -> None:
    world = _world(tmp_path)
    backend = MemoryBackend()
    record = create_context(world, name="Ops", entity_ids=["e-nas"], include_world_definition=False)
    prepare_context(world, record["id"], model="m", tokenizer="t", backend=backend)
    path = world / "context_registry" / f"{record['id']}.json"
    before = path.read_bytes()

    _entity(world, "e-nas", "renamed-label")
    inspected = inspect_context(world, record["id"], backend=backend)
    assert inspected["preparation_status"] == "stale"
    assert inspected["observed_at"] == NOW
    assert path.read_bytes() == before
    status = cache_status(world, backend=backend)
    assert status["contexts"][0]["preparation_status"] == "stale"
    assert status["contexts"][0]["observed_at"] == NOW
    assert path.read_bytes() == before

    _entity(world, "e-nas", LABEL)
    backend.store.clear()
    evicted = inspect_context(world, record["id"], backend=backend)
    assert evicted["cache_status"] == "absent"
    assert evicted["cache_reference"] is None
    assert path.read_bytes() == before
    cache_status(world, backend=backend)
    assert path.read_bytes() == before


def test_second_prepare_snapshots_a_semantic_change(tmp_path: Path) -> None:
    world = _world(tmp_path)
    record = create_context(world, name="Ops", entity_ids=["e-nas"], include_world_definition=False)
    prepare_context(world, record["id"], model="m", tokenizer="t")
    previous = get_context_record(world, record["id"])["fingerprints"]["semantic"]
    _entity(world, "e-nas", "renamed-label")
    prepare_context(world, record["id"], model="m", tokenizer="t")
    head = get_context_record(world, record["id"])
    snapshot = read_json(world / "context_registry" / "versions" / record["id"] / "1.json")
    assert snapshot["fingerprints"]["semantic"] == previous
    assert snapshot["lineage"]["version"] == 1
    assert head["fingerprints"]["semantic"] != previous
    assert head["lineage"]["version"] == 2
    assert head["lineage"]["extended_from_version"] is None


def test_unchanged_prepare_does_not_rewrite_the_head(tmp_path: Path) -> None:
    world = _world(tmp_path)
    record = create_context(world, name="Ops", entity_ids=["e-nas"])
    prepare_context(world, record["id"], model="m", tokenizer="t")
    path = world / "context_registry" / f"{record['id']}.json"
    path.chmod(0o444)
    try:
        again = prepare_context(world, record["id"], model="m", tokenizer="t")
    finally:
        path.chmod(0o644)
    assert again["preparation_status"] == "prepared"
    assert again["lifecycle"]["prepared_at"] == NOW
    assert not (world / "context_registry" / "versions" / record["id"]).exists()


def test_model_change_updates_the_head_without_a_snapshot(tmp_path: Path) -> None:
    world = _world(tmp_path)
    record = create_context(world, name="Ops", entity_ids=["e-nas"])
    prepared = prepare_context(world, record["id"], model="model-a", tokenizer="tok-a")
    updated = prepare_context(world, record["id"], model="model-b", tokenizer="tok-a")
    assert updated["inference"]["model_fingerprint"] == "model-b"
    assert updated["inference"]["model_fingerprint"] != prepared["inference"]["model_fingerprint"]
    assert updated["fingerprints"]["semantic"] == prepared["fingerprints"]["semantic"]
    assert updated["fingerprints"]["cache_compatibility"] != prepared["fingerprints"]["cache_compatibility"]
    assert updated["lineage"]["version"] == 1
    assert not (world / "context_registry" / "versions" / record["id"]).exists()


def test_extend_snapshots_the_previous_composition(tmp_path: Path) -> None:
    world = _world(tmp_path)
    _entity(world, "e-other", "other")
    record = create_context(world, name="Ops", entity_ids=["e-nas"], include_world_definition=False)
    prepare_context(world, record["id"], model="m", tokenizer="t")
    extended = extend_context(world, record["id"], entity_ids=["e-nas", "e-other"])
    snapshot = read_json(world / "context_registry" / "versions" / record["id"] / "1.json")
    assert snapshot["composition"]["entity_ids"] == ["e-nas"]
    assert snapshot["preparation_status"] == "prepared"
    assert extended["id"] == record["id"]
    assert extended["composition"]["entity_ids"] == ["e-nas", "e-other"]
    assert extended["preparation_status"] == "unprepared"
    assert extended["fingerprints"] == {"semantic": None, "rendered": None, "cache_compatibility": None}
    assert extended["source_revisions"] == {}
    assert extended["inference"]["cache_status"] == "absent"
    assert extended["inference"]["cache_reference"] is None
    assert extended["inference"]["model_fingerprint"] is None
    assert extended["inference"]["tokenizer_fingerprint"] is None
    assert extended["lineage"]["version"] == 2
    assert extended["lineage"]["extended_from_version"] == 1
    assert extended["reality"] == "observed"
    listed = list_contexts(world)
    assert [item["id"] for item in listed] == [record["id"]]

    with pytest.raises(ValueError, match="composition unchanged"):
        extend_context(world, record["id"], entity_ids=["e-other", "e-nas"])
    with pytest.raises(ValueError, match="different composition"):
        create_context(world, name="Ops", entity_ids=["e-nas"])
    same = create_context(world, name="Ops", entity_ids=["e-nas", "e-other"], include_world_definition=False)
    assert same["id"] == record["id"]

    versions = list_versions(world, record["id"])
    assert [item["version"] for item in versions] == [1, 2]
    assert versions[0]["semantic"] == snapshot["fingerprints"]["semantic"]
    assert versions[0]["preparation_status"] == "prepared"
    assert versions[0]["path"] == f"context_registry/versions/{record['id']}/1.json"
    assert versions[1]["path"] == f"context_registry/{record['id']}.json"
    assert get_context_version(world, record["id"], 1)["composition"]["entity_ids"] == ["e-nas"]
    assert get_context_version(world, record["id"], 2)["preparation_status"] == "unprepared"
    with pytest.raises(FileNotFoundError):
        get_context_version(world, record["id"], 3)

    assert validate_world(world) == []
    indexed = [row[0] for row in sqlite3.connect(rebuild_index(world)).execute("SELECT id FROM records")]
    assert record["id"] not in indexed


def test_extend_rejects_retired_and_invalidated_heads(tmp_path: Path) -> None:
    world = _world(tmp_path)
    _entity(world, "e-other", "other")
    record = create_context(world, name="Ops", entity_ids=["e-nas"])
    invalidate_context(world, record["id"])
    with pytest.raises(ValueError, match="invalidated"):
        extend_context(world, record["id"], entity_ids=["e-other"])
    retire_context(world, record["id"])
    with pytest.raises(ValueError, match="retired"):
        extend_context(world, record["id"], entity_ids=["e-other"])
    with pytest.raises(FileNotFoundError):
        extend_context(world, "pctx-missing", entity_ids=["e-other"])


def test_registry_extend_versions_and_show_cli(tmp_path: Path) -> None:
    world = _world(tmp_path)
    _entity(world, "e-other", "other")
    created = json.loads(
        _invoke(
            "registry",
            "create",
            str(world),
            "--name",
            "Ops",
            "--entity-id",
            "e-nas",
            "--include-world-definition",
        ).output
    )
    context_id = created["id"]
    noted = _invoke("registry", "extend", str(world), context_id, "--note", "keep the entity")
    assert noted.exit_code == 0, noted.output
    noted_record = json.loads(noted.output)
    assert noted_record["composition"]["entity_ids"] == ["e-nas"]
    assert noted_record["composition"]["include_world_definition"] is True
    assert noted_record["composition"]["note"] == "keep the entity"

    both = _invoke(
        "registry",
        "extend",
        str(world),
        context_id,
        "--include-world-definition",
        "--no-world-definition",
    )
    assert both.exit_code != 0

    replaced = _invoke("registry", "extend", str(world), context_id, "--entity-id", "e-other")
    assert replaced.exit_code == 0, replaced.output
    assert json.loads(replaced.output)["composition"]["entity_ids"] == ["e-other"]

    versions = json.loads(_invoke("registry", "versions", str(world), context_id).output)
    assert [item["version"] for item in versions] == [1, 2, 3]
    shown = json.loads(_invoke("registry", "show", str(world), context_id, "--version", "1").output)
    assert shown["composition"]["entity_ids"] == ["e-nas"]
    assert shown["composition"]["note"] is None
    missing = _invoke("registry", "show", str(world), context_id, "--version", "9")
    assert missing.exit_code != 0
    head = json.loads(_invoke("registry", "show", str(world), context_id).output)
    assert head["lineage"]["version"] == 3


def test_revalidate_world_probes_and_refreshes_stale_manifests(tmp_path: Path) -> None:
    from worldgen.context_registry import revalidate_world

    world = _world(tmp_path)
    backend = MemoryBackend()
    record = create_context(world, name="Ops", entity_ids=["e-nas"], include_world_definition=False)
    prepare_context(world, record["id"], model="m", tokenizer="t", backend=backend)

    # clean world: nothing refreshed
    clean = revalidate_world(world, backend=backend)
    assert [item["id"] for item in clean["contexts"]] == [record["id"]]
    assert clean["contexts"][0]["preparation_status"] == "prepared"
    assert clean["refreshed"] == []

    # referenced input changes: manifest goes stale; revalidation persists the observation
    _entity(world, "e-nas", "renamed-label")
    stale = revalidate_world(world, backend=backend)
    assert stale["contexts"][0]["registry_stale"] is True
    assert stale["refreshed"] == [record["id"]]
    assert stale["contexts"][0]["manifest_updated"] is True
    refreshed = get_context_record(world, record["id"])
    assert refreshed["preparation_status"] == "stale"
    assert refreshed["lifecycle"]["cache_verified_at"]

    result = _invoke("registry", "revalidate", str(world))
    assert result.exit_code == 0, result.output
    payload = json.loads(result.output)
    # The CLI run resolves the recorded "memory" backend fresh (empty store), so the
    # cache reference probes as absent and the manifest refreshes again. That is the
    # intended semantics: revalidation persists what the live probe observes.
    assert payload["refreshed"] == [record["id"]]
    assert payload["contexts"][0]["preparation_status"] == "stale"


def test_revalidate_temporal_action_maps_to_inspect_and_refresh(tmp_path: Path) -> None:
    from worldgen.context_registry import plan_temporal_actions

    actions = plan_temporal_actions({"type": "revalidate"})
    assert "inspect" in actions
    assert "refresh" in actions
