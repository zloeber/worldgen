"""Deterministic navigation operations over a World catalog.

Model assistance is optional and only adds validated suggestions. Every
operation returns a navigation result and leaves canonical records unchanged
unless the caller asks expand, focus, or simulate to use the Context compiler
or Context Registry.
"""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any

from ..context import compile_context
from ..context_registry import (
    branch_context,
    create_context,
    extend_context,
    get_context_record,
    inspect_context,
    prepare_context,
)
from ..graph import FilesystemGraph, GraphBackend, SqliteGraph, open_graph  # noqa: F401
from ..utils import normalize_text, stable_id, utc_now
from .address import RESOLVED, UNRESOLVED, AddressError, format_address, resolve_address
from .catalog import Catalog, load_catalog, load_registry, names_for
from .strategies import Completer, interpret

SCHEMA_VERSION = "1.0.0"
STOPWORDS = frozenset(
    "a an the and or of to for with from on in is are be why how what when where who into over its their this that".split()
)
DEFAULT_STATUSES = frozenset({"candidate", "accepted", "conflicting"})
DEFAULT_BASES = frozenset({"explicit", "inferred"})


def locate(
    world_path: Path,
    query: str,
    *,
    limit: int = 5,
    current: str | None = None,
    catalog: Catalog | None = None,
    completer: Completer | None = None,
) -> dict[str, Any]:
    catalog = catalog or load_catalog(world_path)
    text = " ".join(str(query).split())
    if not text:
        raise ValueError("query must be a non-empty string")
    if limit < 1:
        raise ValueError("limit must be a positive integer")
    try:
        if text.startswith("world://") or "/" in text:
            resolved = resolve_address(world_path, text, current=current, catalog=catalog)
            if resolved["resolution_method"] in RESOLVED | UNRESOLVED:
                return _result(
                    "locate",
                    catalog,
                    starting_address=current,
                    destination=resolved,
                    discovered=resolved.get("alternatives") or [],
                    uncertainty=list(resolved.get("uncertainty") or []),
                    suggestions=_next_steps(catalog, resolved),
                )
    except AddressError:
        pass

    ranked = _rank_query(catalog, text)
    notes: list[str] = []
    excluded: list[dict[str, Any]] = []
    strategy = "deterministic"
    deterministic = True
    if completer is not None:
        advice = interpret(text, catalog, completer)
        deterministic = False
        strategy = "model-assisted" if advice["available"] else "deterministic_fallback"
        notes.extend(advice["notes"])
        excluded.extend({"ref": item.get("id"), "reason": item["reason"]} for item in advice["excluded"])
        for candidate in advice["candidates"]:
            if any(item["id"] == candidate["id"] for item in ranked):
                continue
            ranked.append(
                {
                    "type": candidate["type"],
                    "id": candidate["id"],
                    "score": 20,
                    "reasons": [f"semantic:{candidate['reason']}"],
                    "resolution_method": "semantic",
                }
            )
    ranked.sort(key=lambda item: (-item["score"], item["type"], item["id"]))
    if not ranked:
        destination = _unresolved_destination(f"nothing in the World matches {text!r}")
        return _result(
            "locate",
            catalog,
            starting_address=current,
            destination=destination,
            excluded=excluded,
            uncertainty=[destination["uncertainty"][0], *notes],
            execution=_execution(strategy, deterministic, limit=limit),
        )
    best = ranked[0]["score"]
    leaders = [item for item in ranked if item["score"] == best]
    alternatives = [_candidate_ref(catalog, item) for item in ranked[1:limit]]
    evidence = _supporting_evidence(catalog, _tokens(text))
    if len(leaders) > 1:
        destination = {
            "grammar": "was/1",
            "resolution_method": "ambiguous",
            "address": None,
            "canonical": None,
            "alternatives": [_candidate_ref(catalog, item) for item in leaders],
            "uncertainty": ["several destinations scored equally; none was selected"],
        }
        return _result(
            "locate",
            catalog,
            starting_address=current,
            destination=destination,
            discovered=alternatives,
            evidence=evidence,
            excluded=excluded,
            uncertainty=destination["uncertainty"] + notes,
            suggestions=[
                _suggestion("resolve", item["address"], "Review this tied candidate before traversing.", refs=[item])
                for item in destination["alternatives"]
            ],
            execution=_execution(strategy, deterministic, limit=limit),
        )
    winner = leaders[0]
    resolved = resolve_address(
        world_path, format_address(catalog.world_id, winner["type"], winner["id"]), catalog=catalog
    )
    if winner["resolution_method"] == "semantic":
        resolved = {**resolved, "resolution_method": "semantic"}
    return _result(
        "locate",
        catalog,
        starting_address=current,
        destination=resolved,
        discovered=alternatives,
        evidence=evidence,
        excluded=excluded,
        uncertainty=notes,
        suggestions=_next_steps(catalog, resolved),
        execution=_execution(strategy, deterministic, limit=limit),
        scope={"score": winner["score"], "reasons": winner["reasons"]},
    )


