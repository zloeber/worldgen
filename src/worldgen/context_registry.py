"""Durable registry of prepared model contexts.

A registered context points at Worldgen records. It does not copy them into the
knowledge graph and it does not treat a KV cache as truth. Three states stay distinct:

- registered: the manifest exists
- prepared: semantic inputs were rendered and fingerprinted
- cached: a backend currently reports a compatible computational representation

``contexts/`` remains the compiled task Context. This module writes ``context_registry/``.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .context import get_context
from .kv_cache import KVCacheBackend, get_backend
from .utils import read_json, stable_id, utc_now, write_json

SCHEMA_VERSION = "1.0.0"
RENDERER_VERSION = "1.0.0"
REGISTRY_DIR = "context_registry"
RECORD_TYPE = "context_registry"

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,127}$")
_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_TIME = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
_SECRET = re.compile(r"(?i)\b(api[_-]?key|secret|password|token)\b\s*[:=]")

_TEMPORAL_ACTIONS = {
    "agent_waking": ["inspect", "restore"],
    "agent_dormant": ["inspect"],
    "world_changed": ["inspect"],
    "context_expiring": ["inspect"],
    "simulation_created": ["branch"],
    "prewarm": ["prepare"],
    "revalidate": ["inspect", "refresh"],
}


def plan_temporal_actions(event: dict[str, Any]) -> list[str]:
    """Map a temporal event onto registry actions. No scheduler is required or contacted.

    A ``revalidate`` event (the Chronos-driven revalidation trigger) maps to
    inspect-then-refresh: probe the manifest for drift, then persist the live
    preparation and cache fields when the probe says they changed.
    """
    kind = event.get("type") if isinstance(event, dict) else None
    if kind not in _TEMPORAL_ACTIONS:
        raise ValueError(f"unknown temporal event: {kind}")
    return list(_TEMPORAL_ACTIONS[kind])


def _live_view(record: dict[str, Any]) -> dict[str, Any]:
    """The mutable live view of a manifest; identity, fingerprints, and lineage are protected."""
    return {
        "preparation_status": record.get("preparation_status"),
        "registry_status": record.get("registry_status"),
        "inference": record.get("inference"),
        "reality": record.get("reality"),
        "cache_verified_at": (record.get("lifecycle") or {}).get("cache_verified_at"),
    }


def revalidate_world(world_path: Path, *, backend: KVCacheBackend | None = None) -> dict[str, Any]:
    """Chronos-driven revalidation over every registered context.

    For each manifest: probe (read-only) for drift, staleness, and expiry; when
    the live fields changed, persist them with ``refresh``. Returns a per-context
    report plus the planned actions from a ``world_changed`` temporal event.
    """
    world_path = Path(world_path)
    contexts = []
    refreshed: list[str] = []
    for summary in list_contexts(world_path):
        context_id = summary["id"]
        before = _live_view(get_context_record(world_path, context_id))
        probe = inspect_context(world_path, context_id, backend=backend)
        # persist whenever the probe observed anything the manifest does not record yet
        changed = (
            probe.get("preparation_status") != before["preparation_status"]
            or probe.get("cache_status") != (before["inference"] or {}).get("cache_status")
            or probe.get("cache_reference") != (before["inference"] or {}).get("cache_reference")
        )
        if changed:
            refresh_context(world_path, context_id, backend=backend)
            refreshed.append(context_id)
        contexts.append(
            {
                "id": context_id,
                "preparation_status": probe.get("preparation_status"),
                "registry_stale": probe.get("preparation_status") == "stale",
                "expired": probe.get("expired"),
                "reconstructable": probe.get("reconstructable"),
                "cache_status": probe.get("cache_status"),
                "manifest_updated": changed,
            }
        )
    return {
        "world_id": str(read_json(world_path / "world.json")["id"]),
        "contexts": contexts,
        "refreshed": refreshed,
        "suggested_actions": plan_temporal_actions({"type": "world_changed"}),
    }


def create_context(
    world_path: Path,
    *,
    name: str,
    domain: str | None = None,
    project: str | None = None,
    agent: str | None = None,
    task: str | None = None,
    compiled_context_id: str | None = None,
    entity_ids: list[str] | None = None,
    construct_ids: list[str] | None = None,
    include_world_definition: bool = True,
    note: str | None = None,
) -> dict[str, Any]:
    world = _require_world(world_path)
    scope = _scope(
        world,
        domain=domain,
        project=project,
        agent=agent,
        task=task,
        compiled_context_id=compiled_context_id,
    )
    composition = _composition(
        world_path,
        compiled_context_id=compiled_context_id,
        entity_ids=entity_ids,
        construct_ids=construct_ids,
        include_world_definition=include_world_definition,
        note=note,
    )
    context_id = stable_id("pctx", world["id"], _checked_name(name), _canonical(scope))
    path = _manifest_path(world_path, context_id)
    if path.is_file():
        existing = read_json(path)
        if existing.get("registry_status") == "retired":
            raise ValueError(f"context is retired: {context_id}")
        if existing.get("composition") != composition:
            raise ValueError(
                f"context already registered with a different composition: {context_id}. Use extend to change it."
            )
        return existing
    record = _blank(
        context_id=context_id,
        name=_checked_name(name),
        scope=scope,
        composition=composition,
        reality="observed",
        lineage={"parent_id": None, "source_id": None, "scenario": None},
        expires_at=None,
    )
    _write(world_path, record)
    return record


def list_contexts(world_path: Path) -> list[dict[str, Any]]:
    _require_world(world_path)
    directory = world_path / REGISTRY_DIR
    if not directory.is_dir():
        return []
    summaries = []
    for path in sorted(directory.glob("*.json")):
        record = read_json(path)
        if isinstance(record, dict) and record.get("record_type") == RECORD_TYPE:
            summaries.append(_summary(record))
    return summaries


def get_context_record(world_path: Path, context_id: str) -> dict[str, Any]:
    _require_world(world_path)
    path = _manifest_path(world_path, context_id)
    if not path.is_file():
        raise FileNotFoundError(f"registered context not found: {context_id}")
    record = read_json(path)
    if record.get("record_type") != RECORD_TYPE:
        raise ValueError(f"not a context registry manifest: {context_id}")
    return record


def prepare_context(
    world_path: Path,
    context_id: str,
    *,
    model: str | None = None,
    tokenizer: str | None = None,
    inference_config: dict[str, Any] | None = None,
    backend: KVCacheBackend | None = None,
) -> dict[str, Any]:
    record = get_context_record(world_path, context_id)
    if record["registry_status"] != "registered":
        raise ValueError(f"context is not registered: {context_id}")
    config = _config(inference_config)
    model_fp = _fingerprint_label(model)
    tokenizer_fp = _fingerprint_label(tokenizer)
    fingerprints = fingerprints_for(
        world_path,
        record,
        model=model_fp,
        tokenizer=tokenizer_fp,
        inference_config=config,
    )
    stored = record.get("fingerprints") or {}
    if (
        stored.get("semantic") == fingerprints["semantic"]
        and stored.get("rendered") == fingerprints["rendered"]
        and stored.get("cache_compatibility") == fingerprints["cache_compatibility"]
    ):
        return record
    stored_semantic = stored.get("semantic")
    if isinstance(stored_semantic, str) and stored_semantic != fingerprints["semantic"]:
        _snapshot_head(world_path, record)
        record["lineage"]["version"] = _lineage_version(record) + 1
    active = backend or get_backend()
    report = active.prepare(compatibility_fingerprint=fingerprints["cache_compatibility"])
    now = utc_now()
    record["preparation_status"] = "prepared"
    record["renderer_version"] = RENDERER_VERSION
    record["fingerprints"] = {
        "semantic": fingerprints["semantic"],
        "rendered": fingerprints["rendered"],
        "cache_compatibility": fingerprints["cache_compatibility"],
    }
    record["source_revisions"] = fingerprints["source_revisions"]
    record["inference"]["model_fingerprint"] = model_fp
    record["inference"]["tokenizer_fingerprint"] = tokenizer_fp
    record["inference"]["inference_config"] = config
    _apply_report(record, report)
    record["lifecycle"]["prepared_at"] = now
    record["lifecycle"]["updated_at"] = now
    record["lifecycle"]["cache_verified_at"] = now
    _write(world_path, record)
    return record


def inspect_context(
    world_path: Path,
    context_id: str,
    *,
    backend: KVCacheBackend | None = None,
) -> dict[str, Any]:
    """Probe a registered context without writing the manifest."""
    record = json.loads(json.dumps(get_context_record(world_path, context_id)))
    return _probe(world_path, record, backend=backend)


def refresh_context(
    world_path: Path,
    context_id: str,
    *,
    backend: KVCacheBackend | None = None,
) -> dict[str, Any]:
    """Persist the live preparation and cache fields. Fingerprints stay as recorded."""
    record = get_context_record(world_path, context_id)
    protected = {
        key: json.loads(json.dumps(record[key]))
        for key in ("fingerprints", "source_revisions", "composition", "scope", "lineage")
    }
    report = _probe(world_path, record, backend=backend)
    record.update(protected)
    _write(world_path, record)
    return report


def restore_context(
    world_path: Path,
    context_id: str,
    *,
    backend: KVCacheBackend | None = None,
) -> dict[str, Any]:
    inspected = inspect_context(world_path, context_id, backend=backend)
    rendered = None
    rendered_fingerprint = None
    if inspected["reconstructable"]:
        record = get_context_record(world_path, context_id)
        rendered = render_context(world_path, record)
        rendered_fingerprint = fingerprints_for(
            world_path,
            record,
            model=record["inference"].get("model_fingerprint") or "unspecified",
            tokenizer=record["inference"].get("tokenizer_fingerprint") or "unspecified",
            inference_config=record["inference"].get("inference_config") or {},
        )["rendered"]
    return {
        **inspected,
        "cache_hit": inspected["reusable"],
        "reconstructed": inspected["reconstructable"],
        "rendered": rendered,
        "rendered_fingerprint": rendered_fingerprint,
    }


def branch_context(
    world_path: Path,
    parent_id: str,
    *,
    name: str,
    scenario: str,
    expires_at: str | None = None,
) -> dict[str, Any]:
    parent = get_context_record(world_path, parent_id)
    checked_name = _checked_name(name)
    checked_scenario = _checked_prose(scenario, "scenario")
    if not checked_scenario:
        raise ValueError("scenario is required")
    checked_expiry = _checked_time(expires_at)
    context_id = stable_id("pctx", parent_id, checked_name, checked_scenario)
    path = _manifest_path(world_path, context_id)
    if path.is_file():
        existing = read_json(path)
        if existing.get("lineage", {}).get("scenario") != checked_scenario:
            raise ValueError(f"branch already exists with a different scenario: {context_id}")
        return existing
    source_id = parent["lineage"].get("source_id") or parent["id"]
    record = _blank(
        context_id=context_id,
        name=checked_name,
        scope=dict(parent["scope"]),
        composition=json.loads(json.dumps(parent["composition"])),
        reality="hypothetical",
        lineage={"parent_id": parent["id"], "source_id": source_id, "scenario": checked_scenario},
        expires_at=checked_expiry,
    )
    _write(world_path, record)
    return record


def invalidate_context(
    world_path: Path,
    context_id: str,
    *,
    backend: KVCacheBackend | None = None,
) -> dict[str, Any]:
    record = get_context_record(world_path, context_id)
    active = backend or get_backend(record["inference"].get("cache_backend") or "metadata-only")
    report = active.invalidate(record["inference"].get("cache_reference"))
    _apply_report(record, report)
    now = utc_now()
    record["preparation_status"] = "invalidated"
    record["lifecycle"]["invalidated_at"] = now
    record["lifecycle"]["updated_at"] = now
    _write(world_path, record)
    return record


def retire_context(
    world_path: Path,
    context_id: str,
    *,
    backend: KVCacheBackend | None = None,
) -> dict[str, Any]:
    record = invalidate_context(world_path, context_id, backend=backend)
    record["registry_status"] = "retired"
    record["lifecycle"]["retired_at"] = utc_now()
    record["lifecycle"]["updated_at"] = record["lifecycle"]["retired_at"]
    _write(world_path, record)
    return record


def extend_context(
    world_path: Path,
    context_id: str,
    *,
    compiled_context_id: str | None = None,
    entity_ids: list[str] | None = None,
    construct_ids: list[str] | None = None,
    include_world_definition: bool | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    """Replace the head composition and keep the previous head as an immutable version."""
    record = get_context_record(world_path, context_id)
    if record["registry_status"] == "retired":
        raise ValueError(f"context is retired: {context_id}")
    if record["registry_status"] != "registered":
        raise ValueError(f"context is not registered: {context_id}")
    if record["preparation_status"] == "invalidated":
        raise ValueError(f"context is invalidated: {context_id}")
    current = record["composition"]
    composition = _composition(
        world_path,
        compiled_context_id=current.get("compiled_context_id") if compiled_context_id is None else compiled_context_id,
        entity_ids=list(current.get("entity_ids") or []) if entity_ids is None else entity_ids,
        construct_ids=list(current.get("construct_ids") or []) if construct_ids is None else construct_ids,
        include_world_definition=current.get("include_world_definition", True)
        if include_world_definition is None
        else include_world_definition,
        note=current.get("note") if note is None else note,
    )
    if composition == current:
        raise ValueError(f"composition unchanged: {context_id}")
    _snapshot_head(world_path, record)
    version = _lineage_version(record)
    record["lineage"]["version"] = version + 1
    record["lineage"]["extended_from_version"] = version
    record["composition"] = composition
    record["preparation_status"] = "unprepared"
    record["fingerprints"] = {"semantic": None, "rendered": None, "cache_compatibility": None}
    record["source_revisions"] = {}
    record["inference"]["cache_status"] = "absent"
    record["inference"]["cache_reference"] = None
    record["inference"]["model_fingerprint"] = None
    record["inference"]["tokenizer_fingerprint"] = None
    record["lifecycle"]["updated_at"] = utc_now()
    _write(world_path, record)
    return record


def list_versions(world_path: Path, context_id: str) -> list[dict[str, Any]]:
    head = get_context_record(world_path, context_id)
    rows = []
    directory = world_path / REGISTRY_DIR / "versions" / context_id
    if directory.is_dir():
        for path in sorted(directory.glob("*.json")):
            record = read_json(path)
            if isinstance(record, dict) and record.get("record_type") == RECORD_TYPE:
                rows.append(_version_summary(world_path, record, path))
    rows.append(_version_summary(world_path, head, _manifest_path(world_path, context_id)))
    rows.sort(key=lambda item: item["version"])
    return rows


def get_context_version(world_path: Path, context_id: str, version: int) -> dict[str, Any]:
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise FileNotFoundError(f"registered context version not found: {context_id} version {version}")
    head = get_context_record(world_path, context_id)
    if version == _lineage_version(head):
        return head
    path = world_path / REGISTRY_DIR / "versions" / context_id / f"{version}.json"
    if not path.is_file():
        raise FileNotFoundError(f"registered context version not found: {context_id} version {version}")
    record = read_json(path)
    if record.get("record_type") != RECORD_TYPE:
        raise ValueError(f"not a context registry manifest: {context_id}")
    return record


def cache_status(world_path: Path, *, backend: KVCacheBackend | None = None) -> dict[str, Any]:
    active = backend or get_backend()
    contexts = []
    for summary in list_contexts(world_path):
        contexts.append(inspect_context(world_path, summary["id"], backend=active))
    return {"backend": active.capabilities(), "contexts": contexts}


def render_context(world_path: Path, record: dict[str, Any], *, renderer_version: str = RENDERER_VERSION) -> str:
    inputs = _load_inputs(world_path, record["composition"])
    lines = [
        f"worldgen-prepared-context {SCHEMA_VERSION}",
        f"renderer {renderer_version}",
        f"id {record['id']}",
        f"name {record['name']}",
        f"reality {record['reality']}",
        "scope " + _canonical(record["scope"]),
    ]
    parent_id = record.get("lineage", {}).get("parent_id")
    scenario = record.get("lineage", {}).get("scenario")
    note = record.get("composition", {}).get("note")
    if parent_id:
        lines.append(f"parent {parent_id}")
    if scenario:
        lines.append(f"scenario {scenario}")
    if note:
        lines.append(f"note {note}")
    for ref, payload in inputs:
        lines.append(f"## {ref}")
        lines.append(payload if isinstance(payload, str) else _canonical(payload))
    return "\n".join(lines) + "\n"


def fingerprints_for(
    world_path: Path,
    record: dict[str, Any],
    *,
    model: str = "unspecified",
    tokenizer: str = "unspecified",
    inference_config: dict[str, Any] | None = None,
    renderer_version: str = RENDERER_VERSION,
) -> dict[str, Any]:
    """Return semantic, rendered, and cache-compatibility fingerprints for the current inputs."""
    inputs = _load_inputs(world_path, record["composition"])
    source_revisions = {ref: _payload_digest(payload) for ref, payload in inputs}
    semantic = _digest(
        _canonical(
            {
                "scope": record["scope"],
                "reality": record["reality"],
                "composition": record["composition"],
                "lineage": {
                    "parent_id": record.get("lineage", {}).get("parent_id"),
                    "source_id": record.get("lineage", {}).get("source_id"),
                    "scenario": record.get("lineage", {}).get("scenario"),
                },
                "inputs": [{"ref": ref, "sha256": digest} for ref, digest in source_revisions.items()],
            }
        )
    )
    rendered = _digest(render_context(world_path, record, renderer_version=renderer_version))
    compatibility = _digest(
        _canonical(
            {
                "rendered": rendered,
                "model": model,
                "tokenizer": tokenizer,
                "config": _config(inference_config),
            }
        )
    )
    return {
        "semantic": semantic,
        "rendered": rendered,
        "cache_compatibility": compatibility,
        "source_revisions": source_revisions,
    }


def _blank(
    *,
    context_id: str,
    name: str,
    scope: dict[str, str],
    composition: dict[str, Any],
    reality: str,
    lineage: dict[str, Any],
    expires_at: str | None,
) -> dict[str, Any]:
    now = utc_now()
    stored_lineage = dict(lineage)
    stored_lineage.setdefault("version", 1)
    if "extended_from_version" not in stored_lineage:
        stored_lineage["extended_from_version"] = None
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": RECORD_TYPE,
        "id": context_id,
        "name": name,
        "scope": scope,
        "registry_status": "registered",
        "preparation_status": "unprepared",
        "reality": reality,
        "composition": composition,
        "source_revisions": {},
        "fingerprints": {"semantic": None, "rendered": None, "cache_compatibility": None},
        "inference": {
            "model_fingerprint": None,
            "tokenizer_fingerprint": None,
            "cache_backend": None,
            "cache_reference": None,
            "cache_status": "absent",
            "inference_config": {},
        },
        "lineage": stored_lineage,
        "sharing": {"mode": "isolated"},
        "renderer_version": RENDERER_VERSION,
        "lifecycle": {
            "created_at": now,
            "updated_at": now,
            "prepared_at": None,
            "cache_verified_at": None,
            "invalidated_at": None,
            "retired_at": None,
            "expires_at": expires_at,
        },
    }


def _summary(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": record["id"],
        "name": record["name"],
        "scope": record["scope"],
        "registry_status": record["registry_status"],
        "preparation_status": record["preparation_status"],
        "reality": record["reality"],
        "cache_status": record["inference"]["cache_status"],
        "cache_backend": record["inference"]["cache_backend"],
        "parent_id": record["lineage"].get("parent_id"),
    }


def _probe(world_path: Path, record: dict[str, Any], *, backend: KVCacheBackend | None) -> dict[str, Any]:
    now = utc_now()
    expired = _expired(record, now)
    try:
        current = fingerprints_for(
            world_path,
            record,
            model=record["inference"].get("model_fingerprint") or "unspecified",
            tokenizer=record["inference"].get("tokenizer_fingerprint") or "unspecified",
            inference_config=record["inference"].get("inference_config") or {},
            renderer_version=RENDERER_VERSION,
        )
        reconstructable = True
        current_semantic = current["semantic"]
        current_compatibility = current["cache_compatibility"]
    except FileNotFoundError:
        reconstructable = False
        current_semantic = None
        current_compatibility = record["fingerprints"].get("cache_compatibility")
    stored_semantic = record["fingerprints"].get("semantic")
    drifted = stored_semantic is not None and current_semantic is not None and stored_semantic != current_semantic
    if record["preparation_status"] == "prepared" and (not reconstructable or drifted or expired):
        record["preparation_status"] = "stale"
    active = backend or get_backend(record["inference"].get("cache_backend") or "metadata-only")
    report = active.inspect(
        record["inference"].get("cache_reference"),
        compatibility_fingerprint=current_compatibility,
    )
    _apply_report(record, report)
    record["lifecycle"]["cache_verified_at"] = now
    record["lifecycle"]["updated_at"] = now
    reusable = (
        record["registry_status"] == "registered"
        and record["preparation_status"] == "prepared"
        and record["inference"]["cache_status"] == "present"
        and reconstructable
        and not expired
    )
    return {
        "id": record["id"],
        "registry_status": record["registry_status"],
        "preparation_status": record["preparation_status"],
        "reality": record["reality"],
        "cache_status": record["inference"]["cache_status"],
        "cache_backend": record["inference"]["cache_backend"],
        "cache_reference": record["inference"]["cache_reference"],
        "reusable": reusable,
        "expired": expired,
        "reconstructable": reconstructable,
        "observed_at": now,
        "detail": report.detail,
    }


def _snapshot_head(world_path: Path, record: dict[str, Any]) -> None:
    version = _lineage_version(record)
    directory = world_path / REGISTRY_DIR / "versions" / record["id"]
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{version}.json"
    if path.exists():
        raise ValueError(f"context version already exists: {record['id']} version {version}")
    path.write_bytes(_manifest_path(world_path, record["id"]).read_bytes())


def _lineage_version(record: dict[str, Any]) -> int:
    lineage = record.get("lineage")
    value = lineage.get("version") if isinstance(lineage, dict) else None
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return 1


def _version_summary(world_path: Path, record: dict[str, Any], path: Path) -> dict[str, Any]:
    return {
        "version": _lineage_version(record),
        "semantic": record.get("fingerprints", {}).get("semantic"),
        "preparation_status": record.get("preparation_status"),
        "path": path.relative_to(world_path).as_posix(),
    }


def _apply_report(record: dict[str, Any], report: Any) -> None:
    record["inference"]["cache_backend"] = report.backend
    if report.cached and report.cache_reference and report.compatible:
        record["inference"]["cache_status"] = "present"
        record["inference"]["cache_reference"] = report.cache_reference
    elif report.cached and report.compatible is False and report.cache_reference:
        record["inference"]["cache_status"] = "incompatible"
        record["inference"]["cache_reference"] = report.cache_reference
    else:
        record["inference"]["cache_status"] = "absent"
        record["inference"]["cache_reference"] = None


def _require_world(world_path: Path) -> dict[str, Any]:
    path = world_path / "world.json"
    if not path.is_file():
        raise FileNotFoundError(f"not a World: {world_path}")
    record = read_json(path)
    if record.get("kind") != "World":
        raise ValueError(f"not a World: {world_path}")
    return record


def _scope(world: dict[str, Any], **labels: str | None) -> dict[str, str]:
    scope = {"world_id": world["id"]}
    for key in ("domain", "project", "agent", "task", "compiled_context_id"):
        value = labels.get(key)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or not _TOKEN.match(value):
            raise ValueError(f"invalid scope {key}")
        scope[key] = value
    return scope


def _composition(
    world_path: Path,
    *,
    compiled_context_id: str | None,
    entity_ids: list[str] | None,
    construct_ids: list[str] | None,
    include_world_definition: bool,
    note: str | None,
) -> dict[str, Any]:
    compiled = _checked_token(compiled_context_id, "compiled_context_id")
    if compiled:
        compiled_record = get_context(world_path, compiled)
        if compiled_record.get("kind") != "Context":
            raise ValueError(f"not a compiled Context: {compiled}")
    entities = _checked_ids(world_path, entity_ids, folder="entities", label="entity")
    constructs = _checked_constructs(world_path, construct_ids)
    return {
        "include_world_definition": bool(include_world_definition),
        "compiled_context_id": compiled,
        "entity_ids": entities,
        "construct_ids": constructs,
        "note": _checked_prose(note, "note") or None,
    }


def _checked_constructs(world_path: Path, construct_ids: list[str] | None) -> list[str]:
    found = []
    for construct_id in _checked_ids(world_path, construct_ids, folder="proposals", label="construct"):
        record = read_json(world_path / "proposals" / f"{construct_id}.json")
        if record.get("proposal_type") != "semantic_construct":
            raise ValueError(f"not a semantic construct: {construct_id}")
        found.append(construct_id)
    return found


def _checked_ids(world_path: Path, values: list[str] | None, *, folder: str, label: str) -> list[str]:
    if not values:
        return []
    cleaned = []
    for value in values:
        token = _checked_token(value, label)
        if token is None:
            raise ValueError(f"invalid {label} id")
        if not (world_path / folder / f"{token}.json").is_file():
            raise ValueError(f"unknown {label}: {token}")
        if token not in cleaned:
            cleaned.append(token)
    return sorted(cleaned)


def _load_inputs(world_path: Path, composition: dict[str, Any]) -> list[tuple[str, Any]]:
    items: list[tuple[str, Any]] = []
    if composition.get("include_world_definition"):
        items.append(("world.json#projection", _world_projection(_require_world(world_path))))
    compiled = composition.get("compiled_context_id")
    if compiled:
        json_path = world_path / "contexts" / f"{compiled}.json"
        md_path = world_path / "contexts" / f"{compiled}.md"
        if not json_path.is_file() or not md_path.is_file():
            raise FileNotFoundError(f"compiled context inputs missing: {compiled}")
        items.append((f"contexts/{compiled}.json", read_json(json_path)))
        items.append((f"contexts/{compiled}.md", md_path.read_text(encoding="utf-8")))
    for entity_id in composition.get("entity_ids") or []:
        path = world_path / "entities" / f"{entity_id}.json"
        if not path.is_file():
            raise FileNotFoundError(f"entity input missing: {entity_id}")
        items.append((f"entities/{entity_id}.json", read_json(path)))
    for construct_id in composition.get("construct_ids") or []:
        path = world_path / "proposals" / f"{construct_id}.json"
        if not path.is_file():
            raise FileNotFoundError(f"construct input missing: {construct_id}")
        items.append((f"proposals/{construct_id}.json", read_json(path)))
    return items


def _world_projection(world: dict[str, Any]) -> dict[str, Any]:
    definition = world.get("definition") if isinstance(world.get("definition"), dict) else None
    foundation = world.get("foundation") if isinstance(world.get("foundation"), dict) else None
    return {
        "id": world.get("id"),
        "name": world.get("name"),
        "description": world.get("description"),
        "definition": definition,
        "foundation": foundation,
    }


def _write(world_path: Path, record: dict[str, Any]) -> None:
    _write_path = _manifest_path(world_path, record["id"])
    write_json(_write_path, record)


def _manifest_path(world_path: Path, context_id: str) -> Path:
    if not _TOKEN.match(context_id):
        raise ValueError(f"invalid context id: {context_id}")
    return world_path / REGISTRY_DIR / f"{context_id}.json"


def _expired(record: dict[str, Any], now: str) -> bool:
    expires_at = record.get("lifecycle", {}).get("expires_at")
    return isinstance(expires_at, str) and bool(expires_at) and now >= expires_at


def _config(value: dict[str, Any] | None) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("inference config must be an object")
    cleaned: dict[str, Any] = {}
    for key in sorted(value):
        if not isinstance(key, str) or not _TOKEN.match(key):
            raise ValueError(f"invalid inference config key: {key}")
        item = value[key]
        if isinstance(item, bool) or item is None or isinstance(item, (int, float, str)):
            cleaned[key] = item
        else:
            raise ValueError(f"inference config {key} must be a scalar")
    return cleaned


def _fingerprint_label(value: str | None) -> str:
    if value is None or not str(value).strip():
        return "unspecified"
    text = str(value).strip()
    _reject_secret(text, "model fingerprint")
    return text


def _checked_name(name: str) -> str:
    cleaned = " ".join(str(name).split())
    if not _NAME.match(cleaned):
        raise ValueError(f"invalid context name: {name}")
    _reject_secret(cleaned, "name")
    return cleaned


def _checked_token(value: str | None, label: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not _TOKEN.match(value):
        raise ValueError(f"invalid {label}")
    return value


def _checked_prose(value: str | None, label: str) -> str:
    if value is None:
        return ""
    cleaned = str(value).strip()
    if len(cleaned) > 2000:
        raise ValueError(f"{label} is too long")
    _reject_secret(cleaned, label)
    return cleaned


def _checked_time(value: str | None) -> str | None:
    if value is None or value == "":
        return None
    if not _TIME.match(value):
        raise ValueError("expires_at must be UTC ISO-8601, YYYY-MM-DDTHH:MM:SSZ")
    return value


def _reject_secret(value: str, label: str) -> None:
    if _SECRET.search(value):
        raise ValueError(f"{label} must not contain secret material")


def _canonical(payload: Any) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _payload_digest(payload: Any) -> str:
    if isinstance(payload, str):
        return _digest(payload)
    return _digest(_canonical(payload))
