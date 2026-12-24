"""Session-bootstrap consumption wiring: bootstrap(), navigate bootstrap CLI, MCP bootstrap tool."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from home_infra import build_home_infra_world
from worldgen.cli import main
from worldgen.contracts import validate_world
from worldgen.mcp_server import WorldSession, build_server
from worldgen.navigation import bootstrap
from worldgen.navigation.session import note_discovery, note_question, start_session
from worldgen.utils import read_json


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


def test_bootstrap_fresh_session_from_task(world: Path) -> None:
    report = bootstrap(world, task="restore the media library from backup")
    assert report["record_type"] == "worldgen_bootstrap"
    assert report["world_id"]
    assert report["session"]["task"] == "restore the media library from backup"
    # the task located the backup entity; the anchor package carries it
    assert report["anchor"]["address"] is not None
    package = report["context_package"]
    assert package["record_type"] == "context_package"
    assert package["world_slice"]["entities"]
    assert report["registry_revalidation"]["contexts"] == []
    assert report["suggested_actions"]
    assert validate_world(world) == []


def test_bootstrap_resumes_session_with_change_report(world: Path) -> None:
    from worldgen.navigation.session import checkpoint_session

    session = start_session(world, task="investigate backup", agent="zachs-assistant", start="entity/e-backup")
    sid = session["id"]
    # snapshot the world at session start so later edits read as changes
    checkpoint_session(world, sid)
    note_question(world, sid, "is the backup destination healthy?")
    note_discovery(world, sid, "backup job is failing", refs=["entity/e-backup"])

    # world changes while the session is dormant
    assertion_path = world / "assertions" / "a-backup-nightly.json"
    record = read_json(assertion_path)
    record["object_text"] = "backup failing: checksum mismatch on destination"
    assertion_path.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n")

    report = bootstrap(world, session_id=sid)
    assert report["session"]["id"] == sid
    assert report["session_changes"]["changed"], "the edited assertion must show up as changed"
    assert "is the backup destination healthy?" in report["outstanding_questions"]
    assert any(d["text"] == "backup job is failing" for d in report["discoveries"])
    assert report["context_package"]["world_slice"]["entities"]


def test_bootstrap_revalidation_flags_stale_registry(world: Path) -> None:
    from worldgen.context_registry import create_context, prepare_context

    record = create_context(world, name="stale ctx", entity_ids=["e-nas"])
    prepare_context(world, record["id"])
    report = bootstrap(world, task="restore media library", depth=1)
    revalidation = report["registry_revalidation"]
    assert revalidation["contexts"], "bootstrap probes registered contexts"
    assert revalidation["contexts"][0]["id"]
    # an unchanged world: nothing stale, nothing refreshed
    assert not revalidation["refreshed"]


def test_navigate_bootstrap_cli(world: Path) -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["navigate", "bootstrap", str(world), "--task", "restore backup"])
    assert result.exit_code == 0, result.output
    assert "bootstrap" in result.output.lower() or "world" in result.output.lower()
    result = runner.invoke(main, ["navigate", "bootstrap", str(world)])
    assert result.exit_code != 0


def test_mcp_bootstrap_tool(world: Path) -> None:
    server = build_server(WorldSession(world))
    tools = {tool.name for tool in asyncio.run(server.list_tools())}
    assert "bootstrap" in tools

    from worldgen.navigation import bootstrap

    report = bootstrap(world, task="restore the media library")
    assert report["record_type"] == "worldgen_bootstrap"
    assert report["context_package"]["world_slice"]["entities"]


def test_bootstrap_requires_session_or_task(world: Path) -> None:
    try:
        bootstrap(world)
    except ValueError as exc:
        assert "session" in str(exc)
    else:
        raise AssertionError("bootstrap without session_id or task must fail")
