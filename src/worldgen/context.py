"""Deterministic Context compilation.

A Context is a bounded, purpose-driven view over records that already exist in a World. It never creates or
changes canonical records: it selects entities, assertions, relationships, evidence and accepted constructs
that are relevant to a task, records *why* each was selected, and carries provenance, epistemic status,
temporal fields, conflicts and the World's agent constraints through unflattened.

Selection is purely deterministic (filesystem records, no model, no vector search):

1. direct matches: explicit entity refs, entity names/aliases/terms found in the purpose (terminology aliases
   from the accepted World definition are expanded), and assertion text that shares terms with the purpose;
2. accepted constructs whose label/description match the purpose contribute their members;
3. graph proximity from direct matches, preferring explicit relationships (1 hop, then 2 explicit hops)
   over inferred or co-occurrence links;
4. ranking and size limits; whatever the limits cut is reported, never silently dropped.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .contracts import CONTRACT_VERSION
from .utils import read_json, stable_id, utc_now, write_json

RECIPE_ID = "compile-context"
RECIPE_VERSION = "1.0.0"
ALGORITHM_VERSION = "1.0.0"

DEFAULT_MAX_ENTITIES = 40
DEFAULT_MAX_ASSERTIONS = 80
MAX_CONSTRUCTS = 10
EXCERPT_CHARS = 400

INACTIVE = frozenset({"rejected", "superseded"})

SCORE_EXPLICIT_REF = 100.0
SCORE_LABEL_PHRASE = 10.0
SCORE_ALIAS_PHRASE = 8.0
SCORE_TERM = 3.0
SCORE_ASSERTION_TERM = 2.0
SCORE_CONSTRUCT_MEMBER = 4.0
SCORE_EXPLICIT_HOP1 = 5.0
SCORE_EXPLICIT_HOP2 = 2.0
SCORE_OTHER_HOP1 = {"inferred": 2.0, "co_occurrence": 1.5}
ASSERTION_CONFLICT_BONUS = 0.5
ASSERTION_ACCEPTED_BONUS = 0.25

ORIENTATION_KEYS = (
    "version",
    "purpose",
    "scope",
    "boundaries",
    "intended_uses",
    "terminology",
    "source_expectations",
    "assumptions",
    "open_questions",
    "provenance",
    "updated_at",
)

STOPWORDS = frozenset(
    "a about all an and any are as at be been being but by can could do does for from get has have how i if in into "
    "is it its me my need needs of on or our please should so some task than that the their them then there these "
    "they this those to up us use using want was we were what when where which who why will with without would you "
    "your".split()
)

KIND_ORDER = {"entity": 0, "assertion": 1, "relationship": 2, "construct": 3}
BASIS_ORDER = {"explicit": 0, "inferred": 1, "co_occurrence": 2}

EPISTEMIC_BASE_NOTE = (
    "Assertions are source claims or interpretations; candidate and conflicting assertions are not verified facts."
)


# --- text helpers ---------------------------------------------------------------------------------


def _stem(word: str) -> str:
    return word[:-1] if len(word) > 3 and word.endswith("s") and not word.endswith("ss") else word


def _words(text: str) -> list[str]:
    return [_stem(w) for w in re.findall(r"[a-z0-9]+", str(text).lower())]


def _terms(words: list[str]) -> set[str]:
    return {w for w in words if w not in STOPWORDS and len(w) >= 2}


def _contains_phrase(segments: list[list[str]], phrase: list[str]) -> bool:
    if not phrase or not _terms(phrase):
        return False
    n = len(phrase)
    return any(seg[i : i + n] == phrase for seg in segments for i in range(len(seg) - n + 1))


def _sort_label(label: str) -> str:
    return " ".join(_words(label))


# --- loading ----------------------------------------------------------------------------------------


def _load_dir(world_path: Path, folder: str) -> list[dict[str, Any]]:
    records = []
    for path in sorted((world_path / folder).glob("*.json")):
        record = read_json(path)
        if isinstance(record, dict) and isinstance(record.get("id"), str):
            records.append(record)
    return records


def _active(record: dict[str, Any]) -> bool:
    return record.get("status") not in INACTIVE


def _accepted_constructs(world_path: Path) -> list[dict[str, Any]]:
    found = []
    for record in _load_dir(world_path, "proposals"):
        if (
            record.get("proposal_type") == "semantic_construct"
            and record.get("status") == "accepted"
            and isinstance(record.get("body"), dict)
        ):
            found.append(record)
    return found


def _fingerprint(world: dict[str, Any], records: dict[str, list[dict[str, Any]]]) -> str:
    state = {
        "definition": world.get("definition"),
        "foundation": world.get("foundation"),
        **records,
    }
    blob = json.dumps(state, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]


# --- selection --------------------------------------------------------------------------------------


class _Selection:
    def __init__(self) -> None:
        self.scores: dict[str, float] = defaultdict(float)
        self.reasons: dict[str, set[str]] = defaultdict(set)

    def add(self, entity_id: str, score: float, reason: str) -> None:
        self.scores[entity_id] += score
        self.reasons[entity_id].add(reason)


def _purpose_segments(purpose: str, definition: dict[str, Any] | None) -> list[list[str]]:
    """Purpose words plus the words of any terminology entry (term or alias) the purpose mentions."""
    segments = [_words(purpose)]
    terminology = (definition or {}).get("terminology")
    if not isinstance(terminology, list):
        return segments
    for entry in terminology:
        if not isinstance(entry, dict):
            continue
        names = [n for n in [entry.get("term"), *(entry.get("aliases") or [])] if isinstance(n, str) and n.strip()]
        if any(_contains_phrase([segments[0]], _words(n)) for n in names):
            segments.extend(_words(n) for n in names)
    return segments


def _validate_limit(name: str, value: Any) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


def _score_direct(
    selection: _Selection,
    entities: dict[str, dict[str, Any]],
    segments: list[list[str]],
    purpose_terms: set[str],
) -> None:
    for entity_id in sorted(entities):
        entity = entities[entity_id]
        label_words = _words(entity.get("label", ""))
        alias_words = [_words(a) for a in entity.get("aliases", []) if isinstance(a, str)]
        phrase_score = 0.0
        names = [(label_words, SCORE_LABEL_PHRASE), *((w, SCORE_ALIAS_PHRASE) for w in alias_words)]
        for words, score in names:
            if _contains_phrase(segments, words):
                phrase_score = max(phrase_score, score)
                selection.reasons[entity_id].add(f"name_match:{' '.join(words)}")
        if phrase_score:
            selection.scores[entity_id] += phrase_score
            continue
        entity_terms = _terms(label_words).union(*(_terms(w) for w in alias_words))
        overlap = sorted(purpose_terms & entity_terms)
        if overlap:
            selection.add(entity_id, SCORE_TERM * len(overlap), f"term_match:{','.join(overlap)}")


def _assertion_overlap(assertion: dict[str, Any], purpose_terms: set[str]) -> list[str]:
    text = _terms(_words(f"{assertion.get('predicate', '')} {assertion.get('object_text', '')}"))
    return sorted(purpose_terms & text)


def _expand_graph(
    selection: _Selection,
    seeds: set[str],
    relationships: dict[str, dict[str, Any]],
) -> None:
    adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for rel_id in sorted(relationships):
        rel = relationships[rel_id]
        a, b = rel["from_entity_id"], rel["to_entity_id"]
        adjacency[a].append((b, rel))
        adjacency[b].append((a, rel))

    explicit_pairs = {
        frozenset((r["from_entity_id"], r["to_entity_id"]))
        for r in relationships.values()
        if r.get("relationship_basis") == "explicit"
    }
    hop1: set[str] = set()
    for seed in sorted(seeds):
        for neighbour, rel in adjacency[seed]:
            basis = rel.get("relationship_basis", "co_occurrence")
            if basis == "explicit":
                selection.add(neighbour, SCORE_EXPLICIT_HOP1, f"explicit_relationship:{rel['id']}")
                hop1.add(neighbour)
            elif frozenset((seed, neighbour)) not in explicit_pairs:
                score = SCORE_OTHER_HOP1.get(basis, SCORE_OTHER_HOP1["co_occurrence"])
                selection.add(neighbour, score, f"{basis}_relationship:{rel['id']}")
    reached = seeds | hop1
    for middle in sorted(hop1):
        for neighbour, rel in adjacency[middle]:
            if rel.get("relationship_basis") == "explicit" and neighbour not in reached:
                selection.add(neighbour, SCORE_EXPLICIT_HOP2, f"explicit_relationship_2hop:{rel['id']}")


# --- compile ----------------------------------------------------------------------------------------


def compile_context(
    world_path: Path,
    purpose: str,
    *,
    entity_ids: list[str] | None = None,
    max_entities: int = DEFAULT_MAX_ENTITIES,
    max_assertions: int = DEFAULT_MAX_ASSERTIONS,
) -> dict[str, Any]:
    """Compile and write ``contexts/<id>.json`` and ``contexts/<id>.md``; return the Context record.

    Canonical records are never modified. The id is derived from purpose, explicit entity refs, limits and a
    fingerprint of the World state, so recompiling an unchanged World rewrites identical files.
    """
    purpose = " ".join(str(purpose).split())
    if not purpose:
        raise ValueError("purpose must be a non-empty string")
    _validate_limit("max_entities", max_entities)
    _validate_limit("max_assertions", max_assertions)
    if entity_ids is not None and (
        not isinstance(entity_ids, list) or not all(isinstance(e, str) and e for e in entity_ids)
    ):
        raise ValueError("entity_ids must be a list of non-empty strings")
    input_entity_ids = sorted(set(entity_ids or []))

    world = read_json(world_path / "world.json")
    raw = {
        "entities": _load_dir(world_path, "entities"),
        "relationships": _load_dir(world_path, "relationships"),
        "assertions": _load_dir(world_path, "assertions"),
        "evidence": _load_dir(world_path, "evidence"),
        "constructs": _accepted_constructs(world_path),
    }
    fingerprint = _fingerprint(world, raw)

    entities = {r["id"]: r for r in raw["entities"] if _active(r)}
    unknown = sorted(set(input_entity_ids) - set(entities))
    if unknown:
        raise ValueError(f"unknown entity ids: {', '.join(unknown)}")
    evidence = {r["id"]: r for r in raw["evidence"] if _active(r)}
    relationships = {
        r["id"]: r
        for r in raw["relationships"]
        if _active(r)
        and r.get("from_entity_id") in entities
        and r.get("to_entity_id") in entities
        and r["from_entity_id"] != r["to_entity_id"]
    }
    assertions = {r["id"]: r for r in raw["assertions"] if _active(r) and r.get("subject_entity_id") in entities}
    constructs = {r["id"]: r for r in raw["constructs"]}

    definition = world.get("definition") if isinstance(world.get("definition"), dict) else None
    segments = _purpose_segments(purpose, definition)
    purpose_terms: set[str] = set().union(*(_terms(s) for s in segments))

    # 1. direct matches
    selection = _Selection()
    for entity_id in input_entity_ids:
        selection.add(entity_id, SCORE_EXPLICIT_REF, "explicit_entity_ref")
    _score_direct(selection, entities, segments, purpose_terms)
    for assertion_id in sorted(assertions):
        overlap = _assertion_overlap(assertions[assertion_id], purpose_terms)
        if overlap:
            selection.add(
                assertions[assertion_id]["subject_entity_id"],
                SCORE_ASSERTION_TERM * len(overlap),
                f"assertion_match:{assertion_id}",
            )
    seeds = {e for e, s in selection.scores.items() if s > 0}

    # 2. accepted constructs that match the task contribute their members
    matched_constructs: dict[str, list[str]] = {}
    for construct_id in sorted(constructs):
        body = constructs[construct_id]["body"]
        overlap = sorted(purpose_terms & _terms(_words(f"{body.get('label', '')} {body.get('description', '')}")))
        if overlap:
            matched_constructs[construct_id] = overlap
            for member in sorted(m for m in body.get("member_entity_ids", []) if m in entities):
                selection.add(member, SCORE_CONSTRUCT_MEMBER, f"member_of_construct:{construct_id}")

    # 3. graph proximity (explicit relationships preferred)
    _expand_graph(selection, seeds, relationships)

    # 4. rank and limit entities
    ranked = sorted(
        (e for e, s in selection.scores.items() if s > 0),
        key=lambda e: (-selection.scores[e], _sort_label(entities[e].get("label", "")), e),
    )
    chosen_entities = ranked[:max_entities]
    over_limit_entities = sorted(ranked[max_entities:])
    chosen_set = set(chosen_entities)

    # assertions about chosen entities, ranked; conflict counterparts are pulled in while room remains
    conflicts_of: dict[str, set[str]] = defaultdict(set)
    for aid, assertion in assertions.items():
        for other in assertion.get("conflicts_with", []) or []:
            if other in assertions:
                conflicts_of[aid].add(other)
                conflicts_of[other].add(aid)
    pool = {aid: a for aid, a in assertions.items() if a["subject_entity_id"] in chosen_set}
    assertion_reasons: dict[str, set[str]] = {}
    assertion_scores: dict[str, float] = {}
    for aid, assertion in pool.items():
        score = selection.scores[assertion["subject_entity_id"]]
        reasons = {f"subject_selected:{assertion['subject_entity_id']}"}
        overlap = _assertion_overlap(assertion, purpose_terms)
        if overlap:
            score += SCORE_ASSERTION_TERM * len(overlap)
            reasons.add(f"assertion_text_match:{','.join(overlap)}")
        if conflicts_of.get(aid) or assertion.get("status") == "conflicting":
            score += ASSERTION_CONFLICT_BONUS
        if assertion.get("status") == "accepted":
            score += ASSERTION_ACCEPTED_BONUS
        assertion_scores[aid] = score
        assertion_reasons[aid] = reasons
    ranked_assertions = sorted(pool, key=lambda a: (-assertion_scores[a], a))
    chosen_assertions: list[str] = []
    for aid in ranked_assertions:
        if len(chosen_assertions) >= max_assertions:
            break
        if aid in chosen_assertions:
            continue
        chosen_assertions.append(aid)
        for other in sorted(conflicts_of.get(aid, ())):
            if other in pool and other not in chosen_assertions and len(chosen_assertions) < max_assertions:
                chosen_assertions.append(other)
                assertion_reasons[other].add(f"conflicts_with:{aid}")
    assertion_set = set(chosen_assertions)
    over_limit_assertions = sorted(set(pool) - assertion_set)

    # relationships among chosen entities (explicit first), capped by the assertion limit
    candidate_rels = sorted(
        (r for r in relationships.values() if r["from_entity_id"] in chosen_set and r["to_entity_id"] in chosen_set),
        key=lambda r: (BASIS_ORDER.get(r.get("relationship_basis"), 3), r["id"]),
    )
    chosen_rels = candidate_rels[:max_assertions]
    over_limit_rels = sorted(r["id"] for r in candidate_rels[max_assertions:])

    # constructs: term-matched, or containing a chosen entity
    construct_rows: list[tuple[tuple[Any, ...], dict[str, Any], str]] = []
    for construct_id in sorted(constructs):
        body = constructs[construct_id]["body"]
        members = sorted({m for m in body.get("member_entity_ids", []) if isinstance(m, str)})
        in_context = [m for m in members if m in chosen_set]
        if construct_id in matched_constructs:
            reason = f"task_match:{','.join(matched_constructs[construct_id])}"
            tier = 0
        elif in_context:
            reason, tier = "contains_selected_entity", 1
        else:
            continue
        key = (tier, -len(in_context), _sort_label(str(body.get("label", ""))), construct_id)
        construct_rows.append((key, constructs[construct_id], reason))
    construct_rows.sort(key=lambda row: row[0])
    chosen_constructs = construct_rows[:MAX_CONSTRUCTS]

    # evidence backing everything selected
    evidence_ids: set[str] = set()
    for aid in assertion_set:
        evidence_ids.update(e for e in assertions[aid].get("evidence_ids", []) if e in evidence)
    for rel in chosen_rels:
        evidence_ids.update(e for e in rel.get("evidence_ids", []) if e in evidence)
    for _, proposal, _reason in chosen_constructs:
        evidence_ids.update(e for e in proposal["body"].get("supporting_evidence_ids", []) if e in evidence)

    # --- assemble ---
    entity_items = [
        {
            "id": e,
            "label": entities[e].get("label"),
            "aliases": sorted(entities[e].get("aliases", [])),
            "status": entities[e].get("status"),
            "source_ids": sorted(entities[e].get("source_ids", [])),
            "relevance_score": selection.scores[e],
        }
        for e in chosen_entities
    ]
    assertion_items = []
    for aid in chosen_assertions:
        a = assertions[aid]
        item: dict[str, Any] = {
            "id": aid,
            "subject_entity_id": a["subject_entity_id"],
            "subject_label": entities[a["subject_entity_id"]].get("label"),
            "predicate": a.get("predicate"),
            "object_text": a.get("object_text"),
            "status": a.get("status"),
            "interpretation_level": a.get("interpretation_level"),
            "evidence_ids": sorted(a.get("evidence_ids", [])),
        }
        for optional in ("confidence", "source_id", "valid_from", "valid_until"):
            if optional in a:
                item[optional] = a[optional]
        if conflicts_of.get(aid):
            item["conflicts_with"] = sorted(conflicts_of[aid])
        assertion_items.append(item)
    relationship_items = [
        {
            "id": r["id"],
            "from_entity_id": r["from_entity_id"],
            "to_entity_id": r["to_entity_id"],
            "relationship_type": r.get("relationship_type"),
            "relationship_basis": r.get("relationship_basis"),
            "status": r.get("status"),
            "evidence_ids": sorted(r.get("evidence_ids", [])),
            **({"confidence": r["confidence"]} if "confidence" in r else {}),
        }
        for r in chosen_rels
    ]
    construct_items = []
    for _key, proposal, _reason in chosen_constructs:
        body = proposal["body"]
        members = sorted({m for m in body.get("member_entity_ids", []) if isinstance(m, str)})
        construct_items.append(
            {
                "id": proposal["id"],
                "label": body.get("label"),
                "kind": body.get("kind"),
                "description": body.get("description"),
                "status": proposal.get("status"),
                "member_entity_ids": members,
                "members_in_context": [m for m in members if m in chosen_set],
                "supporting_evidence_ids": sorted(body.get("supporting_evidence_ids", [])),
                "caveats": list(body.get("caveats", [])),
                "alternatives": list(body.get("alternatives", [])),
                "discovery_method": body.get("discovery_method"),
                "basis": body.get("basis"),
            }
        )
    evidence_items = []
    for eid in sorted(evidence_ids):
        ev = evidence[eid]
        excerpt = " ".join(str(ev.get("excerpt", "")).split())
        truncated = len(excerpt) > EXCERPT_CHARS
        evidence_items.append(
            {
                "id": eid,
                "source_id": ev.get("source_id"),
                "source_reference": ev.get("source_reference"),
                "excerpt": excerpt[:EXCERPT_CHARS],
                "excerpt_truncated": truncated,
                "observed_at": ev.get("observed_at"),
                "status": ev.get("status"),
            }
        )

    conflict_entries: list[dict[str, Any]] = []
    seen_conflicts: set[tuple[tuple[str, ...], tuple[str, ...]]] = set()
    for aid in sorted(assertion_set):
        others = conflicts_of.get(aid, set())
        if not others and assertions[aid].get("status") != "conflicting":
            continue
        group = tuple(sorted({aid} | (others & assertion_set)))
        omitted = tuple(sorted(others - assertion_set))
        if (group, omitted) in seen_conflicts:
            continue
        seen_conflicts.add((group, omitted))
        conflict_entries.append({"assertion_ids": list(group), "counterparts_omitted": list(omitted)})

    reason_items = (
        [("entity", e, selection.reasons[e]) for e in chosen_entities]
        + [("assertion", a, assertion_reasons[a]) for a in chosen_assertions]
        + [("relationship", r["id"], {"links_selected_entities"}) for r in chosen_rels]
        + [("construct", p["id"], {reason}) for _k, p, reason in chosen_constructs]
    )
    selection_reasons = [
        {"kind": kind, "id": rid, "reasons": sorted(reasons)}
        for kind, rid, reasons in sorted(reason_items, key=lambda i: (KIND_ORDER[i[0]], i[1]))
    ]

    missing: list[str] = []
    if definition is None:
        missing.append(
            "No accepted world definition; run characterization to add purpose, scope, and agent constraints."
        )
    if not ranked:
        missing.append("No records matched the purpose; the context is empty. Name an entity or refine the purpose.")
    if over_limit_entities:
        missing.append(f"{len(over_limit_entities)} relevant entities omitted by max_entities={max_entities}.")
    if over_limit_assertions:
        missing.append(f"{len(over_limit_assertions)} assertions omitted by max_assertions={max_assertions}.")
    if over_limit_rels:
        missing.append(f"{len(over_limit_rels)} relationships omitted by max_assertions={max_assertions}.")
    with_assertions = {assertions[a]["subject_entity_id"] for a in assertion_set}
    for e in sorted(chosen_set - with_assertions):
        missing.append(f"No assertions selected for entity {entities[e].get('label')} ({e}).")
    for aid in sorted(assertion_set):
        if not any(ev in evidence for ev in assertions[aid].get("evidence_ids", [])):
            missing.append(f"Assertion {aid} has no resolvable evidence.")
    for entry in conflict_entries:
        if entry["counterparts_omitted"]:
            missing.append(
                f"Conflict counterparts omitted from context: {', '.join(entry['counterparts_omitted'])} "
                f"(conflicts with {', '.join(entry['assertion_ids'])})."
            )

    epistemic = [EPISTEMIC_BASE_NOTE]
    if construct_items:
        epistemic.append("Constructs are accepted organizational interpretations, not observed facts.")
    if any(r.get("relationship_basis") != "explicit" for r in relationship_items):
        epistemic.append("Inferred and co-occurrence relationships are weaker than explicit relationships.")
    if conflict_entries:
        epistemic.append("Conflicting assertions are listed side by side; none has been resolved.")

    orientation = None
    constraints: list[str] = []
    if definition is not None:
        orientation = {k: definition[k] for k in ORIENTATION_KEYS if k in definition}
        raw_constraints = definition.get("agent_constraints", [])
        constraints = [c for c in raw_constraints if isinstance(c, str)] if isinstance(raw_constraints, list) else []
    foundation = world.get("foundation") if isinstance(world.get("foundation"), dict) else None

    limits = {"max_entities": max_entities, "max_assertions": max_assertions}
    context_id = stable_id(
        "context", purpose, ",".join(input_entity_ids), f"{max_entities}/{max_assertions}", fingerprint
    )
    json_path = world_path / "contexts" / f"{context_id}.json"
    compiled_at = utc_now()
    if json_path.is_file():  # identical purpose, limits and world state: keep the original compile time
        previous = read_json(json_path).get("compilation", {})
        compiled_at = previous.get("compiled_at", compiled_at) if isinstance(previous, dict) else compiled_at

    context: dict[str, Any] = {
        "id": context_id,
        "kind": "Context",
        "contract_version": CONTRACT_VERSION,
        "created_at": compiled_at,
        "status": "active",
        "title": f"Context: {purpose[:80]}",
        "description": "Deterministically compiled, purpose-driven view of existing World records.",
        "purpose": purpose,
        "task_terms": sorted(purpose_terms),
        "entity_ids": sorted(chosen_entities),
        "assertion_ids": sorted(chosen_assertions),
        "relationship_ids": sorted(r["id"] for r in chosen_rels),
        "evidence_ids": sorted(evidence_ids),
        "construct_ids": sorted(p["id"] for _k, p, _r in chosen_constructs),
        "compilation": {
            "world_id": world.get("id"),
            "world_name": world.get("name"),
            "state_fingerprint": fingerprint,
            "compiled_at": compiled_at,
            "recipe": {"id": RECIPE_ID, "version": RECIPE_VERSION},
            "algorithm_version": ALGORITHM_VERSION,
            "limits": limits,
            "input_entity_ids": input_entity_ids,
        },
        "world_definition": orientation,
        "world_foundation": foundation,
        "agent_constraints": constraints,
        "entities": entity_items,
        "assertions": assertion_items,
        "relationships": relationship_items,
        "constructs": construct_items,
        "evidence": evidence_items,
        "conflicts": conflict_entries,
        "selection_reasons": selection_reasons,
        "excluded": {
            "entity_ids_over_limit": over_limit_entities,
            "assertion_ids_over_limit": over_limit_assertions,
            "relationship_ids_over_limit": over_limit_rels,
        },
        "missing_knowledge": missing,
        "epistemic_notes": epistemic,
        "markdown_path": f"contexts/{context_id}.md",
    }
    write_json(json_path, context)
    (world_path / "contexts" / f"{context_id}.md").write_text(render_markdown(context), encoding="utf-8")
    return context


# --- markdown ---------------------------------------------------------------------------------------


def _bullets(items: list[Any]) -> list[str]:
    return [f"- {item}" for item in items]


def _reasons_for(context: dict[str, Any]) -> dict[tuple[str, str], list[str]]:
    return {(r["kind"], r["id"]): r["reasons"] for r in context["selection_reasons"]}


def render_markdown(context: dict[str, Any]) -> str:
    """Agent-facing Markdown for a compiled Context. Pure function of the record, so it is deterministic."""
    reasons = _reasons_for(context)
    comp = context["compilation"]
    lines: list[str] = [
        f"# Context: {context['purpose']}",
        "",
        f"- Context id: `{context['id']}`",
        f"- World: {comp.get('world_name')} (`{comp.get('world_id')}`)",
        f"- World state fingerprint: `{comp['state_fingerprint']}`",
        f"- Compiled at: {comp['compiled_at']}",
        f"- Limits: max_entities={comp['limits']['max_entities']}, max_assertions={comp['limits']['max_assertions']}",
        "",
        "> Everything below was selected from existing World records. Assertions are claims with the status and "
        "interpretation level shown, not verified facts. Do not treat candidate, conflicting, or inferred "
        "material as settled.",
        "",
        "## World orientation",
        "",
    ]
    definition = context.get("world_definition")
    if definition:
        for key in ("purpose", "scope"):
            if definition.get(key):
                lines.append(f"- {key.capitalize()}: {definition[key]}")
        for key, title in (
            ("boundaries", "Boundaries"),
            ("intended_uses", "Intended uses"),
            ("source_expectations", "Source expectations"),
            ("assumptions", "Assumptions"),
        ):
            if definition.get(key):
                lines.append(f"- {title}:")
                lines.extend(f"  - {item}" for item in definition[key])
        if definition.get("terminology"):
            lines.append("- Terminology:")
            for entry in definition["terminology"]:
                aliases = f" (aliases: {', '.join(entry['aliases'])})" if entry.get("aliases") else ""
                meaning = f": {entry['definition']}" if entry.get("definition") else ""
                lines.append(f"  - {entry['term']}{aliases}{meaning}")
        if definition.get("open_questions"):
            lines.append("- Open questions:")
            lines.extend(f"  - {item}" for item in definition["open_questions"])
    else:
        lines.append("_No accepted world definition._")
    foundation = context.get("world_foundation")
    if foundation:
        lines.append("")
        lines.append("World foundation (seeded):")
        for key in sorted(foundation):
            lines.append(f"- {key}: {foundation[key]}")
    lines += ["", "## Agent constraints", ""]
    lines += _bullets(context["agent_constraints"]) if context["agent_constraints"] else ["_None declared._"]

    lines += ["", "## Entities", ""]
    if not context["entities"]:
        lines.append("_None selected._")
    for entity in context["entities"]:
        lines.append(f"### {entity['label']} (`{entity['id']}`) - {entity['status']}")
        if entity["aliases"]:
            lines.append(f"- Aliases: {', '.join(entity['aliases'])}")
        lines.append(f"- Selected because: {'; '.join(reasons.get(('entity', entity['id']), []))}")
        lines.append("")

    lines += ["## Assertions", ""]
    if not context["assertions"]:
        lines.append("_None selected._")
    for a in context["assertions"]:
        lines.append(f"- `{a['id']}` **{a['subject_label']}** {a['predicate']} {a['object_text']}")
        detail = [f"status: {a['status']}", f"interpretation: {a['interpretation_level']}"]
        if "confidence" in a:
            detail.append(f"confidence: {a['confidence']}")
        if "source_id" in a:
            detail.append(f"source: {a['source_id']}")
        if "valid_from" in a:
            detail.append(f"valid from: {a['valid_from']}")
        if "valid_until" in a:
            detail.append(f"valid until: {a['valid_until']}")
        detail.append(f"evidence: {', '.join(a['evidence_ids']) or 'none'}")
        if a.get("conflicts_with"):
            detail.append(f"conflicts with: {', '.join(a['conflicts_with'])}")
        lines.append(f"  - {'; '.join(detail)}")
        lines.append(f"  - selected because: {'; '.join(reasons.get(('assertion', a['id']), []))}")

    lines += ["", "## Relationships", ""]
    if not context["relationships"]:
        lines.append("_None selected._")
    labels = {e["id"]: e["label"] for e in context["entities"]}
    for r in context["relationships"]:
        lines.append(
            f"- `{r['id']}` {labels.get(r['from_entity_id'], r['from_entity_id'])} "
            f"{r['relationship_type']} {labels.get(r['to_entity_id'], r['to_entity_id'])} "
            f"(basis: {r['relationship_basis']}; status: {r['status']}; evidence: {', '.join(r['evidence_ids']) or 'none'})"
        )

    lines += ["", "## Constructs (interpretations)", ""]
    if not context["constructs"]:
        lines.append("_None selected._")
    for c in context["constructs"]:
        lines.append(f"- `{c['id']}` **{c['label']}** ({c['kind']}, {c['status']}): {c['description']}")
        lines.append(f"  - members in context: {', '.join(c['members_in_context']) or 'none'}")
        lines.append(f"  - selected because: {'; '.join(reasons.get(('construct', c['id']), []))}")
        for caveat in c["caveats"]:
            lines.append(f"  - caveat: {caveat}")

    lines += ["", "## Conflicts", ""]
    if not context["conflicts"]:
        lines.append("_No conflicts among selected assertions._")
    for entry in context["conflicts"]:
        text = f"- conflicting assertions: {', '.join(entry['assertion_ids'])}"
        if entry["counterparts_omitted"]:
            text += f" (counterparts omitted: {', '.join(entry['counterparts_omitted'])})"
        lines.append(text)

    lines += ["", "## Evidence", ""]
    if not context["evidence"]:
        lines.append("_None._")
    for ev in context["evidence"]:
        ellipsis = "..." if ev["excerpt_truncated"] else ""
        lines.append(
            f"- `{ev['id']}` source `{ev['source_id']}` ref {ev['source_reference']} observed {ev['observed_at']}: "
            f'"{ev["excerpt"]}{ellipsis}"'
        )

    lines += ["", "## Missing knowledge and limits", ""]
    lines += _bullets(context["missing_knowledge"]) if context["missing_knowledge"] else ["_None noted._"]
    lines += ["", "## Epistemic notes", ""]
    lines += _bullets(context["epistemic_notes"])
    return "\n".join(lines) + "\n"


# --- retrieval --------------------------------------------------------------------------------------


def get_context(world_path: Path, context_id: str) -> dict[str, Any]:
    """Return a compiled Context record. Raises FileNotFoundError if absent."""
    if not context_id or context_id != Path(context_id).name or context_id in {".", ".."}:
        raise FileNotFoundError(f"context not found: {context_id}")
    path = world_path / "contexts" / f"{context_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"context not found: {context_id}")
    return read_json(path)


def get_context_markdown(world_path: Path, context_id: str) -> str:
    get_context(world_path, context_id)
    return (world_path / "contexts" / f"{context_id}.md").read_text(encoding="utf-8")
