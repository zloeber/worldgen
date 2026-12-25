"""``worldgen navigate`` command group."""

from __future__ import annotations

import json
from pathlib import Path

import click

from ..engagement import engagement_report
from ..goals import create_goal, list_goals, revise_goal, set_goal_status
from ..graph import open_graph
from ..models import complete_with_litellm, resolve_model_config
from .address import AddressError, describe, resolve_address
from .catalog import load_catalog
from .demo import narrative, run_scenario
from .engine import compare, expand, focus, locate, reflect, simulate, traverse
from .session import (
    bootstrap,
    checkpoint_session,
    complete_session,
    inspect_session,
    resume_session,
    retire_session,
    start_session,
)


def _echo(payload: dict, as_json: bool, *, human: str | None = None) -> None:
    if as_json or human is None:
        click.echo(json.dumps(payload, indent=2, sort_keys=True))
        return
    click.echo(human)


def _completer(model: str | None, api_base: str | None):
    config = resolve_model_config(model, api_base)
    if config is None:
        return None

    def complete(prompt: str) -> dict:
        return complete_with_litellm(config, prompt)

    return complete


def _fail(exc: Exception) -> None:
    raise click.ClickException(str(exc)) from exc
    raise click.ClickException(str(exc)) from exc


def _unresolved(payload: dict) -> bool:
    method = (payload.get("destination") or payload).get("resolution_method")
    return method in {"ambiguous", "unresolved", "cross_world"}


@click.group("navigate")
def navigate_group() -> None:
    """Address and navigate a World without copying its knowledge."""


@navigate_group.command("resolve")
@click.argument("path")
@click.argument("address")
@click.option("--current", default=None, help="Current location used for relative addresses.")
@click.option("--json", "as_json", is_flag=True, help="Print the resolution JSON.")
def navigate_resolve(path: str, address: str, current: str | None, as_json: bool) -> None:
    """Resolve an address. Exits 2 when the address is ambiguous or unresolved."""
    try:
        resolved = resolve_address(Path(path), address, current=current)
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    _echo(resolved, as_json, human=describe(resolved))
    if _unresolved(resolved):
        raise SystemExit(2)


@navigate_group.command("describe")
@click.argument("path")
@click.argument("address")
@click.option("--json", "as_json", is_flag=True)
def navigate_describe(path: str, address: str, as_json: bool) -> None:
    """Explain an address in human language, with JSON available."""
    try:
        resolved = resolve_address(Path(path), address)
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    _echo(resolved, as_json, human=describe(resolved))
    if _unresolved(resolved):
        raise SystemExit(2)


@navigate_group.command("locate")
@click.argument("path")
@click.argument("query")
@click.option(
    "--model", default=None, envvar="WORLDGEN_MODEL", help="Optional LiteLLM model. Omit it for deterministic locate."
)
@click.option("--model-api-base", default=None, envvar="WORLDGEN_MODEL_API_BASE")
@click.option("--json", "as_json", is_flag=True)
def navigate_locate(path: str, query: str, model: str | None, model_api_base: str | None, as_json: bool) -> None:
    """Find a starting location for a task or question."""
    try:
        result = locate(Path(path), query, completer=_completer(model, model_api_base))
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    destination = result.get("destination") or {}
    human = "\n".join(
        [
            f"start: {destination.get('address') or destination.get('resolution_method')}",
            *[f"alternative: {item.get('address')}" for item in result.get("discovered") or []],
            *[
                f"next: {item['action']} {item.get('address') or ''} — {item['reason']}"
                for item in result["suggestions"]
            ],
        ]
    )
    _echo(result, as_json, human=human)