def traverse(
    world_path: Path,
    start: str,
    *,
    depth: int = 1,
    relationship_types: list[str] | None = None,
    entity_classes: list[str] | None = None,
    bases: list[str] | None = None,
    statuses: list[str] | None = None,
    direction: str = "undirected",
    require_evidence: bool = False,
    within: str | None = None,
    exclude: list[str] | None = None,
    limit: int = 30,
    include_co_occurrence: bool = False,
    catalog: Catalog | None = None,
    graph: Any | None = None,
    participant: str | None = None,
    max_entities: int | None = None,
    max_assertions: int | None = None,
    format: str = "result",
) -> dict[str, Any]:
    catalog = catalog or load_catalog(world_path)
    if direction not in {"undirected", "outgoing", "incoming"}:
        raise ValueError("direction must be undirected, outgoing, or incoming")
    if format not in {"result", "package"}:
        raise ValueError("format must be result or package")
    if depth < 0:
        raise ValueError("depth must be zero or greater")
    if limit < 1:
        raise ValueError("limit must be a positive integer")
    resolved = resolve_address(world_path, start, catalog=catalog)
    if resolved["resolution_method"] in UNRESOLVED:
        return _result(
            "traverse",
            catalog,
            starting_address=start,
            destination=resolved,
            uncertainty=list(resolved.get("uncertainty") or []),
        )
    seeds = _seeds(catalog, resolved)
    if not seeds:
        raise ValueError(f"cannot traverse from {resolved.get('type')}")
    participant_view = None
    if participant:
        from ..epistemics import known_subgraph

        participant_view = known_subgraph(catalog, participant)
        if participant_view["participant"] is None:
            raise ValueError(f"unknown participant: {participant}")
        known = set(participant_view["reachable"])
        unknown_seeds = sorted(seed for seed in seeds if seed not in known)
        seeds = [seed for seed in seeds if seed in known]
        if not seeds:
            result = _result(
                "traverse",
                catalog,
                starting_address=resolved.get("address") or start,
                destination=resolved,
                excluded=[{"ref": seed, "reason": f"not known to participant {participant}"} for seed in unknown_seeds],
                participant=participant,
            )
            if format == "package":
                result["context_package"] = _context_package(
                    catalog, resolved, [], [], max_assertions, anchor_ids=known
                )
            return result
    allowed_bases = set(bases) if bases is not None else set(DEFAULT_BASES)
    if include_co_occurrence:
        allowed_bases.add("co_occurrence")
    allowed_status = set(statuses) if statuses is not None else set(DEFAULT_STATUSES)
    allowed_types = set(relationship_types) if relationship_types else None
    boundary = _boundary(catalog, world_path, within)
    blocked = set(exclude or [])
    classes = {normalize_text(item) for item in entity_classes} if entity_classes else None
    class_index = _entity_classes(catalog) if classes else {}
    adjacency = _adjacency(catalog, graph)
    known_entities = set(participant_view["reachable"]) if participant_view else None
    paths: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    discovered: set[str] = set(seeds)
    queue: deque[tuple[str, list[dict[str, Any]], set[str]]] = deque((seed, [], {seed}) for seed in seeds)
    while queue:
        node, steps, seen = queue.popleft()
        if len(steps) >= depth:
            if steps:
                paths.append(_path(catalog, resolved, steps))
            continue
        expanded = False
        for edge in adjacency.get(node, []):
            if known_entities is not None and edge["other"] not in known_entities:
                excluded.append(
                    {
                        "ref": edge["relationship_id"],
                        "reason": f"not known to participant {participant}",
                        "to": edge["other"],
                    }
                )
                continue
            reason = _edge_reason(
                edge,
                direction=direction,
                allowed_bases=allowed_bases,
                allowed_status=allowed_status,
                allowed_types=allowed_types,
                require_evidence=require_evidence,
                boundary=boundary,
                blocked=blocked,
                classes=classes,
                class_index=class_index,
                seen=seen,
            )
            if reason is not None:
                excluded.append({"ref": edge["relationship_id"], "reason": reason, "to": edge["other"]})
                continue
            step = _step(catalog, edge)
            step["from_id"] = node
            expanded = True
            discovered.add(edge["other"])
            queue.append((edge["other"], [*steps, step], seen | {edge["other"]}))
        if not expanded and steps:
            paths.append(_path(catalog, resolved, steps))
    unique = _dedupe_paths(paths)
    unique.sort(key=lambda item: (-item["score"], item["id"]))
    dropped = unique[limit:]
    kept = unique[:limit]
    if dropped:
        excluded.append({"ref": None, "reason": f"result limit kept {limit} of {len(unique)} paths"})
    visited = [_ref(catalog, "entity", entity_id) for entity_id in sorted(set(seeds) | discovered)]
    budget: dict[str, Any] | None = None
    dropped_entities: list[str] = []
    dropped_assertions: list[str] = []
    if max_entities is not None or max_assertions is not None:
        kept, visited, budget_excluded, dropped_entities, dropped_assertions = _fit_traverse_budget(
            catalog,
            kept,
            max_entities=max_entities,
            max_assertions=max_assertions,
        )
        excluded.extend(budget_excluded)
        budget = _budget_used(kept, max_entities, max_assertions)
        if max_assertions is not None:
            budget["assertions"] = len(
                {
                    record["id"]
                    for record in _traverse_assertions(
                        catalog,
                        {step["to_id"] for item in kept for step in item["steps"] if step.get("to_id")}
                        | {
                            item["steps"][0]["from_id"]
                            for item in kept
                            if item["steps"] and item["steps"][0].get("from_id")
                        },
                    )
                    if record["id"] not in set(dropped_assertions)
                }
            )
    evidence = sorted({eid for item in kept for step in item["steps"] for eid in step["evidence_ids"]})
    return _result(
        "traverse",
        catalog,
        starting_address=resolved.get("address") or start,
        destination=resolved,
        path=kept,
        visited=visited,
        discovered=[_ref(catalog, "entity", entity_id) for entity_id in sorted(discovered - set(seeds))],
        evidence=evidence,
        excluded=_dedupe_excluded(excluded),
        uncertainty=_cycle_notes(excluded),
        suggestions=[
            _suggestion(
                "reflect",
                resolved.get("address"),
                "Review support and conflicts in this neighborhood.",
                priority="medium",
            )
        ]
        if kept
        else [],
        execution=_execution(
            "deterministic",
            True,
            depth=depth,
            limit=limit,
            direction=direction,
            **({"budget": budget} if budget is not None else {}),
        ),
        **({"state_fingerprint": catalog.fingerprint()[:16]}),
        **(
            {"context_package": _context_package(catalog, resolved, kept, dropped_assertions, max_assertions)}
            if format == "package"
            else {}
        ),
        **(
            {
                "budget": budget,
                "dropped": {
                    "entity_ids": dropped_entities,
                    "assertion_ids": dropped_assertions,
                },
            }
            if budget is not None
            else {}
        ),
        **({"participant": participant} if participant else {}),
        **(
            {
                "participant_view": {
                    "seeds": participant_view["seeds"],
                    "reachable": participant_view["reachable"],
                    "unknown_entities": participant_view["unknown_entities"],
                }
            }
            if participant_view
            else {}
        ),
    )


