"""Semantic construct discovery.

A *construct* is an organizational/interpretive grouping of existing entities (a capability, system, concern,
process, ...). Constructs are written as ``semantic_construct`` proposals only; they never create entities,
relationships, or assertions, and every one cites supporting records that exist in the world.

Stage A (always) derives candidates deterministically from relationships, assertions, evidence, and labels.
Stage B (optional) asks a model for higher-level groupings, then schema-validates the answer and rejects
anything that references unknown or unrelated records.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .contracts import CONTRACT_VERSION
from .models import ModelConfig, complete_with_litellm
from .review import register_acceptance_handler
from .utils import normalize_text, read_json, stable_id, utc_now, write_json

PROPOSAL_TYPE = "semantic_construct"
CONSTRUCT_KINDS = ("capability", "system", "concern", "process", "responsibility", "group", "other")

INACTIVE = frozenset({"rejected", "superseded"})
ACTIVE_PROPOSAL_STATUSES = frozenset({"proposed", "accepted"})

REL_WEIGHTS = {"explicit": 1.0, "inferred": 0.4, "co_occurrence": 0.3}
ASSERTION_WEIGHTS = {"accepted": 0.9, "candidate": 0.6, "conflicting": 0.3}
TERM_WEIGHT = 0.15

MIN_MEMBERS = 2
MIN_EGO_NEIGHBORS = 2
MIN_CO_OCCURRENCE_EVIDENCE = 2
MAX_TERM_GROUPS = 20
# Same-identity constructs whose membership overlaps at least this much (Jaccard) are not a material change.
MINOR_CHANGE_JACCARD = 0.8
# Different-label deterministic groups of the same basis are treated as revisions when nested and this similar.
REVISION_MIN_JACCARD = 0.5

MODEL_CANDIDATE_LIMIT = 20
MODEL_EXISTING_LIMIT = 20
MODEL_LIST_LIMIT = 12
MODEL_EXCERPT_CHARS = 160

STOPWORDS = frozenset({"the", "and", "with", "from", "for", "this", "that", "project"})

CAVEATS = {
    "explicit_relationships": [
        "Derived from one entity's direct explicit relationships; neighbours may belong to other groupings too."
    ],
    "shared_assertion": ["Members share an asserted classification; the assertions are source claims, not verified."],
    "co_occurrence": ["Members were only mentioned together; co-mention is not an explicit relationship."],
    "shared_label_term": ["Members share a word in their labels, which may be coincidence."],
}


def construct_id(label: str, member_entity_ids: list[str]) -> str:
    """Stable proposal id from the normalized label and the sorted, de-duplicated member ids."""
    return stable_id("proposal", PROPOSAL_TYPE, normalize_text(label), ",".join(sorted(set(member_entity_ids))))


# --- world snapshot -------------------------------------------------------------


def _load_dir(world_path: Path, folder: str) -> list[dict[str, Any]]:
    records = []
    for path in sorted((world_path / folder).glob("*.json")):
        record = read_json(path)
        if isinstance(record, dict) and isinstance(record.get("id"), str):
            records.append(record)
    return records


def _active(record: dict[str, Any]) -> bool:
    return record.get("status") not in INACTIVE


@dataclass
class _World:
    entities: dict[str, dict[str, Any]]
    relationships: dict[str, dict[str, Any]]
    assertions: dict[str, dict[str, Any]]
    evidence: dict[str, dict[str, Any]]
    _names: dict[str, list[str]] = field(default_factory=dict)
    _excerpts: dict[str, str] = field(default_factory=dict)

    def label(self, entity_id: str) -> str:
        return str(self.entities[entity_id].get("label", entity_id))

    def names(self, entity_id: str) -> list[str]:
        if entity_id not in self._names:
            entity = self.entities[entity_id]
            raw = [entity.get("label", ""), *entity.get("aliases", [])]
            self._names[entity_id] = [n for n in dict.fromkeys(normalize_text(str(r)) for r in raw) if len(n) >= 2]
        return self._names[entity_id]

    def mentions(self, evidence_id: str, entity_id: str) -> bool:
        if evidence_id not in self._excerpts:
            self._excerpts[evidence_id] = f" {normalize_text(str(self.evidence[evidence_id].get('excerpt', '')))} "
        text = self._excerpts[evidence_id]
        return any(f" {name} " in text for name in self.names(entity_id))

    def evidence_of(self, record: dict[str, Any]) -> set[str]:
        return {e for e in record.get("evidence_ids", []) if e in self.evidence}


def _load_world(world_path: Path) -> _World:
    entities = {r["id"]: r for r in _load_dir(world_path, "entities") if _active(r)}
    evidence = {r["id"]: r for r in _load_dir(world_path, "evidence") if _active(r)}
    relationships = {
        r["id"]: r
        for r in _load_dir(world_path, "relationships")
        if _active(r)
        and r.get("from_entity_id") in entities
        and r.get("to_entity_id") in entities
        and r.get("from_entity_id") != r.get("to_entity_id")
    }
    assertions = {
        r["id"]: r for r in _load_dir(world_path, "assertions") if _active(r) and r.get("subject_entity_id") in entities
    }
    return _World(entities, relationships, assertions, evidence)


def _touches(rel: dict[str, Any], members: set[str]) -> bool:
    return rel["from_entity_id"] in members or rel["to_entity_id"] in members


# --- candidate construction -----------------------------------------------------


def _jaccard(a: set[str], b: set[str]) -> float:
    return len(a & b) / len(a | b) if a | b else 1.0


def _build(
    world: _World,
    *,
    label: str,
    kind: str,
    description: str,
    members: set[str],
    basis: str,
    method: str,
    rel_ids: set[str],
    assertion_ids: set[str],
    declared_evidence: set[str],
    alternatives: list[str] | None = None,
    caveats: list[str] | None = None,
) -> dict[str, Any] | None:
    """Assemble a construct dict, dropping members that lack supporting records. None if it cannot be grounded."""
    requested = sorted(members)
    rels = {i: world.relationships[i] for i in rel_ids if i in world.relationships}
    assertions = {i: world.assertions[i] for i in assertion_ids if i in world.assertions}
    declared = {e for e in declared_evidence if e in world.evidence}

    def support(entity_id: str) -> tuple[list[str], list[str], list[str]]:
        m_rels = sorted(i for i, r in rels.items() if entity_id in (r["from_entity_id"], r["to_entity_id"]))
        m_asserts = sorted(i for i, a in assertions.items() if a["subject_entity_id"] == entity_id)
        evidence = {e for i in m_rels for e in world.evidence_of(rels[i])}
        evidence |= {e for i in m_asserts for e in world.evidence_of(assertions[i])}
        evidence |= {e for e in declared if world.mentions(e, entity_id)}
        return m_rels, m_asserts, sorted(evidence)

    # Every retained member must be backed by at least one existing evidence record.
    retained = [m for m in requested if support(m)[2]]
    if len(retained) < MIN_MEMBERS:
        return None
    retained_set = set(retained)
    rels = {i: r for i, r in rels.items() if _touches(r, retained_set)}
    assertions = {i: a for i, a in assertions.items() if a["subject_entity_id"] in retained_set}
    members_out = []
    evidence: set[str] = set()
    for entity_id in retained:
        m_rels, m_asserts, m_evidence = support(entity_id)
        members_out.append(
            {
                "entity_id": entity_id,
                "label": world.label(entity_id),
                "supporting_relationship_ids": m_rels,
                "supporting_assertion_ids": m_asserts,
                "supporting_evidence_ids": m_evidence,
            }
        )
        evidence.update(m_evidence)
    if not evidence:
        return None

    rel_basis = Counter(r.get("relationship_basis", "co_occurrence") for r in rels.values())
    support_basis = {
        "explicit": rel_basis.get("explicit", 0),
        "inferred": rel_basis.get("inferred", 0),
        "co_occurrence": rel_basis.get("co_occurrence", 0),
        "assertions": len(assertions),
    }
    score = sum(REL_WEIGHTS.get(r.get("relationship_basis"), REL_WEIGHTS["co_occurrence"]) for r in rels.values())
    score += sum(ASSERTION_WEIGHTS.get(a.get("status"), ASSERTION_WEIGHTS["candidate"]) for a in assertions.values())
    if basis == "shared_label_term":
        score += TERM_WEIGHT
    by_source = Counter(str(world.evidence[e].get("source_id", "unknown")) for e in evidence)
    return {
        "id": construct_id(label, retained),
        "kind": kind,
        "label": label.strip(),
        "description": description,
        "member_entity_ids": retained,
        "members": members_out,
        "supporting_relationship_ids": sorted(rels),
        "supporting_assertion_ids": sorted(assertions),
        "supporting_evidence_ids": sorted(evidence),
        "support_score": round(score, 3),
        "support_basis": support_basis,
        "epistemic_status": dict(sorted(Counter(str(a.get("status")) for a in assertions.values()).items())),
        "source_distribution": {"total_sources": len(by_source), "by_source": dict(sorted(by_source.items()))},
        "overlaps": [],
        "excluded_entity_ids": sorted(set(requested) - retained_set),
        "alternatives": list(alternatives or []),
        "caveats": list(caveats if caveats is not None else CAVEATS.get(basis, [])),
        "discovery_method": method,
        "basis": basis,
    }


def _rank_key(candidate: dict[str, Any]) -> tuple[Any, ...]:
    support = candidate["support_basis"]
    # Label-term groups are the weakest hypothesis: they never outrank a real cluster, however many records
    # their members happen to have.
    if candidate["basis"] == "shared_label_term":
        tier = 0
    else:
        tier = 2 if support["explicit"] else 1 if support["assertions"] else 0
    return (-tier, -candidate["support_score"], candidate["label"].lower(), candidate["id"])


def _explicit_groups(world: _World) -> list[tuple[str, set[str], set[str]]]:
    explicit = {i: r for i, r in world.relationships.items() if r.get("relationship_basis") == "explicit"}
    adjacency: dict[str, set[str]] = defaultdict(set)
    for rel in explicit.values():
        adjacency[rel["from_entity_id"]].add(rel["to_entity_id"])
        adjacency[rel["to_entity_id"]].add(rel["from_entity_id"])

    def induced(members: set[str]) -> set[str]:
        return {i for i, r in explicit.items() if r["from_entity_id"] in members and r["to_entity_id"] in members}

    hub_order = sorted(adjacency, key=lambda e: (-len(adjacency[e]), normalize_text(world.label(e)), e))
    egos: dict[frozenset[str], str] = {}
    for hub in hub_order:
        if len(adjacency[hub]) >= MIN_EGO_NEIGHBORS:
            egos.setdefault(frozenset({hub, *adjacency[hub]}), hub)
    maximal = [s for s in egos if not any(s < other for other in egos)]
    groups = [(f"{world.label(egos[s])} group", set(s), induced(set(s))) for s in maximal]
    for entity_id in sorted(adjacency):
        (other,) = adjacency[entity_id] if len(adjacency[entity_id]) == 1 else (None,)
        if other is not None and len(adjacency[other]) == 1 and entity_id < other:
            pair = {entity_id, other}
            names = sorted([world.label(entity_id), world.label(other)], key=str.lower)
            groups.append((f"{names[0]} + {names[1]}", pair, induced(pair)))
    return groups


def _assertion_groups(world: _World) -> list[tuple[str, set[str], set[str]]]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for assertion in world.assertions.values():
        grouped[(normalize_text(assertion["predicate"]), normalize_text(assertion["object_text"]))].append(assertion)
    groups = []
    for (predicate, _obj), items in sorted(grouped.items()):
        subjects = {a["subject_entity_id"] for a in items}
        if len(subjects) < MIN_MEMBERS:
            continue
        object_text = str(items[0]["object_text"]).strip()
        label = object_text if predicate == "is" else f"{items[0]['predicate']} {object_text}"
        groups.append((label, subjects, {a["id"] for a in items}))
    return groups


def _co_occurrence_groups(world: _World) -> list[tuple[str, set[str], set[str]]]:
    explicit_pairs = {
        frozenset((r["from_entity_id"], r["to_entity_id"]))
        for r in world.relationships.values()
        if r.get("relationship_basis") == "explicit"
    }
    pairs: dict[frozenset[str], list[dict[str, Any]]] = defaultdict(list)
    for rel in world.relationships.values():
        if rel.get("relationship_basis") == "explicit":
            continue
        pair = frozenset((rel["from_entity_id"], rel["to_entity_id"]))
        if pair not in explicit_pairs:
            pairs[pair].append(rel)
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    qualifying: dict[frozenset[str], list[dict[str, Any]]] = {}
    for pair, rels in pairs.items():
        evidence = {e for r in rels for e in world.evidence_of(r)}
        if any(r.get("relationship_basis") == "inferred" for r in rels) or len(evidence) >= MIN_CO_OCCURRENCE_EVIDENCE:
            qualifying[pair] = rels
            a, b = sorted(pair)
            parent[find(a)] = find(b)
    components: dict[str, set[str]] = defaultdict(set)
    for pair in qualifying:
        for entity_id in pair:
            components[find(entity_id)].add(entity_id)
    groups = []
    for members in components.values():
        degree = Counter(e for pair in qualifying if pair <= members for e in pair)
        hub = min(members, key=lambda e: (-degree[e], normalize_text(world.label(e)), e))
        rel_ids = {r["id"] for pair, rels in qualifying.items() if pair <= members for r in rels}
        groups.append((f"{world.label(hub)} co-occurrence", members, rel_ids))
    return groups


def _term_groups(world: _World) -> list[tuple[str, set[str], set[str], set[str], set[str]]]:
    by_token: dict[str, set[str]] = defaultdict(set)
    for entity_id in world.entities:
        for token in normalize_text(world.label(entity_id)).split():
            if len(token) >= 3 and token not in STOPWORDS:
                by_token[token].add(entity_id)
    ranked = sorted(((t, m) for t, m in by_token.items() if len(m) >= MIN_MEMBERS), key=lambda i: (-len(i[1]), i[0]))
    groups = []
    for token, members in ranked[:MAX_TERM_GROUPS]:
        # Only relationships between members of this group count; edges to outsiders say nothing about the term.
        rel_ids = {
            i for i, r in world.relationships.items() if r["from_entity_id"] in members and r["to_entity_id"] in members
        }
        assertion_ids = {i for i, a in world.assertions.items() if a["subject_entity_id"] in members}
        mentioned = {e for e in world.evidence if any(world.mentions(e, m) for m in members)}
        groups.append((token, members, rel_ids, assertion_ids, mentioned))
    return groups


def _description(basis: str, labels: list[str]) -> str:
    shown = ", ".join(labels[:6]) + (f", and {len(labels) - 6} more" if len(labels) > 6 else "")
    reason = {
        "explicit_relationships": "are directly related through explicit relationships",
        "shared_assertion": "share the same asserted classification",
        "co_occurrence": "are repeatedly mentioned together",
        "shared_label_term": "share a term in their labels",
    }[basis]
    return f"{len(labels)} entities ({shown}) {reason}."


def _attach_overlaps(candidates: list[dict[str, Any]]) -> None:
    for cand in candidates:
        cand["overlaps"] = _overlaps(
            set(cand["member_entity_ids"]),
            [(o["id"], o["label"], set(o["member_entity_ids"])) for o in candidates if o["id"] != cand["id"]],
        )


def _overlaps(members: set[str], others: list[tuple[str, str, set[str]]]) -> list[dict[str, Any]]:
    result = []
    for other_id, other_label, other_members in sorted(others, key=lambda o: o[0]):
        shared = members & other_members
        if shared:
            result.append({"construct_id": other_id, "label": other_label, "shared_entity_ids": sorted(shared)})
    return result


def _generate(world: _World) -> list[dict[str, Any]]:
    built: list[dict[str, Any] | None] = []
    for label, members, rel_ids in _explicit_groups(world):
        built.append(
            _build(
                world,
                label=label,
                kind="group",
                description="",
                members=members,
                basis="explicit_relationships",
                method="deterministic",
                rel_ids=rel_ids,
                assertion_ids=set(),
                declared_evidence=set(),
            )
        )
    for label, members, assertion_ids in _assertion_groups(world):
        built.append(
            _build(
                world,
                label=label,
                kind="group",
                description="",
                members=members,
                basis="shared_assertion",
                method="deterministic",
                rel_ids=set(),
                assertion_ids=assertion_ids,
                declared_evidence=set(),
            )
        )
    for label, members, rel_ids in _co_occurrence_groups(world):
        built.append(
            _build(
                world,
                label=label,
                kind="group",
                description="",
                members=members,
                basis="co_occurrence",
                method="deterministic",
                rel_ids=rel_ids,
                assertion_ids=set(),
                declared_evidence=set(),
            )
        )
    for label, members, rel_ids, assertion_ids, mentioned in _term_groups(world):
        built.append(
            _build(
                world,
                label=label,
                kind="group",
                description="",
                members=members,
                basis="shared_label_term",
                method="deterministic",
                rel_ids=rel_ids,
                assertion_ids=assertion_ids,
                declared_evidence=mentioned,
            )
        )
    candidates = sorted((c for c in built if c is not None), key=_rank_key)
    seen: set[tuple[str, tuple[str, ...]]] = set()
    unique = []
    for cand in candidates:
        key = (cand["basis"], tuple(cand["member_entity_ids"]))
        if key in seen:
            continue
        seen.add(key)
        cand["description"] = _description(cand["basis"], [m["label"] for m in cand["members"]])
        unique.append(cand)
    _attach_overlaps(unique)
    return unique


def generate_construct_candidates(world_path: Path) -> list[dict[str, Any]]:
    """Deterministic Stage A candidates, best-supported first (explicit relationships outrank co-occurrence).

    Memberships may overlap. Every candidate cites existing relationship/assertion/evidence records.
    """
    return _generate(_load_world(world_path))


# --- model stage ------------------------------------------------------------------


def _str_list(name: str, value: Any) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{name} must be a list of strings")
    return [item.strip() for item in value if item.strip()]


def _validate_one(world: _World, raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("construct must be an object")
    label = raw.get("label")
    if not isinstance(label, str) or not normalize_text(label):
        raise ValueError("label must be a non-empty string")
    kind = raw.get("kind", "group")
    if kind not in CONSTRUCT_KINDS:
        raise ValueError(f"kind must be one of {list(CONSTRUCT_KINDS)}")
    description = raw.get("description", "")
    if not isinstance(description, str):
        raise ValueError("description must be a string")
    uncertainty = raw.get("uncertainty", "")
    if not isinstance(uncertainty, str):
        raise ValueError("uncertainty must be a string")
    alternatives = _str_list("alternatives", raw.get("alternatives"))
    caveats = _str_list("caveats", raw.get("caveats"))
    members_list = _str_list("member_entity_ids", raw.get("member_entity_ids"))
    members = set(members_list)
    if len(members) < MIN_MEMBERS:
        raise ValueError(f"need at least {MIN_MEMBERS} distinct member_entity_ids")
    unknown_members = sorted(members - set(world.entities))
    if unknown_members:
        raise ValueError(f"unknown entity ids: {unknown_members}")
    rel_ids = set(_str_list("supporting_relationship_ids", raw.get("supporting_relationship_ids")))
    assertion_ids = set(_str_list("supporting_assertion_ids", raw.get("supporting_assertion_ids")))
    evidence_ids = set(_str_list("supporting_evidence_ids", raw.get("supporting_evidence_ids")))
    if not (rel_ids or assertion_ids or evidence_ids):
        raise ValueError("construct must cite supporting relationship, assertion, or evidence ids")
    if sorted(rel_ids - set(world.relationships)):
        raise ValueError(f"unknown relationship ids: {sorted(rel_ids - set(world.relationships))}")
    if sorted(assertion_ids - set(world.assertions)):
        raise ValueError(f"unknown assertion ids: {sorted(assertion_ids - set(world.assertions))}")
    if sorted(evidence_ids - set(world.evidence)):
        raise ValueError(f"unknown evidence ids: {sorted(evidence_ids - set(world.evidence))}")
    unrelated = sorted(i for i in rel_ids if not _touches(world.relationships[i], members))
    if unrelated:
        raise ValueError(f"relationship ids do not involve any member: {unrelated}")
    unrelated = sorted(i for i in assertion_ids if world.assertions[i]["subject_entity_id"] not in members)
    if unrelated:
        raise ValueError(f"assertion ids do not concern any member: {unrelated}")
    pool_evidence = {e for r in world.relationships.values() if _touches(r, members) for e in world.evidence_of(r)}
    pool_evidence |= {
        e for a in world.assertions.values() if a["subject_entity_id"] in members for e in world.evidence_of(a)
    }
    unrelated = sorted(
        e for e in evidence_ids if e not in pool_evidence and not any(world.mentions(e, m) for m in members)
    )
    if unrelated:
        raise ValueError(f"evidence ids are not related to any member: {unrelated}")
    built = _build(
        world,
        label=label,
        kind=kind,
        description=description.strip(),
        members=members,
        basis="model",
        method="model",
        rel_ids=rel_ids,
        assertion_ids=assertion_ids,
        declared_evidence=evidence_ids,
        alternatives=alternatives,
        caveats=caveats,
    )
    if built is None:
        raise ValueError("fewer than two members are supported by existing evidence")
    if uncertainty.strip():
        built["uncertainty"] = uncertainty.strip()
    return built


def _validate_payload(world: _World, payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("constructs"), list):
        raise ValueError("model payload must be an object with a 'constructs' list")
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    for raw in payload["constructs"]:
        label = str(raw.get("label", "")) if isinstance(raw, dict) else ""
        try:
            accepted.append(_validate_one(world, raw))
        except ValueError as exc:
            rejected.append({"label": label, "reason": str(exc)})
    return accepted, rejected


def validate_model_constructs(world_path: Path, payload: Any) -> tuple[list[dict[str, Any]], list[dict[str, str]]]:
    """Schema-validate model output against the world. Returns ``(accepted constructs, rejected with reasons)``.

    Constructs naming unknown/unrelated entities, relationships, assertions or evidence are rejected whole.
    Members without supporting records are dropped (and listed in ``excluded_entity_ids``), never invented.
    Raises ValueError if the payload is not shaped ``{"constructs": [...]}``.
    """
    return _validate_payload(_load_world(world_path), payload)


def _model_prompt(world: _World, candidates: list[dict[str, Any]], existing: list[dict[str, Any]]) -> str:
    shown = candidates[:MODEL_CANDIDATE_LIMIT]
    entity_ids = {e for c in shown for e in c["member_entity_ids"]}
    candidate_view = []
    for cand in shown:
        candidate_view.append(
            {
                "candidate_id": cand["id"],
                "label": cand["label"],
                "basis": cand["basis"],
                "support_score": cand["support_score"],
                "members": [{"id": m["entity_id"], "label": m["label"]} for m in cand["members"][:MODEL_LIST_LIMIT]],
                "relationship_ids": cand["supporting_relationship_ids"][:MODEL_LIST_LIMIT],
                "assertion_ids": cand["supporting_assertion_ids"][:MODEL_LIST_LIMIT],
                "evidence": [
                    {"id": e, "excerpt": str(world.evidence[e].get("excerpt", ""))[:MODEL_EXCERPT_CHARS]}
                    for e in cand["supporting_evidence_ids"][:3]
                ],
            }
        )
    existing_view = [
        {"id": p["id"], "label": p["body"].get("label"), "members": p["body"].get("member_entity_ids", [])}
        for p in existing
        if entity_ids & set(p["body"].get("member_entity_ids", []))
    ][:MODEL_EXISTING_LIMIT]
    return (
        "You group entities of a knowledge 'world' into higher-level semantic constructs (a capability, system, "
        "concern, process, responsibility, ...). Memberships may overlap. Use ONLY entity, relationship, assertion "
        "and evidence ids that appear below; never invent ids. Every construct must cite supporting ids that "
        "involve its members. Prefer explicit relationships over co-occurrence. Do not repeat existing constructs "
        "unless membership should change.\n"
        'Return a JSON object: {"constructs": [{"label": str, "kind": one of '
        f"{list(CONSTRUCT_KINDS)}, "
        '"description": str, "member_entity_ids": [str], "supporting_relationship_ids": [str], '
        '"supporting_assertion_ids": [str], "supporting_evidence_ids": [str], "alternatives": [str], '
        '"caveats": [str] (reasons the grouping may be wrong), "uncertainty": str}]}\n\n'
        f"Candidates:\n{json.dumps(candidate_view, indent=2, sort_keys=True)}\n\n"
        f"Existing constructs:\n{json.dumps(existing_view, indent=2, sort_keys=True)}"
    )


# --- incremental proposals ---------------------------------------------------------


def _load_constructs(world_path: Path) -> list[dict[str, Any]]:
    constructs = []
    for path in sorted((world_path / "proposals").glob("*.json")):
        record = read_json(path)
        if record.get("proposal_type") == PROPOSAL_TYPE and isinstance(record.get("body"), dict):
            constructs.append(record)
    return constructs


def _members_of(proposal: dict[str, Any]) -> set[str]:
    members = proposal["body"].get("member_entity_ids", [])
    return {m for m in members if isinstance(m, str)} if isinstance(members, list) else set()


def _plan(
    candidate: dict[str, Any], existing: list[dict[str, Any]], current_ids: set[str]
) -> tuple[bool, list[dict[str, Any]]]:
    """Return ``(skip, proposals_to_supersede)`` for a candidate against existing construct proposals.

    A candidate only revises an older proposal when it is the same construct seen again: same label *and* same
    discovery basis (or a nested deterministic group of the same basis), and the older proposal is no longer
    generated (``current_ids``). A shared label alone never supersedes, so two different constructs that happen
    to share a label coexist instead of replacing each other run after run.
    """
    if any(old["id"] == candidate["id"] for old in existing):
        return True, []  # same id in any status (incl. rejected/superseded/decided): never re-propose or overwrite
    norm_label = normalize_text(candidate["label"])
    members = set(candidate["member_entity_ids"])
    supersede: list[dict[str, Any]] = []
    for old in existing:
        old_members = _members_of(old)
        similarity = _jaccard(old_members, members)
        same_label = normalize_text(str(old["body"].get("label", ""))) == norm_label
        same_basis = old["body"].get("basis") == candidate["basis"]
        if not same_label and same_basis and old_members == members:
            return True, []  # same grouping under another label
        if old["status"] == "superseded":
            continue
        if same_label and not same_basis:
            if similarity >= MINOR_CHANGE_JACCARD:
                return True, []  # essentially the same grouping found another way; keep what is on file
            continue  # different basis, different grouping: coexist, never supersede
        nested_revision = (
            candidate["discovery_method"] == "deterministic"
            and old["body"].get("discovery_method") == "deterministic"
            and same_basis
            and (old_members < members or members < old_members)
            and similarity >= REVISION_MIN_JACCARD
        )
        if not (same_label or nested_revision):
            continue
        if similarity >= MINOR_CHANGE_JACCARD:
            return True, []  # not a material change; keep what is already on file
        if old["id"] in current_ids:
            continue  # still generated alongside this candidate: a sibling, not a stale version
        if old["status"] in ACTIVE_PROPOSAL_STATUSES:
            supersede.append(old)  # callers only retire *proposed* ones now; accepted ones wait for acceptance
        # a rejected same-identity construct with materially different membership may be proposed afresh
    return False, supersede


def propose_constructs(
    world_path: Path,
    *,
    model: ModelConfig | None = None,
    max_constructs: int = 10,
) -> list[str]:
    """Write new ``semantic_construct`` proposals (never accepted here) and return their ids.

    Deterministic candidates are always considered; a model, when given, may add higher-level constructs after
    validation. Runs are incremental: duplicates and rejected constructs are skipped. A construct whose
    membership materially changed immediately supersedes the earlier *proposed* one, but an earlier *accepted*
    construct is only recorded in ``supersedes`` / ``supersedes_accepted``; it stays accepted until the
    replacement itself is accepted (see ``_on_accept``).
    """
    world = _load_world(world_path)
    existing = _load_constructs(world_path)
    candidates = _generate(world)

    model_constructs: list[dict[str, Any]] = []
    model_error: str | None = None
    if model is not None:
        active = [p for p in existing if p["status"] in ACTIVE_PROPOSAL_STATUSES]
        try:
            payload = complete_with_litellm(model, _model_prompt(world, candidates, active))
            model_constructs, _rejected = _validate_payload(world, payload)
        except Exception as exc:  # model is optional; fall back to deterministic candidates
            model_error = f"{type(exc).__name__}: {exc}"

    current_ids = {c["id"] for c in [*model_constructs, *candidates]}
    written: list[str] = []
    for candidate in [*model_constructs, *candidates]:
        if len(written) >= max_constructs:
            break
        path = world_path / "proposals" / f"{candidate['id']}.json"
        if path.exists():
            continue  # never overwrite a proposal file, whatever its status or decision
        skip, supersede = _plan(candidate, existing, current_ids)
        if skip:
            continue
        others = [
            (p["id"], str(p["body"]["label"]), _members_of(p))
            for p in existing
            if p["status"] in ACTIVE_PROPOSAL_STATUSES and p["id"] not in {s["id"] for s in supersede}
        ]
        body = {k: v for k, v in candidate.items() if k != "id"}
        body["overlaps"] = _overlaps(set(candidate["member_entity_ids"]), others)
        if model is not None and candidate["discovery_method"] == "model":
            body["model"] = {"model": model.model}
        if model_error and candidate["discovery_method"] == "deterministic":
            body["model_error"] = model_error
        if supersede:
            body["supersedes"] = sorted(s["id"] for s in supersede)
            pending_accepted = sorted(s["id"] for s in supersede if s["status"] == "accepted")
            if pending_accepted:
                body["supersedes_accepted"] = pending_accepted
        proposal: dict[str, Any] = {
            "id": candidate["id"],
            "kind": "Proposal",
            "contract_version": CONTRACT_VERSION,
            "created_at": utc_now(),
            "status": "proposed",
            "title": f"Construct: {candidate['label']}",
            "proposal_type": PROPOSAL_TYPE,
            "approach": "model_assisted" if candidate["discovery_method"] == "model" else "deterministic_candidates",
            "evidence_ids": list(candidate["supporting_evidence_ids"]),
            "body": body,
        }
        if candidate["discovery_method"] == "deterministic":
            score = candidate["support_score"]
            proposal["confidence"] = round(score / (score + 2), 2)
        write_json(path, proposal)
        now = utc_now()
        for old in supersede:
            if old["status"] != "proposed":
                continue  # an accepted construct is only retired when its replacement is accepted
            old["status"] = "superseded"
            old["updated_at"] = now
            old["superseded_by"] = candidate["id"]
            write_json(world_path / "proposals" / f"{old['id']}.json", old)
        existing.append(proposal)
        written.append(candidate["id"])
    return written


def list_constructs(world_path: Path, status: str | None = None) -> list[dict[str, Any]]:
    """Summaries of ``semantic_construct`` proposals, optionally filtered by status, sorted by id."""
    rows = []
    for proposal in _load_constructs(world_path):
        if status is not None and proposal.get("status") != status:
            continue
        body = proposal["body"]
        rows.append(
            {
                "id": proposal["id"],
                "label": body.get("label"),
                "kind": body.get("kind"),
                "status": proposal.get("status"),
                "basis": body.get("basis"),
                "discovery_method": body.get("discovery_method"),
                "member_count": len(_members_of(proposal)),
                "support_score": body.get("support_score"),
            }
        )
    return rows


def get_construct(world_path: Path, construct_id: str) -> dict[str, Any]:
    """Return one ``semantic_construct`` proposal. Raises FileNotFoundError if absent or not a construct."""
    if not construct_id or construct_id != Path(construct_id).name or construct_id in {".", ".."}:
        raise FileNotFoundError(f"construct not found: {construct_id}")
    path = world_path / "proposals" / f"{construct_id}.json"
    if path.is_file():
        record = read_json(path)
        if record.get("proposal_type") == PROPOSAL_TYPE:
            return record
    raise FileNotFoundError(f"construct not found: {construct_id}")


# --- acceptance ---------------------------------------------------------------------


def _record_ids(world_path: Path, folder: str) -> set[str]:
    return {path.stem for path in (world_path / folder).glob("*.json")}


def _on_accept(world_path: Path, proposal: dict[str, Any]) -> None:
    """Stamp acceptance on the body. Verifies cited records still exist; creates no records."""
    body = proposal.get("body")
    if not isinstance(body, dict):
        raise ValueError("construct body must be an object")
    if not isinstance(body.get("label"), str) or not body["label"].strip():
        raise ValueError("construct body needs a non-empty label")
    checks = (
        ("member_entity_ids", "entities", True),
        ("supporting_relationship_ids", "relationships", False),
        ("supporting_assertion_ids", "assertions", False),
        ("supporting_evidence_ids", "evidence", False),
    )
    for key, folder, required in checks:
        ids = body.get(key, [])
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise ValueError(f"{key} must be a list of strings")
        if required and not ids:
            raise ValueError(f"{key} must not be empty")
        missing = sorted(set(ids) - _record_ids(world_path, folder))
        if missing:
            raise ValueError(f"{key} references missing records: {missing}")
    evidence_ids = proposal.get("evidence_ids", [])
    if not isinstance(evidence_ids, list) or not all(isinstance(i, str) for i in evidence_ids):
        raise ValueError("evidence_ids must be a list of strings")
    if not body.get("supporting_evidence_ids") or not evidence_ids:
        raise ValueError("construct must cite at least one existing evidence id (evidence_ids and body evidence)")
    missing = sorted(set(evidence_ids) - _record_ids(world_path, "evidence"))
    if missing:
        raise ValueError(f"evidence_ids references missing records: {missing}")
    supersedes = body.get("supersedes", [])
    if not isinstance(supersedes, list) or not all(isinstance(i, str) for i in supersedes):
        raise ValueError("supersedes must be a list of strings")
    now = utc_now()
    body["acceptance"] = {
        "accepted_at": now,
        "proposal_id": proposal["id"],
        "note": "Accepted as an organizational interpretation; no entities, relationships, or assertions were created.",
    }
    _supersede_replaced(world_path, proposal["id"], supersedes, now)


def _supersede_replaced(world_path: Path, replacement_id: str, replaced_ids: list[str], now: str) -> None:
    """Retire accepted constructs that the newly accepted replacement supersedes."""
    for old_id in replaced_ids:
        if old_id == replacement_id or old_id != Path(old_id).name:
            continue
        path = world_path / "proposals" / f"{old_id}.json"
        if not path.is_file():
            continue
        old = read_json(path)
        if old.get("proposal_type") != PROPOSAL_TYPE or old.get("status") != "accepted":
            continue  # only accepted constructs wait for this; proposed ones were retired at proposal time
        old["status"] = "superseded"
        old["updated_at"] = now
        old["superseded_by"] = replacement_id
        write_json(path, old)


def register_construct_handler() -> None:
    register_acceptance_handler(PROPOSAL_TYPE, _on_accept)


register_construct_handler()
