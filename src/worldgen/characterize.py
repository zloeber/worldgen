from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .contracts import CONTRACT_VERSION
from .models import ModelConfig, complete_with_litellm
from .review import register_acceptance_handler
from .utils import read_json, stable_id, utc_now, write_json

DEFINITION_VERSION = "1.0.0"
PROPOSAL_TYPE = "world_characterization"

STRING_FIELDS = ("purpose", "scope")
LIST_FIELDS = (
    "boundaries",
    "intended_uses",
    "source_expectations",
    "agent_constraints",
    "assumptions",
    "open_questions",
)
TERMINOLOGY_FIELD = "terminology"
# Fields a user may answer. template_applications is managed by template proposals, not answers.
ANSWER_FIELDS = (*STRING_FIELDS, TERMINOLOGY_FIELD, *LIST_FIELDS)
DEFINITION_KEYS = frozenset(
    {
        "version",
        *ANSWER_FIELDS,
        "template_applications",
        "provenance",
        "updated_at",
    }
)


def _clean_string_list(name: str, value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{name} must be a list of strings")
    return [item.strip() for item in value if item.strip()]


def _clean_terminology(value: Any) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        raise ValueError("terminology must be a list of objects")
    entries: list[dict[str, Any]] = []
    for item in value:
        if not isinstance(item, dict) or not isinstance(item.get("term"), str) or not item["term"].strip():
            raise ValueError("terminology entries need a non-empty 'term'")
        entry: dict[str, Any] = {"term": item["term"].strip()}
        if "aliases" in item:
            entry["aliases"] = _clean_string_list("terminology aliases", item["aliases"])
        if "definition" in item:
            if not isinstance(item["definition"], str):
                raise ValueError("terminology definition must be a string")
            entry["definition"] = item["definition"].strip()
        unknown = set(item) - {"term", "aliases", "definition"}
        if unknown:
            raise ValueError(f"unknown terminology keys: {sorted(unknown)}")
        entries.append(entry)
    return entries


def _clean_field(name: str, value: Any) -> Any:
    if name in STRING_FIELDS:
        if not isinstance(value, str):
            raise ValueError(f"{name} must be a string")
        return value.strip()
    if name == TERMINOLOGY_FIELD:
        return _clean_terminology(value)
    return _clean_string_list(name, value)


def _empty_value(name: str) -> Any:
    return "" if name in STRING_FIELDS else []


def _is_blank(value: Any) -> bool:
    return value in ("", [], None)


def build_definition_from_answers(answers: dict[str, Any]) -> dict[str, Any]:
    """Deterministically map user answers to a definition body. Omitted answers stay empty."""
    unknown = sorted(set(answers) - set(ANSWER_FIELDS))
    if unknown:
        raise ValueError(f"unknown answer fields: {unknown}")
    definition: dict[str, Any] = {name: _empty_value(name) for name in ANSWER_FIELDS}
    for name, value in answers.items():
        definition[name] = _clean_field(name, value)
    if all(_is_blank(definition[name]) for name in ANSWER_FIELDS):
        raise ValueError("answers must include at least one non-empty field")
    return {
        "version": DEFINITION_VERSION,
        **definition,
        "template_applications": [],
        "provenance": {"method": "deterministic", "answered_fields": sorted(answers)},
        "updated_at": utc_now(),
    }


def validate_definition(definition: Any) -> dict[str, Any]:
    """Validate a definition body; raises ValueError on any structural problem."""
    if not isinstance(definition, dict):
        raise ValueError("definition must be an object")
    unknown = sorted(set(definition) - DEFINITION_KEYS)
    if unknown:
        raise ValueError(f"unknown definition keys: {unknown}")
    missing = sorted(DEFINITION_KEYS - set(definition))
    if missing:
        raise ValueError(f"missing definition keys: {missing}")
    if definition["version"] != DEFINITION_VERSION:
        raise ValueError(f"unsupported definition version: {definition['version']!r}")
    cleaned: dict[str, Any] = {"version": DEFINITION_VERSION}
    for name in ANSWER_FIELDS:
        cleaned[name] = _clean_field(name, definition[name])
    if not isinstance(definition["template_applications"], list):
        raise ValueError("template_applications must be a list")
    if not isinstance(definition["provenance"], dict):
        raise ValueError("provenance must be an object")
    if not isinstance(definition["updated_at"], str) or not definition["updated_at"]:
        raise ValueError("updated_at must be a non-empty string")
    cleaned["template_applications"] = definition["template_applications"]
    cleaned["provenance"] = definition["provenance"]
    cleaned["updated_at"] = definition["updated_at"]
    return cleaned


def _refine_prompt(definition: dict[str, Any]) -> str:
    supplied = {name: definition[name] for name in ANSWER_FIELDS if not _is_blank(definition[name])}
    return (
        "You refine a user's characterization of a knowledge 'world'. Return a JSON object containing ONLY "
        "improved wording for the fields given below. Do not add fields, facts, terms, or items the user "
        "did not provide. Keep the same JSON types.\n\n"
        f"{json.dumps(supplied, indent=2, sort_keys=True)}"
    )


def _refine_with_model(definition: dict[str, Any], model: ModelConfig) -> dict[str, Any]:
    """Return a refined copy. Only fields the user supplied can change; everything else is discarded."""
    payload = complete_with_litellm(model, _refine_prompt(definition))
    refined = dict(definition)
    changed: list[str] = []
    for name in ANSWER_FIELDS:
        if _is_blank(definition[name]) or name not in payload:
            continue
        try:
            value = _clean_field(name, payload[name])
        except ValueError:
            continue
        if _is_blank(value) or value == definition[name]:
            continue
        if isinstance(value, list) and len(value) > len(definition[name]):
            continue  # refinement must not add items the user did not give
        refined[name] = value
        changed.append(name)
    refined["provenance"] = {
        **definition["provenance"],
        "method": "model_refined",
        "model": model.model,
        "refined_fields": changed,
    }
    return refined


def _next_proposal_id(world_path: Path, definition: dict[str, Any]) -> str:
    canonical = json.dumps({k: definition[k] for k in ANSWER_FIELDS}, sort_keys=True)
    counter = 0
    while True:
        proposal_id = stable_id("proposal", PROPOSAL_TYPE, canonical, str(counter))
        if not (world_path / "proposals" / f"{proposal_id}.json").exists():
            return proposal_id
        counter += 1


def propose_characterization(
    world_path: Path,
    answers: dict[str, Any],
    *,
    model: ModelConfig | None = None,
) -> str:
    """Write a ``world_characterization`` proposal; never accepts it. Returns the proposal id."""
    definition = build_definition_from_answers(answers)
    approach = "guided_questionnaire"
    if model is not None:
        try:
            definition = _refine_with_model(definition, model)
            approach = "guided_questionnaire_model_refined"
        except Exception as exc:  # model is optional; fall back to the deterministic definition
            definition["provenance"]["model_error"] = f"{type(exc).__name__}: {exc}"
    definition = validate_definition(definition)
    proposal_id = _next_proposal_id(world_path, definition)
    definition["provenance"] = {**definition["provenance"], "proposal_id": proposal_id}
    write_json(
        world_path / "proposals" / f"{proposal_id}.json",
        {
            "id": proposal_id,
            "kind": "Proposal",
            "contract_version": CONTRACT_VERSION,
            "created_at": utc_now(),
            "status": "proposed",
            "title": "World characterization",
            "proposal_type": PROPOSAL_TYPE,
            "approach": approach,
            "evidence_ids": [],
            "body": definition,
        },
    )
    return proposal_id


def get_world_definition(world_path: Path) -> dict[str, Any] | None:
    world_file = world_path / "world.json"
    if not world_file.is_file():
        return None
    definition = read_json(world_file).get("definition")
    return definition if isinstance(definition, dict) else None


def _merge_applications(existing: list[Any], incoming: list[Any]) -> list[Any]:
    """Accepted history first, then any incoming entries not already recorded (exact duplicates are dropped)."""
    merged = list(existing)
    for item in incoming:
        if item not in merged:
            merged.append(item)
    return merged


def _on_accept(world_path: Path, proposal: dict[str, Any]) -> None:
    """Merge the proposed definition into the accepted one.

    Blank/omitted answer fields keep their previously accepted values, so a follow-up that only changes some
    fields never wipes the rest. Non-blank fields replace. ``template_applications`` is accepted history owned by
    template proposals and is always preserved.
    """
    definition = validate_definition(proposal.get("body"))
    now = utc_now()
    world_file = world_path / "world.json"
    world = read_json(world_file)
    existing = world.get("definition")
    preserved: list[str] = []
    if isinstance(existing, dict):
        for name in ANSWER_FIELDS:
            if _is_blank(definition[name]) and not _is_blank(existing.get(name)):
                definition[name] = existing[name]
                preserved.append(name)
        prior = existing.get("template_applications")
        if isinstance(prior, list):
            definition["template_applications"] = _merge_applications(prior, definition["template_applications"])
    definition["updated_at"] = now
    definition["provenance"] = {**definition["provenance"], "proposal_id": proposal["id"]}
    if preserved:
        definition["provenance"]["preserved_fields"] = preserved
    else:
        definition["provenance"].pop("preserved_fields", None)
    world["definition"] = validate_definition(definition)
    world["updated_at"] = now
    write_json(world_file, world)


def register_characterization_handler() -> None:
    register_acceptance_handler(PROPOSAL_TYPE, _on_accept)


register_characterization_handler()
