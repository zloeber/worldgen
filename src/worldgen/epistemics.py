"""Participant epistemics: who knows and believes what, separate from world truth.

Knowledge records are the overlay: a Participant ``knows`` or ``believes`` a
target record (typically an Entity or an Assertion). Belief never mutates world
truth — a ``believes`` edge with ``contradicted_by`` pointing at a world
assertion records disagreement without resolving it.

``known_subgraph`` derives the restricted traversal view for a participant:
the seeds they know about plus everything reachable from them through
relationship edges. Traversal restricted this way is how an agent playing a
character sees only what the character knows; secrets outside the set surface
as exclusions, not as data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .navigation.catalog import Catalog, load_catalog

INACTIVE_KNOWLEDGE_STATUSES = frozenset({"superseded", "rejected", "archived"})


def load_participants(catalog: Catalog) -> dict[str, dict[str, Any]]:
    return {pid: record for pid, record in catalog.of_kind("Participant").items() if record.get("status") != "archived"}


def knowledge_for(catalog: Catalog, participant_id: str) -> list[dict[str, Any]]:
    """Active knowledge records owned by a participant."""
    return [
        record
        for record in catalog.of_kind("Knowledge").values()
        if record.get("participant_id") == participant_id and record.get("status") not in INACTIVE_KNOWLEDGE_STATUSES
    ]


def known_target_ids(catalog: Catalog, participant_id: str) -> set[str]:
    """Ids a participant directly knows or believes about."""
    return {record["target_id"] for record in knowledge_for(catalog, participant_id)}


def known_subgraph(world_path: Path | Catalog, participant_id: str) -> dict[str, Any]:
    """Derive the participant's view of the world.

    Returns a dict with:
      - ``participant``: the Participant record (or None).
      - ``direct``: knowledge records (knows/believes) with their targets.
      - ``seeds``: target ids the participant directly knows.
      - ``reachable``: entity ids reachable from seeds via relationship edges
        (symmetric, both directions), including the seeds that are entities.
      - ``unknown_entities``: entity ids outside the view — what traversal
        should report as excluded for this participant.
    """
    catalog = world_path if isinstance(world_path, Catalog) else load_catalog(Path(world_path))
    participants = load_participants(catalog)
    participant = participants.get(participant_id)
    direct = knowledge_for(catalog, participant_id)
    seeds = {record["target_id"] for record in direct}

    entities = set(catalog.of_kind("Entity"))
    adjacency: dict[str, set[str]] = {}
    for record in catalog.of_kind("Relationship").values():
        if record.get("status") in {"superseded", "archived"}:
            continue
        start, end = record.get("from_entity_id"), record.get("to_entity_id")
        if start not in entities or end not in entities or start == end:
            continue
        adjacency.setdefault(start, set()).add(end)
        adjacency.setdefault(end, set()).add(start)

    reachable: set[str] = set()
    queue = [seed for seed in seeds if seed in entities]
    while queue:
        node = queue.pop()
        if node in reachable:
            continue
        reachable.add(node)
        queue.extend(adjacency.get(node, ()))

    return {
        "participant": participant,
        "direct": direct,
        "seeds": sorted(seeds),
        "reachable": sorted(reachable),
        "unknown_entities": sorted(entities - reachable),
    }
