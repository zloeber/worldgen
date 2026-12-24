"""World Navigation and Addressing.

Navigation reads canonical World records and writes only operational session files
under ``navigation/``. It does not copy entities, assertions, or evidence into a
second knowledge graph.
"""

from .address import AddressError, describe, format_address, parse_address, resolve_address
from .demo import run_scenario
from .engine import compare, expand, focus, locate, materialize_context, reflect, simulate, traverse
from .session import (
    bootstrap,
    branch_session,
    checkpoint_session,
    complete_session,
    inspect_session,
    link_context,
    note_discovery,
    note_question,
    remember,
    resume_session,
    retire_session,
    session_changes,
    start_session,
)

__all__ = [
    "AddressError",
    "bootstrap",
    "branch_session",
    "checkpoint_session",
    "compare",
    "complete_session",
    "describe",
    "expand",
    "focus",
    "format_address",
    "inspect_session",
    "link_context",
    "locate",
    "materialize_context",
    "note_discovery",
    "note_question",
    "parse_address",
    "reflect",
    "remember",
    "resolve_address",
    "resume_session",
    "retire_session",
    "run_scenario",
    "session_changes",
    "simulate",
    "start_session",
    "traverse",
]
