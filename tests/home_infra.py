"""Builder for the synthetic home-infrastructure World used in characterization/construct/context demos.

Compact data lives in ``tests/fixtures/home_infra_world/seed.json``; this module expands it into contract-valid
canonical records. No network, model, or ingest adapter is involved.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from worldgen.contracts import CONTRACT_VERSION
from worldgen.utils import write_json
from worldgen.world import init_world

FIXTURE_DIR = Path(__file__).parent / "fixtures" / "home_infra_world"
NOW = "2026-01-01T00:00:00Z"


def load_seed() -> dict[str, Any]:
    return json.loads((FIXTURE_DIR / "seed.json").read_text(encoding="utf-8"))


def load_answers() -> dict[str, Any]:
    return json.loads((FIXTURE_DIR / "answers.json").read_text(encoding="utf-8"))


def _base(record_id: str, kind: str, status: str) -> dict[str, Any]:
    return {"id": record_id, "kind": kind, "contract_version": CONTRACT_VERSION, "created_at": NOW, "status": status}


def build_home_infra_world(path: Path) -> Path:
    """Create a valid world at ``path`` populated with the fixture records (all at candidate/recorded status)."""
    seed = load_seed()
    world = init_world(path, name=seed["world"]["name"], description=seed["world"]["description"])
    for item in seed["sources"]:
        write_json(
            world / "sources" / "manifests" / f"{item['id']}.json",
            {
                **_base(item["id"], "Source", "ingested"),
                "source_type": item["source_type"],
                "display_name": item["display_name"],
                "origin": item["origin"],
                "content_hash": f"fixture-{item['id']}",
            },
        )
    for item in seed["entities"]:
        write_json(
            world / "entities" / f"{item['id']}.json",
            {
                **_base(item["id"], "Entity", "candidate"),
                "label": item["label"],
                "normalized_label": item["label"].lower(),
                "aliases": item.get("aliases", []),
                "source_ids": [s["id"] for s in seed["sources"]],
            },
        )
    for item in seed["observations"]:
        write_json(
            world / "observations" / f"{item['id']}.json",
            {
                **_base(item["id"], "Observation", "observed"),
                "source_id": item["source_id"],
                "source_reference": item["source_reference"],
                "content": item["content"],
                "observed_at": NOW,
            },
        )
    for item in seed["evidence"]:
        write_json(
            world / "evidence" / f"{item['id']}.json",
            {
                **_base(item["id"], "Evidence", "recorded"),
                "source_id": item["source_id"],
                "source_reference": f"obs:{item['observation_id']}",
                "excerpt": item["excerpt"],
                "observed_at": NOW,
                "observation_id": item["observation_id"],
            },
        )
    for item in seed["relationships"]:
        write_json(
            world / "relationships" / f"{item['id']}.json",
            {
                **_base(item["id"], "Relationship", "candidate"),
                "from_entity_id": item["from"],
                "to_entity_id": item["to"],
                "relationship_type": item["type"],
                "relationship_basis": item["basis"],
                "evidence_ids": item["evidence"],
            },
        )
    for item in seed["assertions"]:
        record = {
            **_base(item["id"], "Assertion", item.get("status", "candidate")),
            "subject_entity_id": item["subject"],
            "predicate": item["predicate"],
            "object_text": item["object"],
            "evidence_ids": item["evidence"],
            "interpretation_level": item.get("interpretation_level", "source_claim"),
            "source_id": item["source_id"],
        }
        for optional in ("confidence", "conflicts_with", "valid_until"):
            if optional in item:
                record[optional] = item[optional]
        write_json(world / "assertions" / f"{item['id']}.json", record)
    return world
