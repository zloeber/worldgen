"""``worldgen mcp``: navigate operations exposed as MCP tools (G4).

A thin protocol wrapper over the deterministic navigation engine. Worldgen
stays "not an agent framework"; it just speaks MCP so any agent runtime
(Hermes, Cursor, storygen playtesters) gets the same bounded traversal the
CLI offers. Canonical records are only touched when a tool explicitly says so
(``focus`` with ``apply``); reads are pure.

Requires the ``mcp`` extra: ``uv sync --extra mcp``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .graph import open_graph
from .navigation import bootstrap, locate, traverse
from .navigation.catalog import load_catalog
from .navigation.engine import compare, focus, reflect, simulate


class WorldSession:
    """One opened World for the lifetime of an MCP server process."""

    def __init__(self, world_path: str | Path) -> None:
        self.world_path = Path(world_path)
        # Fails fast if the path is not a World; the catalog is rebuilt per call.
        load_catalog(self.world_path)

    def catalog(self):
        return load_catalog(self.world_path)


def build_server(session: WorldSession):
    """Construct the MCPServer with navigate tools bound to ``session``."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    server = MCPServer(
        name="worldgen-navigate",
        title="Worldgen Navigation",
        description=(
            "Deterministic navigation over a World Package: locate addresses, "
            "traverse relationships, focus scopes, compare contexts, and simulate "
            "hypothetical branches. Reads never modify canonical records."
        ),
        instructions=(
            "Every tool takes WAS/1-style addresses (entity/<id>, construct/<id>, "
            "story/<id>, ...) or record ids. Results are JSON documents with "
            "excluded/dropped accounting; nothing is dropped silently. "
            "traverse --format package yields a bounded context_package for prompts."
        ),
    )
    read_only = ToolAnnotations(readOnlyHint=True, openWorldHint=False)

    @server.tool(
        name="locate",
        description="Find the address for a query in the World. Returns the ranked destination, alternatives, and why they scored.",
        annotations=read_only,
    )
    def locate_tool(query: str, limit: int = 5) -> dict[str, Any]:
        return locate(session.world_path, query, limit=limit)

    @server.tool(
        name="traverse",
        description=(
            "Follow relationships from an address and return walked paths with per-step reasons. "
            "format='package' returns a bounded context_package document (anchor, world_slice, "
            "budget_used, exclusions, state_fingerprint) suitable for agent prompts. "
            "participant restricts the walk to a participant's known subgraph."
        ),
        annotations=read_only,
    )
    def traverse_tool(
        start: str,
        depth: int = 1,
        direction: str = "undirected",
        relationship_types: list[str] | None = None,
        include_co_occurrence: bool = False,
        backend: str = "filesystem",
        participant: str | None = None,
        format: str = "result",
        max_entities: int | None = None,
        max_assertions: int | None = None,
        limit: int = 30,
    ) -> dict[str, Any]:
        catalog = session.catalog()
        return traverse(
            session.world_path,
            start,
            depth=depth,
            relationship_types=relationship_types,
            include_co_occurrence=include_co_occurrence,
            direction=direction,
            catalog=catalog,
            graph=open_graph(session.world_path, catalog, backend=backend),
            participant=participant,
            max_entities=max_entities,
            max_assertions=max_assertions,
            format=format,
            limit=limit,
        )

    @server.tool(
        name="bootstrap",
        description=(
            "Session-bootstrap document for agent wake-up: resumes a session (folding its change report) or "
            "starts one from a task, then returns the session position, a bounded context package, outstanding "
            "questions and discoveries, registry staleness/expiry signals, and planned temporal actions. "
            "Provide session_id to resume, or task to start fresh."
        ),
        annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=False),
    )
    def bootstrap_tool(
        session_id: str | None = None,
        task: str | None = None,
        agent: str | None = None,
        depth: int = 1,
        max_entities: int | None = None,
        max_assertions: int | None = None,
    ) -> dict[str, Any]:
        if not session_id and not task:
            raise ValueError("provide session_id to resume or task to start a fresh session")
        return bootstrap(
            session.world_path,
            session_id=session_id,
            task=task,
            agent=agent,
            depth=depth,
            max_entities=max_entities,
            max_assertions=max_assertions,
        )

    @server.tool(
        name="focus",
        description=(
            "Narrow a context to records related to a target address. Returns kept and "
            "dropped records with reasons. apply=True compiles a new Context."
        ),
        annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=False),
    )
    def focus_tool(context: str, target: str, apply: bool = False) -> dict[str, Any]:
        return focus(session.world_path, context, target, apply=apply)

    @server.tool(
        name="compare",
        description="Compare two addresses or contexts: shared records, omissions, and declared conflicts. An omission is not a conflict.",
        annotations=read_only,
    )
    def compare_tool(left: str, right: str) -> dict[str, Any]:
        return compare(session.world_path, left, right)

    @server.tool(
        name="reflect",
        description="Recommendations for an address: support, conflicts, and next steps. Nothing is accepted or rewritten.",
        annotations=read_only,
    )
    def reflect_tool(location: str, depth: int = 2) -> dict[str, Any]:
        return reflect(session.world_path, location, depth=depth)

    @server.tool(
        name="simulate",
        description=(
            "Create a hypothetical registry branch for a context and scenario. "
            "Canonical records stay put; the branch lives in the Context Registry."
        ),
        annotations=ToolAnnotations(readOnlyHint=False, openWorldHint=False),
    )
    def simulate_tool(context: str, scenario: str, name: str | None = None) -> dict[str, Any]:
        return simulate(session.world_path, context, scenario, name=name)

    return server


def serve(world_path: str, transport: str = "stdio") -> None:
    """Build the server for ``world_path`` and run it."""
    session = WorldSession(world_path)
    server = build_server(session)
    server.run(transport=transport)