@navigate_group.command("traverse")
@click.argument("path")
@click.argument("start")
@click.option("--depth", default=1, show_default=True, type=click.IntRange(min=0))
@click.option("--relationship-type", "relationship_types", multiple=True)
@click.option(
    "--include-co-occurrence",
    is_flag=True,
    help="Include co_occurrence-basis relationships (excluded by default).",
)
@click.option(
    "--direction", default="undirected", show_default=True, type=click.Choice(["undirected", "outgoing", "incoming"])
)
@click.option(
    "--backend",
    default="filesystem",
    show_default=True,
    type=click.Choice(["filesystem", "sqlite", "ladybug"]),
    help="Graph backend: filesystem builds adjacency from records; sqlite reads the rebuilt index (falls back to filesystem when absent); ladybug materializes the World into an embedded LadybugDB (requires the 'graph' extra).",
)
@click.option(
    "--participant",
    default=None,
    help="Restrict traversal to a Participant's known subgraph (knows/believes overlay). Unknown edges become exclusions.",
)
@click.option(
    "--format",
    "format",
    default="result",
    show_default=True,
    type=click.Choice(["result", "package"]),
    help="package emits a bounded context_package document (anchor, world_slice, evidence, exclusions, budget_used) for agent prompts.",
)
@click.option(
    "--max-entities",
    default=None,
    type=click.IntRange(min=1),
    help="Budget cap on entities in the walked neighborhood.",
)
@click.option(
    "--max-assertions",
    default=None,
    type=click.IntRange(min=1),
    help="Budget cap on assertions; excess is reported as dropped/excluded.",
)
@click.option("--json", "as_json", is_flag=True)
def navigate_traverse(
    path: str,
    start: str,
    depth: int,
    relationship_types: tuple[str, ...],
    include_co_occurrence: bool,
    direction: str,
    backend: str,
    participant: str | None,
    format: str,
    max_entities: int | None,
    max_assertions: int | None,
    as_json: bool,
) -> None:
    """Follow relationships and return the paths that were walked."""
    try:
        world = Path(path)
        catalog = load_catalog(world)
        result = traverse(
            world,
            start,
            depth=depth,
            relationship_types=list(relationship_types) or None,
            include_co_occurrence=include_co_occurrence,
            direction=direction,
            catalog=catalog,
            graph=open_graph(world, catalog, backend=backend),
            participant=participant,
            max_entities=max_entities,
            max_assertions=max_assertions,
            format=format,
        )
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    lines = [f"from {result.get('starting_address')}"]
    if format == "package":
        package = result["context_package"]
        used = package["budget_used"]
        lines.append(
            f"package: {used['entities']} entities, {used['relationships']} relationships, "
            f"{used['assertions']} assertions, {used['evidence']} evidence"
        )
        lines.append(f"fingerprint: {package['state_fingerprint']}")
        if package["exclusions"]:
            lines.append(f"dropped assertions: {', '.join(package['exclusions'])}")
    for item in result["path"]:
        hops = " -> ".join(
            f"{step['from_id']} -{step['relationship_type']}-> {step['to_id']}" for step in item["steps"]
        )
        lines.append(hops or item["id"])
        lines.extend(f"  {step['reason']}" for step in item["steps"])
    _echo(result, as_json, human="\n".join(lines))


@navigate_group.command("expand")
@click.argument("path")
@click.argument("context")
@click.option("--direction", default="related", show_default=True)
@click.option("--depth", default=1, show_default=True, type=click.IntRange(min=1))
@click.option("--apply", is_flag=True, help="Compile a new Context and extend a registered one when present.")
@click.option("--json", "as_json", is_flag=True)
def navigate_expand(path: str, context: str, direction: str, depth: int, apply: bool, as_json: bool) -> None:
    """Propose a wider scope. Does not overwrite an existing Context."""
    try:
        result = expand(Path(path), context, direction=direction, depth=depth, apply=apply)
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    added = ", ".join(result["scope"].get("added", {}).get("entity_ids") or []) or "(none)"
    _echo(result, as_json, human=f"added entities: {added}\napplied: {result['scope'].get('applied')}")


