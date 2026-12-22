from __future__ import annotations

import json
from pathlib import Path

from worldgen.contracts import validate_world
from worldgen.indexer import rebuild_index
from worldgen.utils import utc_now, write_json
from worldgen.world import init_world


def _make_world(tmp_path: Path) -> Path:
    world_path = tmp_path / "world"
    init_world(world_path, name="Story World", description="World with narrative records")
    return world_path


def _write_story(world_path: Path, story_id: str = "story-1") -> dict:
    story = {
        "id": story_id,
        "kind": "Story",
        "contract_version": "1.0.0",
        "created_at": utc_now(),
        "status": "accepted",
        "title": "The Salt Marsh",
        "premise": "A census worker arrives in a drowning village.",
        "themes": ["memory", "guilt"],
        "world_entity_ids": [],
        "target_format": "sugarcube-2",
        "start_passage_id": "passage-start",
    }
    write_json(world_path / "stories" / f"{story_id}.json", story)
    return story


def _write_passage(
    world_path: Path,
    passage_id: str,
    story_id: str = "story-1",
    **extra,
) -> dict:
    passage = {
        "id": passage_id,
        "kind": "Passage",
        "contract_version": "1.0.0",
        "created_at": utc_now(),
        "status": "accepted",
        "story_id": story_id,
        "title": f"Passage {passage_id}",
        "body_markdown": "Body text.",
        "is_start": passage_id == "passage-start",
        "choices": [],
        **extra,
    }
    write_json(world_path / "stories" / "passages" / f"{passage_id}.json", passage)
    return passage


def _write_playthrough(world_path: Path, playthrough_id: str, story_id: str = "story-1") -> dict:
    playthrough = {
        "id": playthrough_id,
        "kind": "Playthrough",
        "contract_version": "1.0.0",
        "created_at": utc_now(),
        "story_id": story_id,
        "personality": "completionist",
        "events": [
            {
                "passage_id": "passage-start",
                "choice_index": 0,
                "timestamp": utc_now(),
                "state_snapshot": {"flags": {}, "inventory": [], "relationships": {}},
                "rationale": {"strategy": "completionist", "summary": "picked unvisited passage"},
            }
        ],
        "final_flags": {},
        "final_inventory": [],
        "ending_id": None,
        "completed_at": None,
    }
    write_json(world_path / "stories" / "playthroughs" / f"{playthrough_id}.json", playthrough)
    return playthrough


def test_stories_dir_created_on_init(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    assert (world_path / "stories").exists()


def test_story_records_validate(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    _write_story(world_path)
    _write_passage(world_path, "passage-start")
    _write_playthrough(world_path, "pt-1")
    errors = validate_world(world_path)
    assert errors == [], [e.message for e in errors]


def test_passage_without_story_fails(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    _write_passage(world_path, "passage-start", story_id="story-missing")
    errors = validate_world(world_path)
    assert any("story-missing" in e.message for e in errors)


def test_playthrough_without_story_fails(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    _write_playthrough(world_path, "pt-1", story_id="story-missing")
    errors = validate_world(world_path)
    assert any("story-missing" in e.message for e in errors)


def test_passage_world_refs_must_resolve(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    _write_story(world_path)
    _write_passage(world_path, "passage-start", world_refs=["ent-ghost"])
    errors = validate_world(world_path)
    assert any("ent-ghost" in e.message for e in errors)


def test_passage_choice_world_refs_must_resolve(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    _write_story(world_path)
    _write_passage(
        world_path,
        "passage-start",
        choices=[{"text": "Go", "target": "passage-end", "world_refs": ["ent-phantom"]}],
    )
    errors = validate_world(world_path)
    assert any("ent-phantom" in e.message for e in errors)


def test_story_world_entity_ids_must_resolve(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    _write_story(world_path)
    story_path = world_path / "stories" / "story-1.json"
    story = json.loads(story_path.read_text(encoding="utf-8"))
    story["world_entity_ids"] = ["ent-nowhere"]
    write_json(story_path, story)
    errors = validate_world(world_path)
    assert any("ent-nowhere" in e.message for e in errors)


def test_passage_evidence_ids_must_resolve(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    _write_story(world_path)
    _write_passage(world_path, "passage-start", evidence_ids=["ev-ghost"])
    errors = validate_world(world_path)
    assert any("ev-ghost" in e.message for e in errors)


def test_story_records_indexed(tmp_path: Path) -> None:
    world_path = _make_world(tmp_path)
    _write_story(world_path)
    _write_passage(world_path, "passage-start")
    _write_playthrough(world_path, "pt-1")
    db_path = rebuild_index(world_path)
    import sqlite3

    conn = sqlite3.connect(db_path)
    kinds = {row[0] for row in conn.execute("SELECT DISTINCT kind FROM records")}
    assert {"Story", "Passage", "Playthrough"} <= kinds
    conn.close()


def test_world_without_stories_still_validates(tmp_path: Path) -> None:
    """stories/ is optional; empty dir must not break validation."""
    world_path = _make_world(tmp_path)
    errors = validate_world(world_path)
    assert errors == [], [e.message for e in errors]
