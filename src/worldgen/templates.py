from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from .characterize import ANSWER_FIELDS, DEFINITION_VERSION, STRING_FIELDS, validate_definition
from .contracts import CONTRACT_VERSION
from .review import register_acceptance_handler
from .utils import read_json, stable_id, utc_now, write_json

PROPOSAL_TYPE = "template_application"
TEMPLATE_FILE = "template.json"
BUNDLED_ROOT = Path(__file__).parent / "bundled_templates"
LOCAL_DIRNAME = "templates"

# Fields a template contributes. All are suggestions to review; none is enforced as schema or layout.
SUGGESTION_FIELDS = (
    "concepts",
    "relationship_types",
    "characterization_questions",
    "source_types",
    "operational_concerns",
    "example_agent_tasks",
    "context_hints",
    "related_recipes",
)
_SAFE_SEGMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _check_segment(label: str, value: str) -> str:
    if not isinstance(value, str) or not _SAFE_SEGMENT.fullmatch(value) or ".." in value:
        raise ValueError(f"invalid template {label}: {value!r}")
    return value


def _version_key(version: str) -> tuple[tuple[int, int | str], ...]:
    parts = re.split(r"[.\-+]", version)
    return tuple((0, int(p)) if p.isdigit() else (1, p) for p in parts)