@navigate_group.command("focus")
@click.argument("path")
@click.argument("context")
@click.argument("target")
@click.option("--apply", is_flag=True, help="Compile the narrowed scope as a new Context.")
@click.option("--json", "as_json", is_flag=True)
def navigate_focus(path: str, context: str, target: str, apply: bool, as_json: bool) -> None:
    """Narrow a scope and report what was excluded."""
    try:
        result = focus(Path(path), context, target, apply=apply)
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    lines = [f"kept: {', '.join(result['scope'].get('proposed', {}).get('entity_ids') or [])}"]
    lines.extend(f"excluded {item['ref']}: {item['reason']}" for item in result["excluded"])
    _echo(result, as_json, human="\n".join(lines))


@navigate_group.command("compare")
@click.argument("path")
@click.argument("left")
@click.argument("right")
@click.option("--json", "as_json", is_flag=True)
def navigate_compare(path: str, left: str, right: str, as_json: bool) -> None:
    """Compare two positions. Omissions are not reported as contradictions."""
    try:
        result = compare(Path(path), left, right)
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    scope = result["scope"]
    human = "\n".join(
        [
            f"shared entities: {', '.join(scope['shared_entities']) or '(none)'}",
            f"conflicts: {len(scope['conflicting_assertions'])}",
            f"omissions: {len(scope['omissions'])}",
        ]
    )
    _echo(result, as_json, human=human)


@navigate_group.command("simulate")
@click.argument("path")
@click.argument("context")
@click.argument("scenario")
@click.option("--name", default=None)
@click.option("--expires-at", default=None)
@click.option("--json", "as_json", is_flag=True)
def navigate_simulate(
    path: str, context: str, scenario: str, name: str | None, expires_at: str | None, as_json: bool
) -> None:
    """Branch a registered context into a hypothetical scenario."""
    try:
        result = simulate(Path(path), context, scenario, name=name, expires_at=expires_at)
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    scope = result["scope"]
    _echo(
        result,
        as_json,
        human=f"branch {scope['branch_id']} ({scope['reality']}) parent {scope['parent_id']}",
    )


@navigate_group.command("reflect")
@click.argument("path")
@click.argument("location")
@click.option("--depth", default=2, show_default=True, type=click.IntRange(min=0))
@click.option("--json", "as_json", is_flag=True)
def navigate_reflect(path: str, location: str, depth: int, as_json: bool) -> None:
    """Recommend what to inspect. Does not change the World."""
    try:
        result = reflect(Path(path), location, depth=depth)
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    lines = [f"{item['priority']}: {item['reason']}" for item in result["suggestions"]]
    _echo(result, as_json, human="\n".join(lines) or "No recommendations.")


@navigate_group.group("session")
def navigate_session() -> None:
    """Record and resume a navigation session."""


@navigate_session.command("start")
@click.argument("path")
@click.option("--task", required=True)
@click.option("--agent", default=None)
@click.option("--start", "start_at", default=None)
@click.option("--json", "as_json", is_flag=True)
def navigate_session_start(path: str, task: str, agent: str | None, start_at: str | None, as_json: bool) -> None:
    try:
        record = start_session(Path(path), task=task, agent=agent, start=start_at)
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    _echo(record, True if as_json else False, human=f"session {record['id']} at {record.get('current_address')}")


@navigate_session.command("inspect")
@click.argument("path")
@click.argument("session_id")
@click.option("--json", "as_json", is_flag=True)
def navigate_session_inspect(path: str, session_id: str, as_json: bool) -> None:
    try:
        found = inspect_session(Path(path), session_id)
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    session = found["session"]
    human = "\n".join(
        [
            f"session {session['id']} ({session['status']})",
            f"task: {session['task']}",
            f"current: {session.get('current_address')}",
            f"events: {session['event_count']}",
        ]
    )
    _echo(found, as_json, human=human)


@navigate_session.command("resume")
@click.argument("path")
@click.argument("session_id")
@click.option("--json", "as_json", is_flag=True)
def navigate_session_resume(path: str, session_id: str, as_json: bool) -> None:
    try:
        found = resume_session(Path(path), session_id)
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    changes = found["changes"]
    human = "\n".join(
        [
            f"resumed {found['session']['id']} at {found['replay']['current_address']}",
            f"relevant changes: {', '.join(changes['relevant']) or '(none)'}",
        ]
    )
    _echo(found, as_json, human=human)


