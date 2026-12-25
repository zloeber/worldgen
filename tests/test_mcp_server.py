"""G4 MCP exposure: navigate operations as MCP tools."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from click.testing import CliRunner

from home_infra import build_home_infra_world
from worldgen.cli import main
from worldgen.mcp_server import WorldSession, build_server, serve


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


def _call(server, tool: str, args: dict) -> dict:
    result = asyncio.run(server.call_tool(tool, args))
    assert not result.is_error, result.content
    return json.loads(result.content[0].text)


def test_server_exposes_navigate_tools(world: Path) -> None:
    server = build_server(WorldSession(world))
    tools = asyncio.run(server.list_tools())
    names = {tool.name for tool in tools}
    assert names == {"bootstrap", "locate", "traverse", "focus", "compare", "reflect", "simulate"}


def test_locate_tool(world: Path) -> None:
    server = build_server(WorldSession(world))
    data = _call(server, "locate", {"query": "NAS", "limit": 3})
    assert data["operation"] == "locate"
    assert data["destination"]["resolution_method"] not in ("unresolved",)


def test_traverse_tool_package_mode(world: Path) -> None:
    server = build_server(WorldSession(world))
    data = _call(server, "traverse", {"start": "entity/e-nas", "depth": 2, "format": "package", "max_entities": 3})
    package = data["context_package"]
    assert package["record_type"] == "context_package"
    assert package["budget_used"]["entities"] <= 3
    assert package["world_slice"]["entities"]
    assert len(package["state_fingerprint"]) == 16


def test_traverse_tool_participant_filter(world: Path) -> None:
    from worldgen.utils import write_json

    write_json(
        world / "participants" / "p-zach.json",
        {
            "id": "p-zach",
            "kind": "Participant",
            "contract_version": "1.0.0",
            "created_at": "2026-12-22T00:00:00Z",
            "status": "active",
            "display_name": "Zach",
            "participant_kind": "human",
        },
    )
    write_json(
        world / "knowledge" / "k-zach-nas.json",
        {
            "id": "k-zach-nas",
            "kind": "Knowledge",
            "contract_version": "1.0.0",
            "created_at": "2026-12-22T00:00:00Z",
            "status": "active",
            "participant_id": "p-zach",
            "target_id": "e-nas",
            "edge_type": "knows",
            "via_evidence_ids": [],
            "contradicted_by": [],
        },
    )
    server = build_server(WorldSession(world))
    data = _call(server, "traverse", {"start": "entity/e-nas", "depth": 2, "participant": "p-zach"})
    assert data["participant"] == "p-zach"
    assert data["path"]


def test_focus_and_compare_tools(world: Path) -> None:
    server = build_server(WorldSession(world))
    focused = _call(server, "focus", {"context": "entity/e-nas", "target": "entity/e-nas"})
    assert focused["operation"] == "focus"
    compared = _call(server, "compare", {"left": "entity/e-nas", "right": "entity/e-router"})
    assert compared["operation"] == "compare"


def test_reflect_tool(world: Path) -> None:
    server = build_server(WorldSession(world))
    data = _call(server, "reflect", {"location": "entity/e-nas"})
    assert data["operation"] == "reflect"


def test_simulate_tool_creates_registry_branch(world: Path) -> None:
    server = build_server(WorldSession(world))
    data = _call(server, "simulate", {"context": "entity/e-nas", "scenario": "NAS disk fails during backup"})
    assert data["operation"] == "simulate"


def test_world_session_rejects_non_world(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        WorldSession(tmp_path / "nope")


def test_cli_mcp_command_registered() -> None:
    runner = CliRunner()
    result = runner.invoke(main, ["mcp", "--help"])
    assert result.exit_code == 0
    assert "stdio" in result.output


def test_serve_runs_stdio(world: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, str] = {}

    class FakeServer:
        def run(self, transport: str = "stdio", **kwargs) -> None:
            captured["transport"] = transport

    monkeypatch.setattr("worldgen.mcp_server.build_server", lambda session: FakeServer())
    serve(str(world), transport="stdio")
    assert captured["transport"] == "stdio"
