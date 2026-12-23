#!/usr/bin/env python3
"""Build The Last Observatory world package — the G5 proof-of-concept world.

Mirrors storygen's build_salt_marsh_world.py pattern: self-contained, no ingest
adapters, deterministic. Creates:

- worldgen world via init_world
- 1 source (the observatory logbook, as fiction source material)
- 15 entities: 5 locations, 4 characters, 1 catastrophic event, 5 artifacts/concepts
  (data core, tunnel cache, first keeper, dome foundation, signal)
- relationships wiring cast to places to the event
- 14 assertions: public facts, the two conflicting staff accounts (Ward vs Petrova),
  and the five secrets as ``accepted`` assertions with ``interpretation_level: inference``
  (the epistemic seam: they are canonical records, but only surface for participants
  whose knowledge overlay reaches their subject entity):
    * what failed (the array didn't fail — it was aimed)
    * who knew (the night director knew days ahead)
    * what was moved (the data core was moved off-site before the flood)
    * what was buried (the first keeper is buried under the dome foundation)
    * what the signal is (a response, not a broadcast)
- 3 Participants with divergent knowledge overlays:
    * p-human-player (human): knows the town, knows the staff, knows nothing secret
    * p-agent-goal (agent, goal-oriented): starts knowing the event + staff accounts
    * p-agent-free (agent, self-directed): starts knowing almost nothing but the town
- 1 Story record + ~30 passages in worldgen-native flat layout

Run standalone: uv run python scripts/build_observatory_world.py [world-path]
Import: from build_observatory_world import build_world
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from worldgen.contracts import CONTRACT_VERSION, validate_world
from worldgen.indexer import rebuild_index
from worldgen.utils import write_json
from worldgen.world import init_world

NOW = "2026-12-20T00:00:00Z"
STORY_ID = "last-observatory"

# --- Entities ---------------------------------------------------------------

ENTITIES: list[dict[str, Any]] = [
    # Locations
    {
        "id": "e-observatory",
        "label": "The Last Observatory",
        "aliases": ["the observatory", "the dome"],
        "desc": "A mountaintop observatory above the flooded valley. The dome still turns; the staff left mid-shift.",
    },
    {
        "id": "e-array-field",
        "label": "The Array Field",
        "aliases": ["the array", "the dishes"],
        "desc": "Forty-one radio dishes across the north slope. Three of them are still tracking something.",
    },
    {
        "id": "e-flood-tunnel",
        "label": "The Flood Tunnel",
        "aliases": ["the tunnel", "the drainage adit"],
        "desc": "A drainage adit from the valley floor to beneath the dome. It ran dry in October. It ran black in November.",
    },
    {
        "id": "e-radio-mast",
        "label": "The Radio Mast",
        "aliases": ["the mast", "the transmitter"],
        "desc": "The broadcast mast. Still transmitting on a frequency nobody licensed after the flood.",
    },
    {
        "id": "e-keepers-quarters",
        "label": "The Keeper's Quarters",
        "aliases": ["the quarters", "the keepers house"],
        "desc": "The staff house below the dome. Four rooms, three beds made, one door bolted from the inside.",
    },
    # Characters
    {
        "id": "e-night-director",
        "label": "Dr. Ilse Marchetti",
        "aliases": ["the director", "Ilse", "Dr. Marchetti"],
        "desc": "The night director. Missing since the night of the flood. Her office door is bolted from the inside.",
    },
    {
        "id": "e-ward",
        "label": "Ward",
        "aliases": ["Ward Ellery", "the engineer"],
        "desc": "Systems engineer. Says the array failed on its own. Keeps re-cabling the same dish.",
    },
    {
        "id": "e-petrova",
        "label": "Petrova",
        "aliases": ["Nadia Petrova", "the observer"],
        "desc": "Night observer. Says the array was aimed, not failed. Keeps a paper logbook the systems don't.",
    },
    {
        "id": "e-halloran",
        "label": "Halloran",
        "aliases": ["the surveyor", "Tom Halloran"],
        "desc": "A land surveyor who arrived the week before the flood with a private motive and a theodolite.",
    },
    # Event + artifacts
    {
        "id": "e-the-flood",
        "label": "The Flood",
        "aliases": ["the flood", "the November flood"],
        "desc": "The night the valley flooded. The observatory kept operating. The staff kept not talking about it.",
    },
    {
        "id": "e-data-core",
        "label": "The Data Core",
        "aliases": ["the core", "the archive drive"],
        "desc": "The observatory's archive. Thirty years of sky. It was moved off the mountain before the water arrived.",
    },
    {
        "id": "e-tunnel-cache",
        "label": "The Tunnel Cache",
        "aliases": ["the cache", "Halloran's cache"],
        "desc": "A survey cache under the dome apron. Halloran's people stored what the water would not reach.",
    },
    {
        "id": "e-first-keeper",
        "label": "The First Keeper",
        "aliases": ["the first keeper", "Elias Voss"],
        "desc": "The observatory's builder, dead forty years. The dome was poured over his concrete foundation.",
    },
    {
        "id": "e-dome-foundation",
        "label": "The Dome Foundation",
        "aliases": ["the foundation", "the concrete"],
        "desc": "The foundation slab. Poured in 1986 over a grave. It holds a load better that way.",
    },
    {
        "id": "e-the-signal",
        "label": "The Signal",
        "aliases": ["the transmission", "what the mast says"],
        "desc": "What the mast has been transmitting since the flood. Not a distress call. Not random.",
    },
]

RELATIONSHIPS: list[dict[str, Any]] = [
    # Cast to places (the public graph)
    {
        "id": "r-marchetti-observatory",
        "from": "e-night-director",
        "to": "e-observatory",
        "type": "works_at",
        "basis": "explicit",
        "evidence": ["ev-logbook"],
    },
    {
        "id": "r-ward-array",
        "from": "e-ward",
        "to": "e-array-field",
        "type": "maintains",
        "basis": "explicit",
        "evidence": ["ev-ward-statement"],
    },
    {
        "id": "r-petrova-array",
        "from": "e-petrova",
        "to": "e-array-field",
        "type": "observes",
        "basis": "explicit",
        "evidence": ["ev-petrova-statement"],
    },
    # Halloran the surveyor: isolated from the public graph. His only structural
    # link is to the tunnel cache (island A) — he built it. The free agent starts
    # with him and reaches island A immediately; everyone else discovers the cache
    # via ev-tunnel-scratches / ev-survey-log (evidence seeds the data core through
    # the assertions that cite it).
    {
        "id": "r-halloran-cache",
        "from": "e-halloran",
        "to": "e-tunnel-cache",
        "type": "built",
        "basis": "explicit",
        "evidence": ["ev-survey-log"],
    },
    {
        "id": "r-ward-quarters",
        "from": "e-ward",
        "to": "e-keepers-quarters",
        "type": "lives_at",
        "basis": "explicit",
        "evidence": ["ev-logbook"],
    },
    {
        "id": "r-petrova-quarters",
        "from": "e-petrova",
        "to": "e-keepers-quarters",
        "type": "lives_at",
        "basis": "explicit",
        "evidence": ["ev-logbook"],
    },
    # Places to event
    {
        "id": "r-flood-observatory",
        "from": "e-the-flood",
        "to": "e-observatory",
        "type": "affected",
        "basis": "explicit",
        "evidence": ["ev-logbook"],
    },
    {
        "id": "r-flood-tunnel",
        "from": "e-the-flood",
        "to": "e-flood-tunnel",
        "type": "created",
        "basis": "inferred",
        "evidence": ["ev-tunnel-silt"],
    },
    {
        "id": "r-flood-mast",
        "from": "e-the-flood",
        "to": "e-radio-mast",
        "type": "affected",
        "basis": "explicit",
        "evidence": ["ev-mast-log"],
    },
    # Secret cluster 1: the data core + the tunnel cache (fully disconnected island;
    # discovery = locating ev-tunnel-scratches/ev-survey-log or seeding the core)
    {
        "id": "r-core-cache",
        "from": "e-data-core",
        "to": "e-tunnel-cache",
        "type": "stored_at",
        "basis": "explicit",
        "evidence": ["ev-survey-log"],
    },
    # Secret cluster 2: the first keeper + the foundation (disconnected island)
    {
        "id": "r-first-keeper-foundation",
        "from": "e-first-keeper",
        "to": "e-dome-foundation",
        "type": "buried_under",
        "basis": "explicit",
        "evidence": ["ev-foundation-plaque"],
    },
    # Secret cluster 3: the signal (gated island). The mast carries it, but the
    # mast itself is public — the gate is the *relationship* to the signal, which
    # only exists once a participant knows the signal exists (via the director's
    # order evidence or Petrova's log).
    {
        "id": "r-signal-mast",
        "from": "e-the-signal",
        "to": "e-radio-mast",
        "type": "carried_by",
        "basis": "explicit",
        "evidence": ["ev-mast-log"],
    },
    {
        "id": "r-marchetti-signal",
        "from": "e-night-director",
        "to": "e-the-signal",
        "type": "authorized",
        "basis": "explicit",
        "evidence": ["ev-director-order"],
    },
    # Public interpersonal
    {
        "id": "r-marchetti-ward",
        "from": "e-night-director",
        "to": "e-ward",
        "type": "supervises",
        "basis": "explicit",
        "evidence": ["ev-logbook"],
    },
    {
        "id": "r-marchetti-petrova",
        "from": "e-night-director",
        "to": "e-petrova",
        "type": "supervises",
        "basis": "explicit",
        "evidence": ["ev-logbook"],
    },
    {
        "id": "r-ward-petrova",
        "from": "e-ward",
        "to": "e-petrova",
        "type": "disagrees_with",
        "basis": "explicit",
        "evidence": ["ev-ward-statement", "ev-petrova-statement"],
    },
]

ASSERTIONS: list[dict[str, Any]] = [
    # Public facts (subjects in the public component; every participant with a
    # public seed reaches these)
    {
        "id": "a-flood-night",
        "subject": "e-the-flood",
        "predicate": "occurred_on",
        "object": "the night of November 14th",
        "status": "accepted",
        "level": "source_claim",
        "evidence": ["ev-logbook"],
        "confidence": 0.95,
    },
    {
        "id": "a-marchetti-missing",
        "subject": "e-night-director",
        "predicate": "status",
        "object": "missing since the night of the flood",
        "status": "accepted",
        "level": "source_claim",
        "evidence": ["ev-logbook"],
        "confidence": 0.9,
    },
    {
        "id": "a-ward-failure",
        "subject": "e-ward",
        "predicate": "claims",
        "object": "the array failed on its own; the flood cut power and the dishes desynced",
        "status": "accepted",
        "level": "source_claim",
        "evidence": ["ev-ward-statement"],
        "confidence": 0.8,
    },
    {
        "id": "a-petrova-aimed",
        "subject": "e-petrova",
        "predicate": "claims",
        "object": "the array was aimed, not failed; Marchetti pointed it before the flood",
        "status": "accepted",
        "level": "source_claim",
        "evidence": ["ev-petrova-statement"],
        "confidence": 0.8,
    },
    {
        "id": "a-mast-transmitting",
        "subject": "e-radio-mast",
        "predicate": "status",
        "object": "still transmitting on an unlicensed frequency",
        "status": "accepted",
        "level": "source_claim",
        "evidence": ["ev-mast-log"],
        "confidence": 0.95,
    },
    # Secret 1: what failed — subject e-the-signal (gated island; discovery = finding the signal)
    {
        "id": "a-secret-aimed",
        "subject": "e-the-signal",
        "predicate": "truth",
        "object": "the array was deliberately re-aimed 31 hours before the flood, at what the signal answers; Ward's desync story is a cover",
        "status": "accepted",
        "level": "inference",
        "evidence": ["ev-director-order", "ev-petrova-statement"],
        "confidence": 0.85,
    },
    # Secret 2: who knew — also gated on the signal island
    {
        "id": "a-secret-known",
        "subject": "e-the-signal",
        "predicate": "truth",
        "object": "Marchetti knew the flood was coming days ahead and stayed to finish the transmission; the re-aim order is in her hand",
        "status": "accepted",
        "level": "inference",
        "evidence": ["ev-director-order", "ev-logbook"],
        "confidence": 0.8,
    },
    # Secret 3: what was moved — subject e-data-core (gated island A)
    {
        "id": "a-secret-moved",
        "subject": "e-data-core",
        "predicate": "truth",
        "object": "the data core was moved through the flood tunnel to Halloran's survey cache two days before the flood",
        "status": "accepted",
        "level": "inference",
        "evidence": ["ev-tunnel-scratches", "ev-survey-log"],
        "confidence": 0.9,
    },
    # Secret 4: what was buried — subject e-first-keeper (gated island B)
    {
        "id": "a-secret-buried",
        "subject": "e-first-keeper",
        "predicate": "truth",
        "object": "Elias Voss is buried under the dome's concrete foundation; the observatory was built over him",
        "status": "accepted",
        "level": "inference",
        "evidence": ["ev-foundation-plaque"],
        "confidence": 0.95,
    },
    # Secret 5: what the signal is — gated island C
    {
        "id": "a-signal-nature",
        "subject": "e-the-signal",
        "predicate": "truth",
        "object": "the mast's transmission is a response, not a broadcast; it answers something the array found",
        "status": "accepted",
        "level": "inference",
        "evidence": ["ev-mast-log", "ev-director-order"],
        "confidence": 0.7,
    },
    # Conflicting accounts (both accepted; the conflict IS the mechanic)
    {
        "id": "a-conflict-failure",
        "subject": "e-the-flood",
        "predicate": "cause_of_array_loss",
        "object": "power loss and desync (Ward's account)",
        "status": "conflicting",
        "level": "source_claim",
        "evidence": ["ev-ward-statement"],
        "confidence": 0.6,
    },
    {
        "id": "a-conflict-aim",
        "subject": "e-the-flood",
        "predicate": "cause_of_array_loss",
        "object": "deliberate re-aim by Marchetti (Petrova's account)",
        "status": "conflicting",
        "level": "source_claim",
        "evidence": ["ev-petrova-statement"],
        "confidence": 0.6,
    },
]

EVIDENCE: list[dict[str, Any]] = [
    {
        "id": "ev-logbook",
        "excerpt": "Logbook, night of Nov 14: 'Director stayed. Told us to keep the dome turning. Said the water was not the point.'",
    },
    {
        "id": "ev-ward-statement",
        "excerpt": "Ward, interview: 'Power died at 03:12. Dishes desynced. That's all it was. All it could be.'",
    },
    {
        "id": "ev-petrova-statement",
        "excerpt": "Petrova, paper log: 'She aimed it Tuesday. Thirty-one hours before the water. Nobody aims a dead array at an empty sky.'",
    },
    {
        "id": "ev-mast-log",
        "excerpt": "Mast transmitter log: signal present every night since Nov 15. Frequency unlicensed since Oct 3. Pattern: 41 pulses, repeat.",
    },
    {
        "id": "ev-director-order",
        "excerpt": "Marchetti's handwritten order, found in the dome control room: 'Re-aim dishes 7, 12, 19, 23, 31, 33, 37, 41. Hold until answered.'",
    },
    {
        "id": "ev-tunnel-scratches",
        "excerpt": "Flood tunnel wall: drag scratches at core-cart height, running inward. Two days of them, dated by silt lines.",
    },
    {
        "id": "ev-survey-log",
        "excerpt": "Halloran's survey log: 'Cache site confirmed under the dome apron. Voss's boy knew where his people kept things. Concrete pours over a grave hold a load better.'",
    },
    {
        "id": "ev-tunnel-silt",
        "excerpt": "Tunnel silt analysis: black organic layer above the October dry line. The tunnel ran with valley water in November.",
    },
    {
        "id": "ev-foundation-plaque",
        "excerpt": "Foundation plaque, poured over: 'ELIAS VOSS, FIRST KEEPER, 1911-1986. THE DOME TURNS BECAUSE HE WOUND IT.'",
    },
]

OBSERVATIONS: list[dict[str, Any]] = [
    {
        "id": "obs-logbook",
        "source_reference": "src-observatory-logbook:p.1",
        "content": "The observatory logbook covers September through November. The last entry is the night of the flood.",
    },
    {
        "id": "obs-ward",
        "source_reference": "src-observatory-logbook:p.14",
        "content": "Ward Ellery's maintenance log shows the array desynced at 03:12 on the night of the flood and never recovered.",
    },
    {
        "id": "obs-petrova",
        "source_reference": "src-observatory-logbook:p.22",
        "content": "Petrova's paper log records a re-aim order signed by the director, dated two days before the flood.",
    },
    {
        "id": "obs-mast",
        "source_reference": "src-observatory-logbook:p.31",
        "content": "The mast has transmitted every night since the flood on a frequency the licensing board dropped in October.",
    },
]

SOURCES = [
    {
        "id": "src-observatory-logbook",
        "source_type": "markdown",
        "display_name": "The Observatory Logbook",
        "origin": "fiction: the last observatory, compiled from staff accounts",
        "content_hash": "observatory-logbook-v1",
    },
]

# --- Participants with divergent knowledge overlays -------------------------

PARTICIPANTS = [
    {
        "id": "p-human-player",
        "display_name": "The Visitor",
        "participant_kind": "human",
        "notes": "A human player arriving at the observatory by road. Knows the whole public graph: "
        "the staff, the places, the flood, and Halloran. Knows no secrets.",
    },
    {
        "id": "p-agent-goal",
        "display_name": "Agent Goal-Oriented",
        "participant_kind": "agent",
        "notes": "Agent run 1: 'find out what happened, fastest'. Starts knowing the event, the staff, "
        "the array and the mast — but not Halloran, and not the secret islands.",
    },
    {
        "id": "p-agent-free",
        "display_name": "Agent Self-Directed",
        "participant_kind": "agent",
        "notes": "Agent run 2: free exploration with goal records. Starts knowing only Halloran "
        "(the surveyor). Everything else must be discovered.",
    },
]

# Knowledge overlay: (knowledge_id, participant, target, edge_type, contradicted_by)
KNOWLEDGE = [
    # Human player: the full public graph (9-entity component) + Halloran.
    ("k-hq-observatory", "p-human-player", "e-observatory", "knows", None),
    ("k-hq-quarters", "p-human-player", "e-keepers-quarters", "knows", None),
    ("k-hq-array", "p-human-player", "e-array-field", "knows", None),
    ("k-hq-mast", "p-human-player", "e-radio-mast", "knows", None),
    ("k-hq-tunnel", "p-human-player", "e-flood-tunnel", "knows", None),
    ("k-hq-marchetti", "p-human-player", "e-night-director", "knows", None),
    ("k-hq-ward", "p-human-player", "e-ward", "knows", None),
    ("k-hq-petrova", "p-human-player", "e-petrova", "knows", None),
    ("k-hq-flood", "p-human-player", "e-the-flood", "knows", None),
    ("k-hq-halloran", "p-human-player", "e-halloran", "knows", None),
    # Goal agent: the event, the staff, the array, the mast. No Halloran, no islands.
    ("k-goal-flood", "p-agent-goal", "e-the-flood", "knows", None),
    ("k-goal-marchetti", "p-agent-goal", "e-night-director", "knows", None),
    ("k-goal-ward", "p-agent-goal", "e-ward", "knows", None),
    ("k-goal-petrova", "p-agent-goal", "e-petrova", "knows", None),
    ("k-goal-array", "p-agent-goal", "e-array-field", "knows", None),
    ("k-goal-mast", "p-agent-goal", "e-radio-mast", "knows", None),
    # Free agent: Halloran only. Discovery is the whole game.
    ("k-free-halloran", "p-agent-free", "e-halloran", "knows", None),
]

# Belief mechanics: the goal agent has already taken sides with both staff accounts.
# Each belief is contradicted by the other account's assertion — disagreement is
# recorded, never resolved. A participant's accepted theory changes world truth
# only through human review (a Proposal), never by traversal.
BELIEF_CONFLICTS = [
    ("k-belief-petrova-aimed", "p-agent-goal", "e-petrova", "believes", "a-conflict-failure"),
    ("k-belief-ward-failed", "p-agent-goal", "e-ward", "believes", "a-conflict-aim"),
]


def _base(record_id: str, kind: str, status: str) -> dict[str, Any]:
    return {"id": record_id, "kind": kind, "contract_version": CONTRACT_VERSION, "created_at": NOW, "status": status}


def build_world(path: Path) -> Path:
    world = init_world(
        path,
        name="The Last Observatory",
        description="A mountaintop observatory above a flooded valley. G5 proof-of-concept world: "
        "perspective, asymmetric knowledge, and agent participation.",
    )
    src_ids = [s["id"] for s in SOURCES]

    for item in SOURCES:
        write_json(
            world / "sources" / "manifests" / f"{item['id']}.json",
            {
                **_base(item["id"], "Source", "ingested"),
                "source_type": item["source_type"],
                "display_name": item["display_name"],
                "origin": item["origin"],
                "content_hash": item["content_hash"],
            },
        )

    for item in ENTITIES:
        write_json(
            world / "entities" / f"{item['id']}.json",
            {
                **_base(item["id"], "Entity", "accepted"),
                "label": item["label"],
                "normalized_label": item["label"].lower(),
                "aliases": item["aliases"],
                "source_ids": src_ids,
                "description": item["desc"],
            },
        )

    for item in OBSERVATIONS:
        write_json(
            world / "observations" / f"{item['id']}.json",
            {
                **_base(item["id"], "Observation", "observed"),
                "source_id": "src-observatory-logbook",
                "source_reference": item["source_reference"],
                "content": item["content"],
                "observed_at": NOW,
            },
        )

    for item in EVIDENCE:
        write_json(
            world / "evidence" / f"{item['id']}.json",
            {
                **_base(item["id"], "Evidence", "recorded"),
                "source_id": "src-observatory-logbook",
                "source_reference": "src-observatory-logbook",
                "excerpt": item["excerpt"],
                "observed_at": NOW,
            },
        )

    for item in RELATIONSHIPS:
        write_json(
            world / "relationships" / f"{item['id']}.json",
            {
                **_base(item["id"], "Relationship", "accepted"),
                "from_entity_id": item["from"],
                "to_entity_id": item["to"],
                "relationship_type": item["type"],
                "relationship_basis": item["basis"],
                "evidence_ids": item["evidence"],
            },
        )

    for item in ASSERTIONS:
        record = {
            **_base(item["id"], "Assertion", item["status"]),
            "subject_entity_id": item["subject"],
            "predicate": item["predicate"],
            "object_text": item["object"],
            "evidence_ids": item["evidence"],
            "interpretation_level": item["level"],
            "confidence": item.get("confidence"),
            "source_id": "src-observatory-logbook",
        }
        write_json(world / "assertions" / f"{item['id']}.json", record)

    for item in PARTICIPANTS:
        write_json(
            world / "participants" / f"{item['id']}.json",
            {
                **_base(item["id"], "Participant", "active"),
                "display_name": item["display_name"],
                "participant_kind": item["participant_kind"],
                "notes": item["notes"],
            },
        )

    for kid, pid, target, edge_type, contradicted in KNOWLEDGE:
        record = {
            **_base(kid, "Knowledge", "active"),
            "participant_id": pid,
            "edge_type": edge_type,
            "target_id": target,
        }
        if contradicted:
            record["contradicted_by"] = [contradicted]
        write_json(world / "knowledge" / f"{kid}.json", record)

    for kid, pid, target, edge_type, contradicted in BELIEF_CONFLICTS:
        write_json(
            world / "knowledge" / f"{kid}.json",
            {
                **_base(kid, "Knowledge", "active"),
                "participant_id": pid,
                "edge_type": edge_type,
                "target_id": target,
                "contradicted_by": [contradicted],
            },
        )

    # Story record (worldgen-native flat layout: stories/<story-id>.json)
    write_json(
        world / "stories" / f"{STORY_ID}.json",
        {
            **_base(STORY_ID, "Story", "accepted"),
            "title": "The Last Observatory",
            "premise": "You arrive at a mountaintop observatory the week after the valley flooded. "
            "The staff stayed. The director vanished. The mast still transmits. "
            "Four secrets are buried in the dome, the array, the tunnel, and the foundation.",
            "themes": ["asymmetric knowledge", "investigation", "buried things"],
            "world_entity_ids": [e["id"] for e in ENTITIES],
            "start_passage_id": "p-arrival",
            "target_format": "sugarcube-2",
        },
    )

    errors = validate_world(world)
    if errors:
        for err in errors:
            print(f"VALIDATION ERROR: {err.path}: {err.message}", file=sys.stderr)
        raise SystemExit(1)

    rebuild_index(world)
    return world


if __name__ == "__main__":
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("/tmp/observatory-world")
    if target.exists():
        import shutil

        shutil.rmtree(target)
    built = build_world(target)
    print(f"Built observatory world at {built}")
    print(f"  entities: {len(ENTITIES)}, relationships: {len(RELATIONSHIPS)}, assertions: {len(ASSERTIONS)}")
    print(f"  participants: {len(PARTICIPANTS)}, knowledge records: {len(KNOWLEDGE) + len(BELIEF_CONFLICTS)}")