@navigate_session.command("checkpoint")
@click.argument("path")
@click.argument("session_id")
@click.option("--note", default=None)
def navigate_session_checkpoint(path: str, session_id: str, note: str | None) -> None:
    try:
        record = checkpoint_session(Path(path), session_id, note=note)
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    click.echo(f"checkpoint {record['id']} events={record['event_count']}")


@navigate_session.command("complete")
@click.argument("path")
@click.argument("session_id")
def navigate_session_complete(path: str, session_id: str) -> None:
    try:
        record = complete_session(Path(path), session_id)
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    click.echo(f"completed {record['id']}")


@navigate_session.command("retire")
@click.argument("path")
@click.argument("session_id")
def navigate_session_retire(path: str, session_id: str) -> None:
    try:
        record = retire_session(Path(path), session_id)
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    click.echo(f"retired {record['id']}")


@navigate_group.command("bootstrap")
@click.argument("path")
@click.option("--session", "session_id", default=None, help="Resume an existing session instead of starting a new one.")
@click.option(
    "--task", default=None, help="Task for a fresh session; located against the World for the anchor package."
)
@click.option("--agent", default=None)
@click.option("--depth", default=1, show_default=True, type=click.IntRange(min=0))
@click.option("--max-entities", default=None, type=click.IntRange(min=1))
@click.option("--max-assertions", default=None, type=click.IntRange(min=1))
@click.option("--json", "as_json", is_flag=True)
def navigate_bootstrap(
    path: str,
    session_id: str | None,
    task: str | None,
    agent: str | None,
    depth: int,
    max_entities: int | None,
    max_assertions: int | None,
    as_json: bool,
) -> None:
    """Session-bootstrap document: position, context package, questions, and revalidation signals.

    The consumption surface for agent wake-up: resumes a session (folding its change
    report) or starts one from --task, then emits a bounded context package, outstanding
    questions and discoveries, registry staleness/expiry signals, and planned temporal
    actions. This is what session bootstrap and recall should call.
    """
    if not session_id and not task:
        raise click.ClickException("provide --session or --task")
    try:
        report = bootstrap(
            Path(path),
            session_id=session_id,
            task=task,
            agent=agent,
            depth=depth,
            max_entities=max_entities,
            max_assertions=max_assertions,
        )
    except (AddressError, FileNotFoundError, ValueError) as exc:
        _fail(exc)
    session = report.get("session") or {}
    package = report.get("context_package") or {}
    used = package.get("budget_used") or {}
    lines = [
        f"world {report['world_id']} ({report.get('world_name')})",
        f"session {session.get('id', '(none)')} at {(report.get('anchor') or {}).get('address') or '(no anchor)'}",
        f"package: {used.get('entities', 0)} entities, {used.get('assertions', 0)} assertions",
        f"actions: {', '.join(report.get('suggested_actions') or []) or '(none)'}",
    ]
    revalidation = report.get("registry_revalidation") or {}
    if revalidation.get("refreshed"):
        lines.append(f"revalidated manifests: {', '.join(revalidation['refreshed'])}")
    _echo(report, as_json, human="\n".join(lines))


@navigate_group.command("demo")
@click.argument("path")
@click.option("--json", "as_json", is_flag=True)
def navigate_demo(path: str, as_json: bool) -> None:
    """Run the backup-investigation scenario in an existing home-infrastructure World."""
    try:
        report = run_scenario(Path(path))
    except (AddressError, FileNotFoundError, RuntimeError, ValueError) as exc:
        _fail(exc)
    _echo(report, as_json, human=narrative(report))