def _content_hash(template: dict[str, Any]) -> str:
    canonical = json.dumps(template, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _validate_template(template: Any, path: Path, template_id: str, version: str) -> dict[str, Any]:
    if not isinstance(template, dict):
        raise ValueError(f"{path}: template must be an object")
    if template.get("id") != template_id or template.get("version") != version:
        raise ValueError(
            f"{path}: id/version {template.get('id')!r}/{template.get('version')!r} "
            f"must match directory {template_id!r}/{version!r}"
        )
    for field in ("name", "description"):
        if not isinstance(template.get(field), str) or not template[field].strip():
            raise ValueError(f"{path}: {field} must be a non-empty string")
    for field in SUGGESTION_FIELDS:
        value = template.get(field, [])
        if not isinstance(value, list) or not all(isinstance(item, str) and item.strip() for item in value):
            raise ValueError(f"{path}: {field} must be a list of non-empty strings")
    return template


def _scan_root(root: Path, source: str) -> dict[tuple[str, str], dict[str, Any]]:
    found: dict[tuple[str, str], dict[str, Any]] = {}
    if not root.is_dir():
        return found
    for path in sorted(root.glob(f"*/*/{TEMPLATE_FILE}")):
        version_dir = path.parent
        template_id, version = version_dir.parent.name, version_dir.name
        _check_segment("id", template_id)
        _check_segment("version", version)
        template = _validate_template(read_json(path), path, template_id, version)
        found[(template_id, version)] = {
            "id": template_id,
            "version": version,
            "name": template["name"],
            "description": template["description"],
            "source": source,
            "path": str(path),
            "content_hash": _content_hash(template),
            "template": template,
        }
    return found


def _portable_path(resolution: dict[str, Any]) -> str:
    """Path to persist in proposals. Bundled templates are package-relative so records carry no machine path."""
    if resolution["source"] == "bundled":
        return f"bundled_templates/{Path(resolution['path']).relative_to(BUNDLED_ROOT).as_posix()}"
    return resolution["path"]


def _resolve(world_path: Path) -> dict[tuple[str, str], dict[str, Any]]:
    bundled = _scan_root(BUNDLED_ROOT, "bundled")
    local = _scan_root(world_path / LOCAL_DIRNAME, "local")
    resolved = dict(bundled)
    for key, entry in local.items():
        entry["overrides_bundled"] = key in bundled
        resolved[key] = entry
    for entry in resolved.values():
        entry.setdefault("overrides_bundled", False)
        entry["overridden"] = entry["overrides_bundled"]
    return resolved


def list_templates(world_path: Path) -> list[dict[str, Any]]:
    """Resolved template metadata, one entry per (id, version). A local template overrides a bundled one explicitly."""
    resolved = _resolve(world_path)
    return [
        {k: v for k, v in resolved[key].items() if k != "template"}
        for key in sorted(resolved, key=lambda k: (k[0], _version_key(k[1])))
    ]


def _select(world_path: Path, template_id: str, version: str | None) -> dict[str, Any]:
    _check_segment("id", template_id)
    if version is not None:
        _check_segment("version", version)
    resolved = _resolve(world_path)
    versions = [v for (tid, v) in resolved if tid == template_id]
    if not versions:
        raise FileNotFoundError(f"template not found: {template_id}")
    if version is None:
        version = max(versions, key=_version_key)
    elif version not in versions:
        raise FileNotFoundError(f"template not found: {template_id}@{version}")
    return resolved[(template_id, version)]


def load_template(world_path: Path, template_id: str, version: str | None = None) -> dict[str, Any]:
    """Load a template (highest version when ``version`` is omitted) with a ``resolution`` block describing its origin."""
    entry = _select(world_path, template_id, version)
    template = copy.deepcopy(entry["template"])
    template["resolution"] = {
        "source": entry["source"],
        "path": entry["path"],
        "content_hash": entry["content_hash"],
        "overrides_bundled": entry["overrides_bundled"],
        "overridden": entry["overridden"],
    }
    return template


def _contributions(template: dict[str, Any]) -> dict[str, list[str]]:
    return {field: list(template.get(field, [])) for field in SUGGESTION_FIELDS}


def propose_template_application(
    world_path: Path,
    template_id: str,
    version: str | None = None,
    *,
    accepted_contribution_keys: list[str] | None = None,
) -> str:
    """Write a ``template_application`` proposal; never accepts it. Returns the proposal id."""
    template = load_template(world_path, template_id, version)
    proposed = _contributions(template)
    keys = list(SUGGESTION_FIELDS) if accepted_contribution_keys is None else list(accepted_contribution_keys)
    unknown = sorted(set(keys) - set(SUGGESTION_FIELDS))
    if unknown:
        raise ValueError(f"unknown contribution keys: {unknown}")
    accepted = {key: proposed[key] for key in SUGGESTION_FIELDS if key in keys}
    resolution = template["resolution"]
    body = {
        "template": {
            "id": template["id"],
            "version": template["version"],
            "name": template["name"],
            "source": resolution["source"],
            "path": _portable_path(resolution),
            "content_hash": resolution["content_hash"],
            "overrides_bundled": resolution["overrides_bundled"],
        },
        "proposed_contributions": proposed,
        "accepted_contributions": accepted,
    }
    counter = 0
    while True:
        proposal_id = stable_id(
            "proposal", PROPOSAL_TYPE, template["id"], template["version"], resolution["content_hash"], str(counter)
        )
        if not (world_path / "proposals" / f"{proposal_id}.json").exists():
            break
        counter += 1
    write_json(
        world_path / "proposals" / f"{proposal_id}.json",
        {
            "id": proposal_id,
            "kind": "Proposal",
            "contract_version": CONTRACT_VERSION,
            "created_at": utc_now(),
            "status": "proposed",
            "title": f"Apply template {template['id']}@{template['version']}",
            "proposal_type": PROPOSAL_TYPE,
            "approach": "template_application",
            "evidence_ids": [],
            "body": body,
        },
    )
    return proposal_id


def _validate_body(body: Any) -> dict[str, Any]:
    if not isinstance(body, dict):
        raise ValueError("template application body must be an object")
    info = body.get("template")
    if not isinstance(info, dict):
        raise ValueError("template application body needs a 'template' object")
    for key in ("id", "version", "source", "content_hash"):
        if not isinstance(info.get(key), str) or not info[key]:
            raise ValueError(f"template.{key} must be a non-empty string")
    if info["source"] not in ("bundled", "local"):
        raise ValueError(f"template.source must be 'bundled' or 'local', got {info['source']!r}")
    for name in ("proposed_contributions", "accepted_contributions"):
        contributions = body.get(name)
        if not isinstance(contributions, dict):
            raise ValueError(f"{name} must be an object")
        unknown = sorted(set(contributions) - set(SUGGESTION_FIELDS))
        if unknown:
            raise ValueError(f"{name} has unknown contribution keys: {unknown}")
        for key, items in contributions.items():
            if not isinstance(items, list) or not all(isinstance(item, str) for item in items):
                raise ValueError(f"{name}.{key} must be a list of strings")
    return body


def _definition_shell(proposal_id: str, now: str) -> dict[str, Any]:
    return {
        "version": DEFINITION_VERSION,
        **{name: "" if name in STRING_FIELDS else [] for name in ANSWER_FIELDS},
        "template_applications": [],
        "provenance": {
            "method": "template_only",
            "note": "definition created by a template application without a characterization",
            "proposal_id": proposal_id,
        },
        "updated_at": now,
    }


def _on_accept(world_path: Path, proposal: dict[str, Any]) -> None:
    body = _validate_body(proposal.get("body"))
    now = utc_now()
    world_file = world_path / "world.json"
    world = read_json(world_file)
    existing = world.get("definition")
    definition = validate_definition(existing) if isinstance(existing, dict) else _definition_shell(proposal["id"], now)
    info = body["template"]
    # Snapshot from the proposal: later template edits never rewrite what the user reviewed and accepted.
    definition["template_applications"] = [
        *definition["template_applications"],
        {
            "template_id": info["id"],
            "version": info["version"],
            "content_hash": info["content_hash"],
            "source": info["source"],
            "overrides_bundled": bool(info.get("overrides_bundled", False)),
            "applied_at": now,
            "proposal_id": proposal["id"],
            "proposed_contributions": copy.deepcopy(body["proposed_contributions"]),
            "accepted_contributions": copy.deepcopy(body["accepted_contributions"]),
        },
    ]
    definition["updated_at"] = now
    world["definition"] = definition
    world["updated_at"] = now
    write_json(world_file, world)


def register_template_handler() -> None:
    register_acceptance_handler(PROPOSAL_TYPE, _on_accept)


register_template_handler()