def expand(
    world_path: Path,
    context: str,
    *,
    direction: str = "related",
    depth: int = 1,
    relationship_types: list[str] | None = None,
    token_budget: int | None = None,
    apply: bool = False,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    catalog = catalog or load_catalog(world_path)
    if depth < 1:
        raise ValueError("depth must be a positive integer")
    if direction not in {"related", "dependencies", "evidence", "constructs", "proposals", "history"}:
        raise ValueError(f"unknown expansion direction: {direction}")
    bundle = _bundle(world_path, catalog, context)
    added_entities: list[str] = []
    added_constructs: list[str] = []
    discovered: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    uncertainty: list[str] = []
    seeds = list(bundle["entity_ids"])
    if direction in {"related", "dependencies"}:
        starts = [format_address(catalog.world_id, "entity", entity_id) for entity_id in seeds]
        if not starts and bundle.get("address"):
            starts = [str(bundle["address"])]
        for start in starts:
            traversed = traverse(
                world_path,
                start,
                depth=depth,
                direction="outgoing" if direction == "dependencies" else "undirected",
                relationship_types=relationship_types,
                catalog=catalog,
            )
            for ref in traversed["discovered"]:
                if ref["id"] not in bundle["entity_ids"] and ref["id"] not in added_entities:
                    added_entities.append(ref["id"])
            uncertainty.extend(traversed["uncertainty"])
    elif direction == "constructs":
        for construct in catalog.constructs(accepted_only=True):
            members = catalog.construct_members(construct)
            if not set(members) & set(seeds):
                continue
            if construct["id"] not in bundle["construct_ids"]:
                added_constructs.append(construct["id"])
            for member in members:
                if member not in seeds and member not in added_entities:
                    added_entities.append(member)
                    discovered.append(_ref(catalog, "entity", member, reason=f"member of {construct['id']}"))
    elif direction == "proposals":
        for proposal in catalog.of_kind("Proposal").values():
            if proposal.get("status") != "proposed":
                continue
            members = set(catalog.construct_members(proposal))
            if members & set(seeds):
                discovered.append(_ref(catalog, "proposal", proposal["id"], reason="unresolved proposal"))
                uncertainty.append(f"proposal {proposal['id']} is unresolved and was not accepted into scope")
    elif direction == "evidence":
        for evidence in _evidence_for_entities(catalog, seeds):
            discovered.append(_ref(catalog, "evidence", evidence["id"]))
    elif direction == "history":
        for assertion in catalog.of_kind("Assertion").values():
            if assertion.get("subject_entity_id") not in seeds:
                continue
            if assertion.get("valid_from") or assertion.get("valid_until"):
                discovered.append(
                    _ref(
                        catalog,
                        "assertion",
                        assertion["id"],
                        reason="temporal assertion kept as history, not as a new fact",
                    )
                )
    if token_budget is not None:
        added_entities, budget_excluded = _fit_budget(catalog, added_entities, token_budget)
        excluded.extend(budget_excluded)
        if budget_excluded:
            uncertainty.append("token budget excluded lower-ranked records; uncertainty notes were kept")
    proposed_entities = sorted(set(bundle["entity_ids"]) | set(added_entities))
    proposed_constructs = sorted(set(bundle["construct_ids"]) | set(added_constructs))
    applied = False
    registry_id = bundle["registry_id"]
    compiled_id = bundle["compiled_id"]
    if apply:
        compiled_id, registry_id, applied, apply_notes = _apply_composition(
            world_path,
            bundle,
            entity_ids=proposed_entities,
            construct_ids=proposed_constructs,
            purpose=f"Expanded {direction} from {context}",
        )
        uncertainty.extend(apply_notes)
    return _result(
        "expand",
        catalog,
        starting_address=bundle["address"],
        destination=bundle["destination"],
        discovered=discovered or [_ref(catalog, "entity", entity_id) for entity_id in added_entities],
        excluded=excluded,
        uncertainty=uncertainty,
        scope={
            "before": {"entity_ids": bundle["entity_ids"], "construct_ids": bundle["construct_ids"]},
            "added": {"entity_ids": added_entities, "construct_ids": added_constructs},
            "proposed": {"entity_ids": proposed_entities, "construct_ids": proposed_constructs},
            "applied": applied,
            "compiled_context_id": compiled_id,
            "registry_context_id": registry_id,
            "direction": direction,
        },
        suggestions=[
            _suggestion(
                "focus",
                bundle["address"],
                "Narrow this expansion before compiling a Context.",
                priority="low",
            )
        ],
    )


def focus(
    world_path: Path,
    context: str,
    target: str,
    *,
    apply: bool = False,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    catalog = catalog or load_catalog(world_path)
    bundle = _bundle(world_path, catalog, context)
    resolved = resolve_address(world_path, target, catalog=catalog)
    if resolved["resolution_method"] in UNRESOLVED:
        return _result(
            "focus",
            catalog,
            starting_address=bundle["address"],
            destination=resolved,
            uncertainty=list(resolved.get("uncertainty") or []),
        )
    kept = _focus_entities(catalog, resolved)
    if not kept:
        raise ValueError(f"cannot focus on {resolved.get('type')}")
    kept_set = set(kept)
    excluded = [
        {"ref": entity_id, "reason": "outside focus"} for entity_id in bundle["entity_ids"] if entity_id not in kept_set
    ]
    assertions = [
        record["id"]
        for record in catalog.of_kind("Assertion").values()
        if record.get("subject_entity_id") in kept_set and catalog.active(record)
    ]
    relationships = [
        record["id"]
        for record in catalog.of_kind("Relationship").values()
        if record.get("from_entity_id") in kept_set
        and record.get("to_entity_id") in kept_set
        and catalog.active(record)
    ]
    for record in catalog.of_kind("Relationship").values():
        ends = {record.get("from_entity_id"), record.get("to_entity_id")}
        if ends & kept_set and not ends <= kept_set:
            excluded.append({"ref": record["id"], "reason": "relationship leaves the focus"})
    evidence = _evidence_ids(catalog, assertions, relationships)
    applied = False
    compiled_id = bundle["compiled_id"]
    registry_id = bundle["registry_id"]
    uncertainty: list[str] = []
    if apply:
        compiled_id, registry_id, applied, uncertainty = _apply_composition(
            world_path,
            bundle,
            entity_ids=kept,
            construct_ids=_focus_constructs(catalog, resolved, kept_set),
            purpose=f"Focused on {target}",
        )
    return _result(
        "focus",
        catalog,
        starting_address=bundle["address"],
        destination=resolved,
        discovered=[_ref(catalog, "entity", entity_id) for entity_id in kept],
        evidence=evidence,
        excluded=excluded,
        uncertainty=uncertainty,
        scope={
            "before": {"entity_ids": bundle["entity_ids"]},
            "proposed": {
                "entity_ids": kept,
                "assertion_ids": sorted(assertions),
                "relationship_ids": sorted(relationships),
                "evidence_ids": evidence,
            },
            "applied": applied,
            "compiled_context_id": compiled_id,
            "registry_context_id": registry_id,
        },
    )


def compare(
    world_path: Path,
    left: str,
    right: str,
    *,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    catalog = catalog or load_catalog(world_path)
    left_bundle = _bundle(world_path, catalog, left)
    right_bundle = _bundle(world_path, catalog, right)
    shared_entities = sorted(set(left_bundle["entity_ids"]) & set(right_bundle["entity_ids"]))
    left_entities = sorted(set(left_bundle["entity_ids"]) - set(right_bundle["entity_ids"]))
    right_entities = sorted(set(right_bundle["entity_ids"]) - set(left_bundle["entity_ids"]))
    shared_evidence = sorted(set(left_bundle["evidence_ids"]) & set(right_bundle["evidence_ids"]))
    omissions = [
        {"id": entity_id, "side": "left", "kind": "entity", "reason": "present on one side only"}
        for entity_id in left_entities
    ] + [
        {"id": entity_id, "side": "right", "kind": "entity", "reason": "present on one side only"}
        for entity_id in right_entities
    ]
    for kind, key in (
        ("evidence", "evidence_ids"),
        ("assertion", "assertion_ids"),
        ("relationship", "relationship_ids"),
    ):
        left_ids = set(left_bundle[key])
        right_ids = set(right_bundle[key])
        for record_id in sorted(left_ids - right_ids):
            omissions.append({"id": record_id, "side": "left", "kind": kind, "reason": "present on one side only"})
        for record_id in sorted(right_ids - left_ids):
            omissions.append({"id": record_id, "side": "right", "kind": kind, "reason": "present on one side only"})
    conflicts = _conflicts(catalog, left_bundle["assertion_ids"], right_bundle["assertion_ids"])
    differences = _assertion_differences(
        catalog, left_bundle["assertion_ids"], right_bundle["assertion_ids"], conflicts
    )
    return _result(
        "compare",
        catalog,
        starting_address=left_bundle["address"],
        destination=right_bundle["destination"],
        scope={
            "shared_entities": shared_entities,
            "left_only_entities": left_entities,
            "right_only_entities": right_entities,
            "shared_evidence": shared_evidence,
            "conflicting_assertions": conflicts,
            "different_assertions": differences,
            "omissions": omissions,
            "constructs": {
                "shared": sorted(set(left_bundle["construct_ids"]) & set(right_bundle["construct_ids"])),
                "left_only": sorted(set(left_bundle["construct_ids"]) - set(right_bundle["construct_ids"])),
                "right_only": sorted(set(right_bundle["construct_ids"]) - set(left_bundle["construct_ids"])),
            },
            "realities": {"left": left_bundle["reality"], "right": right_bundle["reality"]},
            "assumptions": {"left": left_bundle["assumptions"], "right": right_bundle["assumptions"]},
        },
        uncertainty=[
            "A record present on only one side is an omission, not a contradiction.",
            *([] if left_bundle["reality"] == right_bundle["reality"] else ["These positions do not share a reality."]),
        ],
    )


def simulate(
    world_path: Path,
    context: str,
    scenario: str,
    *,
    name: str | None = None,
    expires_at: str | None = None,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    catalog = catalog or load_catalog(world_path)
    prose = " ".join(str(scenario).split())
    if not prose:
        raise ValueError("scenario is required")
    bundle = _bundle(world_path, catalog, context)
    parent_id = bundle["registry_id"]
    if parent_id is None:
        created = create_context(
            world_path,
            name=name or "Navigation context",
            task="navigation",
            compiled_context_id=bundle["compiled_id"],
            entity_ids=bundle["entity_ids"] or None,
            construct_ids=bundle["construct_ids"] or None,
            note="Created so a simulation can branch without copying World records.",
        )
        parent_id = created["id"]
    branch_name = name or "Hypothetical branch"
    if bundle["registry_id"] is not None and name is None:
        branch_name = "Hypothetical branch"
    branch = branch_context(world_path, parent_id, name=branch_name, scenario=prose, expires_at=expires_at)
    destination = resolve_address(world_path, f"scenario/{branch['id']}", catalog=catalog)
    return _result(
        "simulate",
        catalog,
        starting_address=bundle["address"],
        destination=destination,
        uncertainty=[
            "Hypothetical branch. It does not change canonical World records or the parent context.",
            prose,
        ],
        scope={
            "parent_id": parent_id,
            "branch_id": branch["id"],
            "reality": branch["reality"],
            "scenario": prose,
            "expires_at": (branch.get("lifecycle") or {}).get("expires_at"),
            "compiled_context_id": bundle["compiled_id"],
        },
        suggestions=[
            _suggestion(
                "compare",
                destination.get("address"),
                "Compare this hypothetical branch with the observed context before treating it as current.",
                priority="high",
            )
        ],
    )


def reflect(
    world_path: Path,
    location: str,
    *,
    depth: int = 2,
    catalog: Catalog | None = None,
) -> dict[str, Any]:
    catalog = catalog or load_catalog(world_path)
    resolved = resolve_address(world_path, location, catalog=catalog)
    if resolved["resolution_method"] in UNRESOLVED:
        return _result(
            "reflect",
            catalog,
            starting_address=location,
            destination=resolved,
            uncertainty=list(resolved.get("uncertainty") or []),
        )
    traversed = traverse(world_path, location, depth=depth, catalog=catalog)
    entity_ids = sorted(
        {item["id"] for item in traversed["visited"] if item["type"] == "entity"}
        or set(_focus_entities(catalog, resolved))
    )
    entity_set = set(entity_ids)
    suggestions: list[dict[str, Any]] = []
    related = [
        record
        for record in catalog.of_kind("Relationship").values()
        if catalog.active(record)
        and (record.get("from_entity_id") in entity_set or record.get("to_entity_id") in entity_set)
    ]
    linked = {record.get("from_entity_id") for record in related} | {record.get("to_entity_id") for record in related}
    for entity_id in entity_ids:
        if entity_id not in linked:
            suggestions.append(
                _suggestion(
                    "review",
                    format_address(catalog.world_id, "entity", entity_id),
                    "Entity has no active relationship in this region.",
                    priority="medium",
                    refs=[entity_id],
                )
            )
    for record in related:
        if record.get("from_entity_id") in entity_set and record.get("to_entity_id") in entity_set:
            if not record.get("evidence_ids") or record.get("relationship_basis") != "explicit":
                suggestions.append(
                    _suggestion(
                        "review",
                        format_address(catalog.world_id, "relationship", record["id"]),
                        "Relationship is missing evidence or is not an explicit claim.",
                        priority="high" if not record.get("evidence_ids") else "medium",
                        refs=[record["id"]],
                    )
                )
    assertions = [
        record
        for record in catalog.of_kind("Assertion").values()
        if record.get("subject_entity_id") in entity_set and catalog.active(record)
    ]
    for record in assertions:
        if record.get("status") == "conflicting" or record.get("conflicts_with"):
            suggestions.append(
                _suggestion(
                    "compare",
                    format_address(catalog.world_id, "assertion", record["id"]),
                    "Conflicting assertion. Navigation does not decide which claim is true.",
                    priority="high",
                    refs=list(record.get("conflicts_with") or []),
                )
            )
        if not record.get("evidence_ids"):
            suggestions.append(
                _suggestion(
                    "review",
                    format_address(catalog.world_id, "assertion", record["id"]),
                    "Assertion cites no evidence.",
                    priority="high",
                    refs=[record["id"]],
                )
            )
        valid_until = record.get("valid_until")
        if isinstance(valid_until, str) and valid_until < utc_now():
            suggestions.append(
                _suggestion(
                    "review",
                    format_address(catalog.world_id, "assertion", record["id"]),
                    f"Assertion validity ended at {valid_until}.",
                    priority="medium",
                    refs=[record["id"]],
                )
            )
    for proposal in catalog.of_kind("Proposal").values():
        if proposal.get("status") != "proposed":
            continue
        if set(catalog.construct_members(proposal)) & entity_set:
            suggestions.append(
                _suggestion(
                    "review",
                    format_address(catalog.world_id, "proposal", proposal["id"]),
                    "Unresolved proposal overlaps this region and has not been accepted.",
                    priority="medium",
                    refs=[proposal["id"]],
                )
            )
    labels: dict[str, list[str]] = {}
    for entity_id in entity_ids:
        label = normalize_text(str(catalog.records[entity_id].get("label") or ""))
        if label:
            labels.setdefault(label, []).append(entity_id)
    for label, ids in sorted(labels.items()):
        if len(ids) > 1:
            suggestions.append(
                _suggestion(
                    "review",
                    None,
                    f"Entities share the label {label!r} but keep separate identities.",
                    priority="medium",
                    refs=ids,
                )
            )
    evidence_ids = _evidence_ids(
        catalog,
        [record["id"] for record in assertions],
        [
            record["id"]
            for record in related
            if record.get("from_entity_id") in entity_set and record.get("to_entity_id") in entity_set
        ],
    )
    sources: dict[str, int] = {}
    for evidence_id in evidence_ids:
        source_id = str(catalog.records[evidence_id].get("source_id") or "")
        if source_id:
            sources[source_id] = sources.get(source_id, 0) + 1
    if sources:
        top_source, top_count = max(sources.items(), key=lambda item: (item[1], item[0]))
        if len(evidence_ids) >= 2 and top_count / len(evidence_ids) >= 0.7:
            suggestions.append(
                _suggestion(
                    "review",
                    format_address(catalog.world_id, "source", top_source),
                    "Most evidence in this region comes from one source.",
                    priority="low",
                    refs=[top_source],
                )
            )
    for context in catalog.of_kind("Context").values():
        overlap = sorted(set(context.get("entity_ids") or []) & entity_set)
        if overlap:
            suggestions.append(
                _suggestion(
                    "review",
                    format_address(catalog.world_id, "context", context["id"]),
                    "Compiled Context overlaps this region and may need a fresh compilation.",
                    priority="low",
                    refs=overlap,
                )
            )
    outside = sorted(
        {
            edge["other"]
            for entity_id in entity_ids
            for edge in _adjacency(catalog).get(entity_id, [])
            if edge["other"] not in entity_set and edge["basis"] == "explicit"
        }
    )
    for entity_id in outside[:8]:
        suggestions.append(
            _suggestion(
                "traverse",
                format_address(catalog.world_id, "entity", entity_id),
                "Explicit relationship leaves the current region.",
                priority="low",
                refs=[entity_id],
            )
        )
    order = {"high": 0, "medium": 1, "low": 2}
    suggestions.sort(key=lambda item: (order.get(item["priority"], 9), item["reason"], item.get("address") or ""))
    return _result(
        "reflect",
        catalog,
        starting_address=resolved.get("address") or location,
        destination=resolved,
        visited=[_ref(catalog, "entity", entity_id) for entity_id in entity_ids],
        discovered=[_ref(catalog, "assertion", record["id"]) for record in assertions],
        evidence=evidence_ids,
        uncertainty=["Recommendations are not canonical changes."] + list(traversed.get("uncertainty") or []),
        suggestions=suggestions,
        execution=_execution("deterministic", True, depth=depth),
    )


def materialize_context(
    world_path: Path,
    *,
    purpose: str,
    entity_ids: list[str],
    construct_ids: list[str] | None = None,
    register_name: str | None = None,
    task: str | None = None,
    agent: str | None = None,
    prepare: bool = False,
) -> dict[str, Any]:
    compiled = compile_context(world_path, purpose, entity_ids=sorted(set(entity_ids)))
    registry = None
    if register_name:
        registry = create_context(
            world_path,
            name=register_name,
            task=task,
            agent=agent,
            compiled_context_id=compiled["id"],
            entity_ids=sorted(set(entity_ids)),
            construct_ids=construct_ids,
        )
        if prepare:
            registry = prepare_context(world_path, registry["id"])
    return {
        "compiled_context_id": compiled["id"],
        "registry_context_id": None if registry is None else registry["id"],
        "preparation_status": None if registry is None else registry.get("preparation_status"),
        "cache_status": None if registry is None else registry["inference"]["cache_status"],
        "registry_status": None if registry is None else registry.get("registry_status"),
    }


def assess_registered_context(world_path: Path, registry_id: str, relevant_ids: list[str]) -> dict[str, Any]:
    """Decide whether a registered context is stale, incomplete, or still current.

    Registry staleness follows the registry's own semantic fingerprint. A new
    World record that the composition never included is an omission
    (``needs_refresh``), not a contradiction and not a fingerprint drift.
    """
    record = get_context_record(world_path, registry_id)
    inspected = inspect_context(world_path, registry_id)
    compiled_ids: set[str] = set(record["composition"].get("entity_ids") or [])
    compiled_ids.update(record["composition"].get("construct_ids") or [])
    compiled_id = record["composition"].get("compiled_context_id")
    if compiled_id:
        catalog = load_catalog(world_path)
        compiled = catalog.records.get(compiled_id)
        if isinstance(compiled, dict):
            for key in ("entity_ids", "assertion_ids", "relationship_ids", "evidence_ids", "construct_ids"):
                compiled_ids.update(compiled.get(key) or [])
    missing = [record_id for record_id in relevant_ids if record_id not in compiled_ids]
    return {
        "registry_context_id": registry_id,
        "preparation_status": inspected.get("preparation_status"),
        "registry_stale": inspected.get("preparation_status") == "stale",
        "needs_refresh": bool(missing),
        "missing_ids": missing,
        "cache_status": inspected.get("cache_status"),
    }


def _rank_query(catalog: Catalog, query: str) -> list[dict[str, Any]]:
    tokens = _tokens(query)
    folded = normalize_text(query)
    ranked = []
    pools: list[tuple[str, list[dict[str, Any]]]] = [
        ("entity", list(catalog.of_kind("Entity").values())),
        ("construct", catalog.constructs()),
        ("context", list(catalog.of_kind("Context").values())),
        ("assertion", list(catalog.of_kind("Assertion").values())),
        ("source", list(catalog.of_kind("Source").values())),
        ("story", list(catalog.of_kind("Story").values())),
        ("passage", list(catalog.of_kind("Passage").values())),
    ]
    for address_type, records in pools:
        for record in records:
            if not catalog.active(record) and record.get("kind") != "Context":
                continue
            score, reasons, method = _score(record, tokens, folded, query)
            if score <= 0:
                continue
            ranked.append(
                {
                    "type": address_type,
                    "id": record["id"],
                    "score": score,
                    "reasons": reasons,
                    "resolution_method": method,
                }
            )
    by_id = {item["id"]: item for item in ranked}
    for record in catalog.of_kind("Relationship").values():
        if record.get("relationship_basis") != "explicit" or not catalog.active(record):
            continue
        ends = [record.get("from_entity_id"), record.get("to_entity_id")]
        for source_id, target_id in (ends, list(reversed(ends))):
            source = by_id.get(source_id)
            target = by_id.get(target_id)
            if source is None or target is None:
                continue
            bonus = min(12, source["score"])
            if bonus and "explicit_neighbor" not in " ".join(target["reasons"]):
                target["score"] += bonus
                target["reasons"].append(f"explicit_neighbor:{record['id']}")
    return [item for item in by_id.values() if item["score"] > 0]


def _score(record: dict[str, Any], tokens: set[str], folded: str, query: str) -> tuple[float, list[str], str]:
    reasons: list[str] = []
    score = 0.0
    method = "alias"
    if folded and (record.get("id") == folded or folded.replace(" ", "-") == record.get("id")):
        score += 100
        reasons.append("exact_id")
        method = "exact"
    names = names_for(record)
    name_tokens: set[str] = set()
    for name in names:
        name_tokens.update(_tokens(name))
        if _phrase(query, name):
            score += 80
            reasons.append(f"exact_label:{name}")
            method = "exact"
    overlap = tokens & name_tokens
    if overlap and not any(item.startswith("exact_label:") for item in reasons) and "exact_id" not in reasons:
        score += 8 * len(overlap)
        reasons.append("term_match:" + ",".join(sorted(overlap)))
    if record.get("kind") == "Assertion":
        overlap = tokens & _tokens(f"{record.get('predicate', '')} {record.get('object_text', '')}")
        if overlap:
            score += 4 * len(overlap)
            reasons.append("assertion_terms:" + ",".join(sorted(overlap)))
    if record.get("status") == "accepted" and score:
        score += 5
        reasons.append("accepted")
    return score, reasons, method


def _phrase(query: str, name: str) -> bool:
    query_tokens = _content_tokens(query)
    name_tokens = _content_tokens(name)
    if not name_tokens or len(name_tokens) > len(query_tokens):
        return False
    width = len(name_tokens)
    return any(query_tokens[index : index + width] == name_tokens for index in range(len(query_tokens) - width + 1))


def _content_tokens(text: str) -> list[str]:
    found = []
    for token in normalize_text(text).split():
        if len(token) < 2 or token in STOPWORDS:
            continue
        if len(token) > 3 and token.endswith("s"):
            token = token[:-1]
        found.append(token)
    return found


def _supporting_evidence(catalog: Catalog, tokens: set[str]) -> list[str]:
    found = []
    for record in catalog.of_kind("Evidence").values():
        if tokens & _tokens(str(record.get("excerpt") or "")):
            found.append(record["id"])
    return sorted(found)


def _tokens(text: str) -> set[str]:
    found = set()
    for token in normalize_text(text).split():
        if len(token) < 2 or token in STOPWORDS:
            continue
        found.add(token)
        if len(token) > 3 and token.endswith("s"):
            found.add(token[:-1])
    return found


def _adjacency(catalog: Catalog, graph: Any | None = None) -> dict[str, list[dict[str, Any]]]:
    """Traversal adjacency for a catalog, via the graph abstraction.

    ``graph`` defaults to a ``FilesystemGraph`` built from the catalog; pass a
    ``SqliteGraph`` (or any ``GraphBackend``) to source adjacency from the
    rebuilt index instead. Both produce identical edge dicts.
    """
    if graph is None:
        graph = FilesystemGraph(catalog)
    return graph.adjacency()


def _edge_reason(
    edge: dict[str, Any],
    *,
    direction: str,
    allowed_bases: set[str],
    allowed_status: set[str],
    allowed_types: set[str] | None,
    require_evidence: bool,
    boundary: set[str] | None,
    blocked: set[str],
    classes: set[str] | None,
    class_index: dict[str, set[str]],
    seen: set[str],
) -> str | None:
    if direction == "outgoing" and edge["followed"] != "forward":
        return "direction excluded incoming edge"
    if direction == "incoming" and edge["followed"] != "reverse":
        return "direction excluded outgoing edge"
    if edge["other"] in seen:
        return f"cycle at {edge['other']} via {edge['relationship_id']}"
    if edge["other"] in blocked:
        return "excluded node"
    if edge["basis"] not in allowed_bases:
        return f"basis {edge['basis']} excluded"
    if edge["status"] not in allowed_status:
        return f"status {edge['status']} excluded"
    if allowed_types is not None and edge["relationship_type"] not in allowed_types:
        return f"relationship type {edge['relationship_type']} excluded"
    if require_evidence and not edge["evidence_ids"]:
        return "relationship has no evidence"
    if boundary is not None and edge["other"] not in boundary:
        return "outside construct boundary"
    if classes is not None and not (class_index.get(edge["other"], set()) & classes):
        return "entity class excluded"
    return None


def _step(catalog: Catalog, edge: dict[str, Any]) -> dict[str, Any]:
    return {
        "from_id": "",
        "to_id": edge["other"],
        "relationship_id": edge["relationship_id"],
        "relationship_type": edge["relationship_type"],
        "basis": edge["basis"],
        "status": edge["status"],
        "followed": edge["followed"],
        "evidence_ids": list(edge["evidence_ids"]),
        "reason": (f"{edge['basis']} {edge['relationship_type']} ({edge['followed']}) via {edge['relationship_id']}"),
        "address": format_address(catalog.world_id, "relationship", edge["relationship_id"]),
    }


def _path(catalog: Catalog, resolved: dict[str, Any], steps: list[dict[str, Any]]) -> dict[str, Any]:
    del resolved
    score = 0
    reasons = []
    for step in steps:
        if step["basis"] == "explicit":
            score += 10
            reasons.append(f"explicit:{step['relationship_id']}")
        elif step["basis"] == "inferred":
            score += 4
            reasons.append(f"inferred:{step['relationship_id']}")
        else:
            score += 1
            reasons.append(f"co_occurrence:{step['relationship_id']}")
    score -= max(0, len(steps) - 1)
    origin = steps[0].get("from_id") or ""
    ident = stable_id("path", catalog.world_id, origin, ",".join(step["relationship_id"] for step in steps))
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "navigation_path",
        "id": ident,
        "address": format_address(catalog.world_id, "path", ident),
        "steps": steps,
        "score": score,
        "score_reasons": reasons,
    }


def _seeds(catalog: Catalog, resolved: dict[str, Any]) -> list[str]:
    canonical = resolved.get("canonical") or {}
    record = catalog.records.get(canonical.get("id")) if canonical else None
    if record is None:
        return []
    if record.get("kind") == "Entity":
        return [record["id"]]
    if record.get("kind") == "Proposal" and record.get("proposal_type") == "semantic_construct":
        return catalog.construct_members(record)
    if record.get("kind") == "Relationship":
        return [record["from_entity_id"]]
    if record.get("kind") == "Assertion":
        subject = record.get("subject_entity_id")
        return [subject] if subject in catalog.of_kind("Entity") else []
    if record.get("kind") == "Evidence":
        seeds = []
        for relation in catalog.of_kind("Relationship").values():
            if record["id"] in (relation.get("evidence_ids") or []):
                seeds.append(relation["from_entity_id"])
        for assertion in catalog.of_kind("Assertion").values():
            if record["id"] in (assertion.get("evidence_ids") or []):
                subject = assertion.get("subject_entity_id")
                if subject in catalog.of_kind("Entity"):
                    seeds.append(subject)
        return sorted(set(seeds))
    return []


def _boundary(catalog: Catalog, world_path: Path, within: str | None) -> set[str] | None:
    if not within:
        return None
    resolved = resolve_address(world_path, within, catalog=catalog)
    if resolved["resolution_method"] in UNRESOLVED:
        raise ValueError(f"construct boundary is {resolved['resolution_method']}")
    record = catalog.records.get((resolved.get("canonical") or {}).get("id"))
    if record is None or record.get("proposal_type") != "semantic_construct":
        raise ValueError("within must resolve to a construct")
    return set(catalog.construct_members(record))


def _entity_classes(catalog: Catalog) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {}
    for record in catalog.of_kind("Assertion").values():
        if record.get("predicate") != "is":
            continue
        found.setdefault(str(record.get("subject_entity_id")), set()).add(
            normalize_text(str(record.get("object_text") or ""))
        )
    return found


def _dedupe_paths(paths: list[dict[str, Any]]) -> list[dict[str, Any]]:
    found: dict[tuple[str, ...], dict[str, Any]] = {}
    for path in paths:
        key = tuple(step["relationship_id"] for step in path["steps"])
        found.setdefault(key, path)
    return list(found.values())


def _dedupe_excluded(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen = set()
    unique = []
    for item in items:
        key = (item.get("ref"), item.get("reason"), item.get("to"))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _cycle_notes(excluded: list[dict[str, Any]]) -> list[str]:
    return sorted({item["reason"] for item in excluded if str(item.get("reason", "")).startswith("cycle")})


def _bundle(world_path: Path, catalog: Catalog, ref: str) -> dict[str, Any]:
    text = str(ref).strip()
    if text.startswith("world://") or "/" in text:
        return _bundle_from_resolution(catalog, resolve_address(world_path, text, catalog=catalog))
    registry_path = world_path / "context_registry" / f"{text}.json"
    if registry_path.is_file():
        record = get_context_record(world_path, text)
        return _bundle_from_registry(catalog, record)
    compiled = catalog.records.get(text)
    if isinstance(compiled, dict) and compiled.get("kind") == "Context":
        return _bundle_from_compiled(catalog, compiled)
    for record in load_registry(world_path):
        if record.get("id") == text:
            return _bundle_from_registry(catalog, record)
    return _bundle_from_resolution(catalog, resolve_address(world_path, text, catalog=catalog))


def _bundle_from_compiled(catalog: Catalog, record: dict[str, Any]) -> dict[str, Any]:
    return {
        "address": format_address(catalog.world_id, "context", record["id"]),
        "destination": resolve_address(catalog.world_path, f"context/{record['id']}", catalog=catalog),
        "entity_ids": [
            entity_id for entity_id in record.get("entity_ids") or [] if entity_id in catalog.of_kind("Entity")
        ],
        "assertion_ids": list(record.get("assertion_ids") or []),
        "relationship_ids": list(record.get("relationship_ids") or []),
        "evidence_ids": list(record.get("evidence_ids") or []),
        "construct_ids": list(record.get("construct_ids") or []),
        "reality": "observed",
        "assumptions": [],
        "compiled_id": record["id"],
        "registry_id": None,
        "label": record.get("title") or record["id"],
    }


def _bundle_from_registry(catalog: Catalog, record: dict[str, Any]) -> dict[str, Any]:
    composition = record.get("composition") or {}
    compiled_id = composition.get("compiled_context_id")
    compiled = catalog.records.get(compiled_id) if isinstance(compiled_id, str) else None
    base = _bundle_from_compiled(catalog, compiled) if isinstance(compiled, dict) else None
    entity_ids = list(composition.get("entity_ids") or (base["entity_ids"] if base else []))
    construct_ids = list(composition.get("construct_ids") or (base["construct_ids"] if base else []))
    scenario = (record.get("lineage") or {}).get("scenario")
    assumptions = [scenario] if isinstance(scenario, str) and scenario else []
    note = composition.get("note")
    if isinstance(note, str) and note:
        assumptions.append(note)
    return {
        "address": format_address(
            catalog.world_id, "scenario" if record.get("reality") == "hypothetical" else "context", record["id"]
        ),
        "destination": {
            "address": format_address(
                catalog.world_id,
                "scenario" if record.get("reality") == "hypothetical" else "context",
                record["id"],
            ),
            "resolution_method": "exact",
            "canonical": {"kind": "context_registry", "id": record["id"]},
        },
        "entity_ids": entity_ids,
        "assertion_ids": [] if base is None else base["assertion_ids"],
        "relationship_ids": [] if base is None else base["relationship_ids"],
        "evidence_ids": [] if base is None else base["evidence_ids"],
        "construct_ids": construct_ids,
        "reality": record.get("reality") or "observed",
        "assumptions": assumptions,
        "compiled_id": compiled_id if isinstance(compiled_id, str) else None,
        "registry_id": record["id"],
        "label": record.get("name") or record["id"],
    }


def _bundle_from_resolution(catalog: Catalog, resolved: dict[str, Any]) -> dict[str, Any]:
    if resolved["resolution_method"] in UNRESOLVED:
        raise ValueError(resolved["uncertainty"][0] if resolved.get("uncertainty") else "unresolved address")
    entities = _focus_entities(catalog, resolved)
    assertions = [
        record["id"]
        for record in catalog.of_kind("Assertion").values()
        if record.get("subject_entity_id") in set(entities) and catalog.active(record)
    ]
    relationships = [
        record["id"]
        for record in catalog.of_kind("Relationship").values()
        if record.get("from_entity_id") in set(entities)
        and record.get("to_entity_id") in set(entities)
        and catalog.active(record)
    ]
    canonical = resolved.get("canonical") or {}
    compiled_id = canonical.get("id") if resolved.get("type") == "context" else None
    construct_ids = [canonical["id"]] if resolved.get("type") == "construct" and canonical.get("id") else []
    return {
        "address": resolved.get("address"),
        "destination": resolved,
        "entity_ids": entities,
        "assertion_ids": sorted(assertions),
        "relationship_ids": sorted(relationships),
        "evidence_ids": _evidence_ids(catalog, assertions, relationships),
        "construct_ids": construct_ids,
        "reality": "hypothetical" if resolved.get("epistemic") == "hypothetical" else "observed",
        "assumptions": [],
        "compiled_id": compiled_id,
        "registry_id": None,
        "label": resolved.get("address"),
    }


def _focus_entities(catalog: Catalog, resolved: dict[str, Any]) -> list[str]:
    return _seeds(catalog, resolved)


def _focus_constructs(catalog: Catalog, resolved: dict[str, Any], entity_ids: set[str]) -> list[str]:
    canonical = resolved.get("canonical") or {}
    if resolved.get("type") == "construct" and canonical.get("id"):
        return [canonical["id"]]
    return [
        construct["id"]
        for construct in catalog.constructs(accepted_only=True)
        if set(catalog.construct_members(construct)) <= entity_ids and catalog.construct_members(construct)
    ]


def _evidence_ids(catalog: Catalog, assertion_ids: list[str], relationship_ids: list[str]) -> list[str]:
    found = set()
    for record_id in assertion_ids:
        record = catalog.records.get(record_id)
        if record:
            found.update(item for item in record.get("evidence_ids") or [] if item in catalog.of_kind("Evidence"))
    for record_id in relationship_ids:
        record = catalog.records.get(record_id)
        if record:
            found.update(item for item in record.get("evidence_ids") or [] if item in catalog.of_kind("Evidence"))
    return sorted(found)


def _evidence_for_entities(catalog: Catalog, entity_ids: list[str]) -> list[dict[str, Any]]:
    wanted = set(entity_ids)
    evidence_ids: set[str] = set()
    for record in list(catalog.of_kind("Assertion").values()) + list(catalog.of_kind("Relationship").values()):
        ends = {record.get("subject_entity_id"), record.get("from_entity_id"), record.get("to_entity_id")}
        if ends & wanted:
            evidence_ids.update(record.get("evidence_ids") or [])
    return [catalog.records[item] for item in sorted(evidence_ids) if item in catalog.records]


def _traverse_assertions(catalog: Catalog, entity_ids: set[str]) -> list[dict[str, Any]]:
    return [
        record
        for record in catalog.of_kind("Assertion").values()
        if record.get("subject_entity_id") in entity_ids and catalog.active(record)
    ]


def _fit_traverse_budget(
    catalog: Catalog,
    kept: list[dict[str, Any]],
    *,
    max_entities: int | None = None,
    max_assertions: int | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[str], list[str]]:
    """Trim traversed paths to the entity/assertion budget, keeping seeds and explicit steps.

    Paths are dropped in reverse rank order (the caller sorted them by score). An entity
    dropped by budget carries its relationships with it; assertions about dropped entities
    are dropped too. Returns (kept_paths, kept_visited, exclusions, dropped_entity_ids,
    dropped_assertion_ids).
    """
    if max_entities is not None and max_entities < 1:
        raise ValueError("max_entities must be a positive integer")
    if max_assertions is not None and max_assertions < 1:
        raise ValueError("max_assertions must be a positive integer")
    excluded: list[dict[str, Any]] = []
    dropped_entities: list[str] = []
    dropped_assertions: list[str] = []
    kept_paths = list(kept)
    kept_visited: list[dict[str, Any]] = []

    seed_ids: set[str] = set()
    for item in kept_paths:
        origin = item["steps"][0].get("from_id") if item["steps"] else ""
        if origin:
            seed_ids.add(origin)

    entity_order: list[str] = []
    for item in kept_paths:
        for step in item["steps"]:
            for ident in (step["from_id"], step["to_id"]):
                if ident and ident in catalog.of_kind("Entity") and ident not in entity_order:
                    entity_order.append(ident)

    if max_entities is not None and len(entity_order) > max_entities:
        keep_set = set(entity_order[:max_entities])
        # seeds always survive; if the cap pushed a seed out, keep it and drop the lowest-ranked non-seed instead
        missing_seeds = seed_ids - keep_set
        if missing_seeds:
            for entity_id in reversed(entity_order):
                if entity_id not in keep_set and entity_id not in missing_seeds:
                    keep_set.add(entity_id)
                    break
        dropped_entities = sorted(set(entity_order) - keep_set)
        kept_paths = [
            item
            for item in kept_paths
            if not dropped_entities
            or all(
                step["to_id"] not in dropped_entities
                and (not step["from_id"] or step["from_id"] not in dropped_entities)
                for step in item["steps"]
            )
        ]
        for entity_id in dropped_entities:
            excluded.append({"ref": entity_id, "reason": f"entity over max_entities={max_entities}"})
    else:
        keep_set = set(entity_order) | seed_ids

    if max_assertions is not None:
        assertions = sorted(
            _traverse_assertions(catalog, keep_set),
            key=lambda record: (record.get("status") != "accepted", record["id"]),
        )
        for record in assertions[max_assertions:]:
            dropped_assertions.append(record["id"])
            excluded.append({"ref": record["id"], "reason": f"assertion over max_assertions={max_assertions}"})

    if kept_paths:
        seen: set[str] = set()
        for item in kept_paths:
            for step in item["steps"]:
                for ident in (step["from_id"], step["to_id"]):
                    if ident and ident not in seen:
                        seen.add(ident)
                        kept_visited.append(_ref(catalog, "entity", ident))
    return kept_paths, kept_visited, excluded, dropped_entities, dropped_assertions


def _context_package(
    catalog: Catalog,
    resolved: dict[str, Any],
    kept: list[dict[str, Any]],
    dropped_assertions: list[str],
    max_assertions: int | None,
    anchor_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Generalized ``materialize_context``: a bounded, self-describing slice for agent prompts."""
    from ..tokens import estimate

    # The anchor entity is always part of the slice, even when the walk kept no paths
    # (e.g. an entity with no relationships); otherwise the package would be blank.
    # Under a participant view the anchor counts only if the participant knows it.
    anchor_canonical = resolved.get("canonical") or {}
    anchor_id = anchor_canonical.get("id") if anchor_canonical.get("kind") == "Entity" else None
    if anchor_id and anchor_id not in catalog.of_kind("Entity"):
        anchor_id = None
    if anchor_id and anchor_ids is not None and anchor_id not in anchor_ids:
        anchor_id = None
    entity_ids = sorted(
        {
            ident
            for item in kept
            for step in item["steps"]
            for ident in (step["from_id"], step["to_id"])
            if ident and ident in catalog.of_kind("Entity")
        }
        | ({anchor_id} if anchor_id else set())
    )
    entities = [catalog.records[entity_id] for entity_id in entity_ids]
    relationships = [
        catalog.records[step["relationship_id"]]
        for item in kept
        for step in item["steps"]
        if step["relationship_id"] in catalog.of_kind("Relationship")
    ]
    assertions = [
        record
        for record in _traverse_assertions(catalog, set(entity_ids))
        if record["id"] not in set(dropped_assertions)
    ]
    evidence_records = _evidence_for_entities(catalog, entity_ids)
    relationship_ids = {step["relationship_id"] for item in kept for step in item["steps"]}
    assertion_ids = {record["id"] for record in assertions}
    evidence_ids: set[str] = set()
    for record in relationships:
        evidence_ids.update(record.get("evidence_ids") or [])
    for record in assertions:
        evidence_ids.update(record.get("evidence_ids") or [])
    kept_evidence = [record for record in evidence_records if record["id"] in evidence_ids]
    world = catalog.world
    definition = world.get("definition") if isinstance(world.get("definition"), dict) else None
    token_estimate = estimate(
        json.dumps(
            {
                "world_slice": {
                    "entities": entities,
                    "relationships": relationships,
                    "assertions": assertions,
                    "evidence": kept_evidence,
                },
                "world_definition": definition,
            },
            sort_keys=True,
        )
    )
    return {
        "record_type": "context_package",
        "anchor": resolved,
        "world_slice": {
            "world_id": catalog.world_id,
            "entities": entities,
            "relationships": relationships,
            "assertions": assertions,
            "evidence": kept_evidence,
        },
        "budget_used": {
            "entities": len(entities),
            "relationships": len(relationship_ids),
            "assertions": len(assertion_ids),
            "evidence": len(kept_evidence),
            "paths": len(kept),
            **({"max_assertions": max_assertions} if max_assertions is not None else {}),
        },
        "token_estimate": {
            "tokens": token_estimate.tokens,
            "method": token_estimate.method,
            "estimated": token_estimate.estimated,
        },
        "exclusions": dropped_assertions,
        "state_fingerprint": catalog.fingerprint()[:16],
        "world_definition": definition,
        "epistemic_note": (
            "Package contents are selected from existing World records. Assertions carry their status and "
            "interpretation level; candidate, conflicting, and inferred material is not settled knowledge."
        ),
    }


def _budget_used(kept: list[dict[str, Any]], max_entities: int | None, max_assertions: int | None) -> dict[str, Any]:
    entities = {step["to_id"] for item in kept for step in item["steps"] if step.get("to_id")}
    entities |= {item["steps"][0]["from_id"] for item in kept if item["steps"] and item["steps"][0].get("from_id")}
    evidence = {eid for item in kept for step in item["steps"] for eid in step["evidence_ids"]}
    relationships = {step["relationship_id"] for item in kept for step in item["steps"]}
    budget: dict[str, Any] = {
        "entities": len(entities),
        "relationships": len(relationships),
        "evidence": len(evidence),
        "paths": len(kept),
    }
    if max_entities is not None:
        budget["max_entities"] = max_entities
    if max_assertions is not None:
        budget["max_assertions"] = max_assertions
    return budget


def _fit_budget(catalog: Catalog, entity_ids: list[str], token_budget: int) -> tuple[list[str], list[dict[str, Any]]]:
    from ..tokens import estimate_record

    kept = []
    excluded = []
    spent = 0
    ordered = sorted(entity_ids)
    for entity_id in ordered:
        cost = max(1, estimate_record(catalog.records[entity_id]).tokens)
        if spent + cost > token_budget:
            excluded.append({"ref": entity_id, "reason": f"token budget would exceed {token_budget}"})
            continue
        spent += cost
        kept.append(entity_id)
    return kept, excluded


def _apply_composition(
    world_path: Path,
    bundle: dict[str, Any],
    *,
    entity_ids: list[str],
    construct_ids: list[str],
    purpose: str,
) -> tuple[str | None, str | None, bool, list[str]]:
    notes: list[str] = []
    compiled = compile_context(world_path, purpose, entity_ids=entity_ids or None)
    notes.append(f"compiled a new Context {compiled['id']} and left the previous Context in place")
    registry_id = bundle.get("registry_id")
    applied = True
    if registry_id:
        try:
            updated = extend_context(
                world_path,
                registry_id,
                compiled_context_id=compiled["id"],
                entity_ids=entity_ids,
                construct_ids=construct_ids or None,
            )
            registry_id = updated["id"]
            notes.append(f"extended registered context {registry_id}; the previous head was snapshotted")
        except ValueError as exc:
            applied = False
            notes.append(str(exc))
    return compiled["id"], registry_id, applied, notes


def _conflicts(catalog: Catalog, left_ids: list[str], right_ids: list[str]) -> list[dict[str, Any]]:
    right = set(right_ids)
    left = set(left_ids)
    found = []
    seen = set()
    for record_id in sorted(left | right):
        record = catalog.records.get(record_id)
        if not isinstance(record, dict):
            continue
        for other_id in record.get("conflicts_with") or []:
            pair = tuple(sorted((record_id, other_id)))
            if pair in seen or pair[0] == pair[1]:
                continue
            if record_id in (left | right) and other_id in (left | right):
                seen.add(pair)
                found.append({"left": pair[0], "right": pair[1], "reason": "declared conflicts_with"})
    return found


def _assertion_differences(
    catalog: Catalog,
    left_ids: list[str],
    right_ids: list[str],
    conflicts: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    declared = {tuple(sorted((item["left"], item["right"]))) for item in conflicts}
    grouped: dict[tuple[str, str], list[str]] = {}
    for record_id in sorted(set(left_ids) | set(right_ids)):
        record = catalog.records.get(record_id)
        if not isinstance(record, dict) or record.get("kind") != "Assertion":
            continue
        key = (str(record.get("subject_entity_id")), normalize_text(str(record.get("predicate") or "")))
        grouped.setdefault(key, []).append(record_id)
    found = []
    for ids in grouped.values():
        objects = {catalog.records[item].get("object_text") for item in ids}
        if len(objects) < 2:
            continue
        for index, left_id in enumerate(ids):
            for right_id in ids[index + 1 :]:
                if tuple(sorted((left_id, right_id))) in declared:
                    continue
                found.append(
                    {
                        "left": left_id,
                        "right": right_id,
                        "reason": "same subject and predicate with different objects; not a declared conflict",
                    }
                )
    return found


def _candidate_ref(catalog: Catalog, item: dict[str, Any]) -> dict[str, Any]:
    return _ref(
        catalog,
        item["type"],
        item["id"],
        score=item["score"],
        reasons=item["reasons"],
        resolution_method=item["resolution_method"],
    )


def _ref(catalog: Catalog, address_type: str, ident: str, **extra: Any) -> dict[str, Any]:
    payload = {
        "type": address_type,
        "id": ident,
        "address": format_address(catalog.world_id, address_type, ident),
    }
    payload.update(extra)
    return payload


def _suggestion(
    action: str,
    address: str | None,
    reason: str,
    *,
    priority: str = "medium",
    refs: list[Any] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "record_type": "navigation_recommendation",
        "priority": priority,
        "action": action,
        "address": address,
        "reason": reason,
        "refs": refs or [],
    }


def _next_steps(catalog: Catalog, resolved: dict[str, Any]) -> list[dict[str, Any]]:
    if resolved.get("resolution_method") not in RESOLVED and resolved.get("resolution_method") != "semantic":
        return []
    address = resolved.get("address")
    if not address:
        return []
    return [
        _suggestion("traverse", address, "Follow explicit relationships from this starting point.", priority="high"),
        _suggestion("reflect", address, "Look for conflicts, missing evidence, and stale claims.", priority="medium"),
    ]


def _unresolved_destination(reason: str) -> dict[str, Any]:
    return {
        "grammar": "was/1",
        "resolution_method": "unresolved",
        "address": None,
        "canonical": None,
        "alternatives": [],
        "uncertainty": [reason],
    }


def _result(operation: str, catalog: Catalog, **kwargs: Any) -> dict[str, Any]:
    payload = {
        "schema_version": SCHEMA_VERSION,
        "record_type": "navigation_result",
        "operation": operation,
        "world_id": catalog.world_id,
        "starting_address": None,
        "destination": None,
        "scope": {},
        "path": [],
        "visited": [],
        "discovered": [],
        "evidence": [],
        "excluded": [],
        "uncertainty": [],
        "suggestions": [],
        "execution": _execution("deterministic", True),
    }
    payload.update(kwargs)
    return payload


def _execution(strategy: str, deterministic: bool, **extra: Any) -> dict[str, Any]:
    return {"strategy": strategy, "deterministic": deterministic, **extra}