@navigate_group.command("engage")
@click.argument("path")
@click.option("--participant", default=None, help="Restrict goal/hypothesis/overlay indicators to one participant.")
@click.option("--json", "as_json", is_flag=True)
def navigate_engage(path: str, participant: str | None, as_json: bool) -> None:
    """Deterministic engagement indicators from sessions, playthroughs, goals, and overlays.

    Observable behavioral metrics only — no scores, no enjoyment claims.
    """
    try:
        report = engagement_report(Path(path), participant_id=participant)
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    sessions = report["sessions"]
    goals = report["goals"]
    human = "\n".join(
        [
            f"world {report['world_id']} — {report['participants']} participants, {len(sessions)} sessions",
            f"goals: {goals['goals']} ({', '.join(f'{k}={v}' for k, v in sorted(goals['statuses'].items())) or 'none'})",
            f"hypotheses: {report['hypotheses']['hypotheses']} ({report['hypotheses']['revised']} revised)",
            f"overlay: {report['overlay']['knowledge_records']} knowledge records, "
            f"{report['overlay']['known_entity_fraction']:.0%} of entities known",
        ]
    )
    _echo(report, as_json, human=human)


@navigate_group.group("goal")
def navigate_goal() -> None:
    """Participant-owned goal records with rationale."""


@navigate_goal.command("create")
@click.argument("path")
@click.option("--participant", required=True)
@click.option("--title", required=True)
@click.option("--description", default=None)
@click.option("--rationale", default=None)
@click.option("--target", "targets", multiple=True, help="World record ids this goal targets.")
@click.option("--evidence", "evidence", multiple=True, help="Evidence ids supporting the goal.")
@click.option("--json", "as_json", is_flag=True)
def navigate_goal_create(
    path: str,
    participant: str,
    title: str,
    description: str | None,
    rationale: str | None,
    targets: tuple[str, ...],
    evidence: tuple[str, ...],
    as_json: bool,
) -> None:
    try:
        record = create_goal(
            Path(path),
            participant_id=participant,
            title=title,
            description=description,
            rationale=rationale,
            target_ids=list(targets) or None,
            evidence_ids=list(evidence) or None,
        )
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    _echo(record, as_json, human=f"goal {record['id']}: {record['title']}")


@navigate_goal.command("list")
@click.argument("path")
@click.option("--participant", default=None)
@click.option("--json", "as_json", is_flag=True)
def navigate_goal_list(path: str, participant: str | None, as_json: bool) -> None:
    goals = list_goals(Path(path), participant_id=participant)
    human = "\n".join(f"{goal['id']} [{goal['status']}] {goal['title']}" for goal in goals) or "(no goals)"
    _echo({"goals": goals}, as_json, human=human)


@navigate_goal.command("revise")
@click.argument("path")
@click.argument("goal_id")
@click.option("--title", default=None)
@click.option("--description", default=None)
@click.option("--rationale", default=None)
@click.option("--target", "targets", multiple=True)
@click.option("--status", default="revised", show_default=True)
@click.option("--json", "as_json", is_flag=True)
def navigate_goal_revise(
    path: str,
    goal_id: str,
    title: str | None,
    description: str | None,
    rationale: str | None,
    targets: tuple[str, ...],
    status: str,
    as_json: bool,
) -> None:
    try:
        record = revise_goal(
            Path(path),
            goal_id,
            title=title,
            description=description,
            rationale=rationale,
            target_ids=list(targets) or None,
            status=status,
        )
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    _echo(record, as_json, human=f"revised goal {record['id']} (from {goal_id}): {record['title']}")


@navigate_goal.command("status")
@click.argument("path")
@click.argument("goal_id")
@click.argument("status", type=click.Choice(["active", "revised", "abandoned", "completed", "archived"]))
@click.option("--json", "as_json", is_flag=True)
def navigate_goal_status(path: str, goal_id: str, status: str, as_json: bool) -> None:
    try:
        record = set_goal_status(Path(path), goal_id, status)
    except (FileNotFoundError, ValueError) as exc:
        _fail(exc)
    _echo(record, as_json, human=f"goal {goal_id} -> {status}")
