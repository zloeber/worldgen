from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import click

from . import constructs as _constructs  # noqa: F401  importing registers the semantic_construct acceptance handler
from . import context as _context
from . import context_registry as _registry
from . import templates as _templates  # noqa: F401  importing registers the template_application acceptance handler
from .characterize import get_world_definition, propose_characterization  # importing registers the acceptance handler
from .contracts import validate_world
from .indexer import rebuild_index
from .ingest import ingest_source
from .kv_cache import get_backend
from .models import resolve_model_config
from .navigation.cli import navigate_group
from .proposals import generate_domain_proposals
from .recipes import compose_workflow, list_execution_history, recipe_catalog_by_id, run_recipe
from .review import accept_proposal, reject_proposal
from .world import init_world


@click.group()
def main() -> None:
    """Local-first world package tools."""


main.add_command(navigate_group)


@main.command("mcp")
@click.argument("path")
@click.option(
    "--transport",
    default="stdio",
    show_default=True,
    type=click.Choice(["stdio", "sse", "streamable-http"]),
    help="MCP transport. stdio is the default for agent runtimes.",
)
def mcp_cmd(path: str, transport: str) -> None:
    """Serve navigate operations (locate/traverse/focus/compare/reflect/simulate) as MCP tools."""
    try:
        from .mcp_server import serve
    except ModuleNotFoundError as exc:  # pragma: no cover - depends on extra
        raise click.ClickException(
            "the mcp extra is not installed; run: uv sync --extra mcp (or uv tool install 'worldgen[mcp]')"
        ) from exc
    serve(path, transport=transport)


@main.command("init")
@click.argument("path")
@click.option("--name", required=True)
@click.option("--description", default="Personal world", show_default=True)
def init_cmd(path: str, name: str, description: str) -> None:
    """Initialize a world package."""
    init_world(Path(path), name=name, description=description)
    click.echo(f"initialized world at {path}")


@main.command("ingest")
@click.argument("path")
@click.argument(
    "source_type",
    type=click.Choice(
        ["chatgpt_export", "markdown_repo", "kubernetes_cluster", "ansible_facts", "argocd_applications"]
    ),
)
@click.argument("source_path")
@click.option("--source-name", required=True)
@click.option("--origin", required=True)
@click.option(
    "--model",
    default=None,
    envvar="WORLDGEN_MODEL",
    help="Optional LiteLLM model, such as ollama/llama3.1. Omit to keep ingestion deterministic.",
)
@click.option(
    "--model-api-base",
    default=None,
    envvar="WORLDGEN_MODEL_API_BASE",
    help="API base for the model. Use an Ollama server such as http://host:11434. Falls back to OLLAMA_API_BASE.",
)
def ingest_cmd(
    path: str,
    source_type: str,
    source_path: str,
    source_name: str,
    origin: str,
    model: str | None,
    model_api_base: str | None,
) -> None:
    """Ingest a supported source into the World."""
    try:
        result = ingest_source(
            world_path=Path(path),
            source_type=source_type,
            source_name=source_name,
            source_path=Path(source_path),
            origin=origin,
            model=resolve_model_config(model, model_api_base),
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    if result is None:
        click.echo("source unchanged; ingestion skipped (idempotent)")
        return
    click.echo(json.dumps(result, sort_keys=True))


@main.command("validate")
@click.argument("path")
def validate_cmd(path: str) -> None:
    """Validate canonical world records."""
    errors = validate_world(Path(path))
    if errors:
        for error in errors:
            click.echo(f"ERROR {error.path}: {error.message}")
        raise SystemExit(1)
    click.echo("world is valid")


@main.command("index")
@click.argument("path")
def index_cmd(path: str) -> None:
    """Rebuild the derived SQLite index."""
    db = rebuild_index(Path(path))
    click.echo(f"rebuilt index at {db}")


@main.command("propose")
@click.argument("path")
def propose_cmd(path: str) -> None:
    """Generate organizational domain proposals."""
    proposal_ids = generate_domain_proposals(Path(path))
    click.echo("\n".join(proposal_ids))


def _print_query_rows(path: str, view: str) -> None:
    db_path = Path(path) / "indexes" / "sqlite" / "world.db"
    conn = sqlite3.connect(db_path)
    try:
        if view == "summary":
            for row in conn.execute("SELECT kind, COUNT(*) FROM records GROUP BY kind ORDER BY kind").fetchall():
                click.echo(f"{row[0]}: {row[1]}")
        elif view == "assertions":
            query = """
            SELECT a.id, e.label, a.predicate, a.object_text, a.status
            FROM assertions a
            JOIN entities e ON e.id = a.subject_entity_id
            ORDER BY e.label, a.object_text
            """
            for row in conn.execute(query).fetchall():
                click.echo(f"{row[0]} | {row[1]} {row[2]} {row[3]} [{row[4]}]")
        elif view == "proposals":
            for row in conn.execute("SELECT id, title, approach, status FROM proposals ORDER BY id").fetchall():
                click.echo(" | ".join(row))
        elif view == "conflicts":
            query = """
            SELECT a.id, e.label, a.object_text, a.conflicts_with_json
            FROM assertions a
            JOIN entities e ON e.id = a.subject_entity_id
            WHERE a.status = 'conflicting'
            ORDER BY e.label, a.id
            """
            for row in conn.execute(query).fetchall():
                click.echo(f"{row[0]} | {row[1]} is {row[2]} | conflicts_with={row[3]}")
    finally:
        conn.close()


@main.command("explore")
@click.argument("path")
@click.argument("view", type=click.Choice(["summary", "assertions", "proposals"]))
def explore_cmd(path: str, view: str) -> None:
    """Inspect the derived index."""
    _print_query_rows(path, view)


@main.command("explore-ui")
@click.argument("path")
@click.option(
    "--host",
    default="127.0.0.1",
    show_default=True,
    help="Interface to bind. Keep loopback unless you intend to share the World.",
)
@click.option("--port", default=8765, type=int, show_default=True, help="Port to listen on.")
@click.option("--open/--no-open", "open_browser", default=False, help="Open the Explorer in a browser once started.")
def explore_ui_cmd(path: str, host: str, port: int, open_browser: bool) -> None:
    """Serve the local World Explorer web UI (requires the `explorer` extra)."""
    try:
        import uvicorn

        from .explorer_app import create_app
    except ImportError as exc:
        raise click.ClickException(
            "The World Explorer requires optional dependencies (starlette, jinja2, uvicorn). "
            "Install them with `pip install 'worldgen[explorer]'` or `uv sync --extra explorer`."
        ) from exc
    try:
        app = create_app(Path(path))
    except FileNotFoundError as exc:
        raise click.ClickException(str(exc)) from exc
    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '') else host}:{port}/"  # nosec B104 - display only
    click.echo(f"Worldgen Explorer for {path} at {url} (Ctrl+C to stop)")
    if open_browser:
        import threading
        import webbrowser

        threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    uvicorn.run(app, host=host, port=port, log_level="info")


class _ReviewGroup(click.Group):
    """Review group that keeps the legacy ``review WORLD TOPIC`` form working as ``review show WORLD TOPIC``."""

    def resolve_command(self, ctx: click.Context, args: list[str]):
        if args and args[0] not in self.commands and not args[0].startswith("-"):
            return "show", self.commands["show"], list(args)
        return super().resolve_command(ctx, args)


@main.group("review", cls=_ReviewGroup)
def review() -> None:
    """Review proposals and conflicts: show, accept, reject."""


@review.command("show")
@click.argument("path")
@click.argument("topic", type=click.Choice(["proposals", "conflicts"]))
def review_show(path: str, topic: str) -> None:
    """Review proposals or conflicting assertions (also: worldgen review WORLD TOPIC)."""
    _print_query_rows(path, topic)


def _decide_cli(decide, path: str, proposal_id: str, note: str | None) -> None:
    try:
        proposal = decide(Path(path), proposal_id, decision_note=note)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps({"proposal_id": proposal["id"], "status": proposal["status"]}, sort_keys=True))


@review.command("accept")
@click.argument("path")
@click.argument("proposal_id")
@click.option("--note", default=None, help="Optional decision note recorded with the proposal.")
def review_accept(path: str, proposal_id: str, note: str | None) -> None:
    """Accept a proposed record, applying its acceptance side effects."""
    _decide_cli(accept_proposal, path, proposal_id, note)


@review.command("reject")
@click.argument("path")
@click.argument("proposal_id")
@click.option("--note", default=None, help="Optional decision note recorded with the proposal.")
def review_reject(path: str, proposal_id: str, note: str | None) -> None:
    """Reject a proposed record without applying it."""
    _decide_cli(reject_proposal, path, proposal_id, note)


@main.command("characterize")
@click.argument("path")
@click.option(
    "--answers-json",
    "answers_json",
    required=True,
    type=click.Path(exists=True, dir_okay=False),
    help="JSON file containing the characterization answers object.",
)
@click.option("--model", default=None, envvar="WORLDGEN_MODEL", help="Optional LiteLLM model to refine wording.")
@click.option(
    "--model-api-base",
    default=None,
    envvar="WORLDGEN_MODEL_API_BASE",
    help="API base for the model, such as an Ollama server. Falls back to OLLAMA_API_BASE.",
)
@click.option("--accept", "accept", is_flag=True, help="Accept the proposal immediately after creating it.")
def characterize_cmd(path: str, answers_json: str, model: str | None, model_api_base: str | None, accept: bool) -> None:
    """Propose a World characterization from guided answers."""
    try:
        answers = json.loads(Path(answers_json).read_text(encoding="utf-8"))
        if not isinstance(answers, dict):
            raise click.ClickException("answers-json must contain an object")
        proposal_id = propose_characterization(Path(path), answers, model=resolve_model_config(model, model_api_base))
        status = "proposed"
        if accept:
            status = accept_proposal(Path(path), proposal_id)["status"]
    except json.JSONDecodeError as exc:
        raise click.ClickException(f"invalid answers-json: {exc}") from exc
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps({"proposal_id": proposal_id, "status": status}, sort_keys=True))


@main.group("definition")
def definition() -> None:
    """Inspect the accepted World definition."""


@definition.command("show")
@click.argument("path")
def definition_show(path: str) -> None:
    """Print the accepted World definition."""
    found = get_world_definition(Path(path))
    if found is None:
        raise click.ClickException("no accepted world definition; run `worldgen characterize` then accept it")
    click.echo(json.dumps(found, indent=2, sort_keys=True))


@main.group("template")
def template() -> None:
    """List, show, and apply World templates."""


@template.command("list")
@click.argument("path")
def template_list(path: str) -> None:
    """List available templates (bundled and world-local)."""
    click.echo(json.dumps(_templates.list_templates(Path(path)), indent=2, sort_keys=True))


@template.command("show")
@click.argument("path")
@click.argument("template_id")
@click.option("--version", default=None, help="Template version. Defaults to the highest available.")
def template_show(path: str, template_id: str, version: str | None) -> None:
    """Print a template with its resolution details."""
    try:
        found = _templates.load_template(Path(path), template_id, version)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(found, indent=2, sort_keys=True))


@template.command("apply")
@click.argument("path")
@click.argument("template_id")
@click.option("--version", default=None, help="Template version. Defaults to the highest available.")
@click.option(
    "--contribution-key",
    "contribution_keys",
    multiple=True,
    help="Contribution field to accept (repeatable). Defaults to all fields.",
)
@click.option("--accept", "accept", is_flag=True, help="Accept the proposal immediately after creating it.")
def template_apply(
    path: str, template_id: str, version: str | None, contribution_keys: tuple[str, ...], accept: bool
) -> None:
    """Propose applying a template to a World."""
    try:
        proposal_id = _templates.propose_template_application(
            Path(path),
            template_id,
            version,
            accepted_contribution_keys=list(contribution_keys) or None,
        )
        status = "proposed"
        if accept:
            status = accept_proposal(Path(path), proposal_id)["status"]
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps({"proposal_id": proposal_id, "status": status}, sort_keys=True))


@main.group("constructs")
def constructs_group() -> None:
    """Discover, list, and show semantic constructs (proposals of groupings over existing entities)."""


@constructs_group.command("discover")
@click.argument("path")
@click.option("--max-constructs", default=10, show_default=True, type=click.IntRange(min=1), help="Max new proposals.")
@click.option("--model", default=None, envvar="WORLDGEN_MODEL", help="Optional LiteLLM model, such as ollama/llama3.1.")
@click.option(
    "--model-api-base",
    default=None,
    envvar="WORLDGEN_MODEL_API_BASE",
    help="API base for the model, such as an Ollama server. Falls back to OLLAMA_API_BASE.",
)
def constructs_discover(path: str, max_constructs: int, model: str | None, model_api_base: str | None) -> None:
    """Propose semantic constructs from the world. Never accepts them."""
    try:
        proposal_ids = _constructs.propose_constructs(
            Path(path), model=resolve_model_config(model, model_api_base), max_constructs=max_constructs
        )
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps({"proposal_ids": proposal_ids}, sort_keys=True))


@constructs_group.command("list")
@click.argument("path")
@click.option(
    "--status",
    default=None,
    type=click.Choice(["proposed", "accepted", "rejected", "superseded"]),
    help="Only constructs with this status.",
)
def constructs_list(path: str, status: str | None) -> None:
    """List construct proposals."""
    click.echo(json.dumps(_constructs.list_constructs(Path(path), status), indent=2, sort_keys=True))


@constructs_group.command("show")
@click.argument("path")
@click.argument("construct_id")
def constructs_show(path: str, construct_id: str) -> None:
    """Print one construct proposal in full."""
    try:
        found = _constructs.get_construct(Path(path), construct_id)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(found, indent=2, sort_keys=True))


@main.group("context")
def context_group() -> None:
    """Compile and inspect purpose-driven Contexts for agents."""


@context_group.command("compile")
@click.argument("path")
@click.argument("purpose")
@click.option("--entity-id", "entity_ids", multiple=True, help="Entity id to always include (repeatable).")
@click.option("--max-entities", default=_context.DEFAULT_MAX_ENTITIES, show_default=True, type=click.IntRange(min=1))
@click.option(
    "--max-assertions", default=_context.DEFAULT_MAX_ASSERTIONS, show_default=True, type=click.IntRange(min=1)
)
def context_compile(
    path: str, purpose: str, entity_ids: tuple[str, ...], max_entities: int, max_assertions: int
) -> None:
    """Compile a Context for PURPOSE into contexts/<id>.json and contexts/<id>.md."""
    try:
        ctx = _context.compile_context(
            Path(path),
            purpose,
            entity_ids=list(entity_ids) or None,
            max_entities=max_entities,
            max_assertions=max_assertions,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(
        json.dumps(
            {
                "context_id": ctx["id"],
                "context_path": f"contexts/{ctx['id']}.json",
                "markdown_path": ctx["markdown_path"],
                "counts": {
                    "entities": len(ctx["entity_ids"]),
                    "assertions": len(ctx["assertion_ids"]),
                    "relationships": len(ctx["relationship_ids"]),
                    "evidence": len(ctx["evidence_ids"]),
                    "constructs": len(ctx["construct_ids"]),
                },
            },
            sort_keys=True,
        )
    )


@context_group.command("show")
@click.argument("path")
@click.argument("context_id")
@click.option(
    "--format",
    "output_format",
    default="summary",
    show_default=True,
    type=click.Choice(["summary", "json", "markdown"]),
    help="summary: metadata and selection rationale; json: full record; markdown: agent-facing document.",
)
def context_show(path: str, context_id: str, output_format: str) -> None:
    """Inspect a compiled Context."""
    try:
        ctx = _context.get_context(Path(path), context_id)
        if output_format == "markdown":
            click.echo(_context.get_context_markdown(Path(path), context_id), nl=False)
            return
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    if output_format == "json":
        click.echo(json.dumps(ctx, indent=2, sort_keys=True))
        return
    summary = {
        key: ctx.get(key)
        for key in (
            "id",
            "title",
            "purpose",
            "compilation",
            "task_terms",
            "excluded",
            "missing_knowledge",
            "epistemic_notes",
            "selection_reasons",
            "markdown_path",
        )
    }
    summary["counts"] = {
        "entities": len(ctx.get("entity_ids", [])),
        "assertions": len(ctx.get("assertion_ids", [])),
        "relationships": len(ctx.get("relationship_ids", [])),
        "evidence": len(ctx.get("evidence_ids", [])),
        "constructs": len(ctx.get("construct_ids", [])),
    }
    click.echo(json.dumps(summary, indent=2, sort_keys=True))


@main.group("recipe")
def recipe() -> None:
    """List, compose, run, and review recipe executions."""


@recipe.command("list")
@click.argument("path")
def recipe_list(path: str) -> None:
    """List recipes seeded in a world."""
    catalog = recipe_catalog_by_id(Path(path))
    payload = [
        {
            "id": item["id"],
            "version": item["version"],
            "name": item["name"],
            "implementation_status": item["implementation_status"],
            "depends_on": item["depends_on"],
        }
        for item in sorted(catalog.values(), key=lambda x: x["id"])
    ]
    click.echo(json.dumps(payload, indent=2, sort_keys=True))


@recipe.command("run")
@click.argument("path")
@click.argument("recipe_id")
@click.option("--inputs-json", default="{}", show_default=True)
@click.option("--include-dependencies", is_flag=True)
@click.option("--model", default=None, envvar="WORLDGEN_MODEL", help="Optional LiteLLM model, such as ollama/llama3.1.")
@click.option(
    "--model-api-base",
    default=None,
    envvar="WORLDGEN_MODEL_API_BASE",
    help="API base for the model, such as an Ollama server. Falls back to OLLAMA_API_BASE.",
)
def recipe_run(
    path: str,
    recipe_id: str,
    inputs_json: str,
    include_dependencies: bool,
    model: str | None,
    model_api_base: str | None,
) -> None:
    """Run a recipe, optionally including its dependencies."""
    workflow = [recipe_id]
    if include_dependencies:
        workflow = compose_workflow(Path(path), [recipe_id])
    try:
        input_payload = json.loads(inputs_json)
    except json.JSONDecodeError as exc:
        raise click.ClickException(f"invalid inputs-json: {exc}") from exc
    if not isinstance(input_payload, dict):
        raise click.ClickException("inputs-json must be an object")
    if model:
        input_payload["model"] = model
    if model_api_base:
        input_payload["model_api_base"] = model_api_base
    executions = []
    for item_id in workflow:
        execution = run_recipe(
            Path(path),
            recipe_id=item_id,
            inputs=input_payload if item_id == recipe_id else {},
        )
        executions.append(
            {
                "recipe_id": execution["recipe_id"],
                "recipe_version": execution["recipe_version"],
                "execution_id": execution["execution_id"],
                "status": execution["status"],
                "execution_path": execution["execution_path"],
            }
        )
    click.echo(json.dumps(executions, indent=2, sort_keys=True))


@recipe.command("history")
@click.argument("path")
def recipe_history(path: str) -> None:
    """Show recipe execution history."""
    history = list_execution_history(Path(path))
    payload = [
        {
            "execution_id": item["execution_id"],
            "recipe_id": item["recipe_id"],
            "recipe_version": item["recipe_version"],
            "status": item["status"],
            "started_at": item["started_at"],
            "completed_at": item["completed_at"],
        }
        for item in history
    ]
    click.echo(json.dumps(payload, indent=2, sort_keys=True))


@recipe.command("compose")
@click.argument("path")
@click.argument("recipe_ids", nargs=-1, required=True)
def recipe_compose(path: str, recipe_ids: tuple[str, ...]) -> None:
    """Print a dependency-ordered recipe workflow."""
    order = compose_workflow(Path(path), list(recipe_ids))
    click.echo(json.dumps(order, indent=2))


@main.group("registry")
def registry_group() -> None:
    """Register reusable inference contexts. Distinct from compiled `context` records."""


def _registry_backend(name: str):
    try:
        return get_backend(name)
    except ValueError as exc:
        raise click.ClickException(str(exc)) from exc


@registry_group.command("list")
@click.argument("path")
def registry_list(path: str) -> None:
    """List registered contexts and their recorded cache status."""
    try:
        rows = _registry.list_contexts(Path(path))
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(rows, indent=2, sort_keys=True))


@registry_group.command("show")
@click.argument("path")
@click.argument("context_id")
@click.option("--version", "version", type=int, default=None, help="Manifest version. Defaults to the head.")
def registry_show(path: str, context_id: str, version: int | None) -> None:
    """Print a registry manifest. This is recorded metadata, not a live cache probe."""
    try:
        if version is None:
            record = _registry.get_context_record(Path(path), context_id)
        else:
            record = _registry.get_context_version(Path(path), context_id, version)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(record, indent=2, sort_keys=True))


@registry_group.command("create")
@click.argument("path")
@click.option("--name", required=True)
@click.option("--domain", default=None)
@click.option("--project", default=None)
@click.option("--agent", default=None)
@click.option("--task", default=None)
@click.option("--compiled-context", "compiled_context_id", default=None, help="Existing compiled Context id.")
@click.option("--entity-id", "entity_ids", multiple=True, help="Entity id to compose (repeatable).")
@click.option("--construct-id", "construct_ids", multiple=True, help="Semantic construct id to compose (repeatable).")
@click.option("--note", default=None, help="Operator note stored in the manifest. Secrets are rejected.")
@click.option(
    "--include-world-definition/--no-world-definition",
    default=True,
    show_default=True,
    help="Use the World definition and foundation as semantic inputs.",
)
def registry_create(
    path: str,
    name: str,
    domain: str | None,
    project: str | None,
    agent: str | None,
    task: str | None,
    compiled_context_id: str | None,
    entity_ids: tuple[str, ...],
    construct_ids: tuple[str, ...],
    note: str | None,
    include_world_definition: bool,
) -> None:
    """Register context metadata. Does not prepare a prompt or claim a KV cache."""
    try:
        record = _registry.create_context(
            Path(path),
            name=name,
            domain=domain,
            project=project,
            agent=agent,
            task=task,
            compiled_context_id=compiled_context_id,
            entity_ids=list(entity_ids),
            construct_ids=list(construct_ids),
            include_world_definition=include_world_definition,
            note=note,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(record, indent=2, sort_keys=True))


@registry_group.command("prepare")
@click.argument("path")
@click.argument("context_id")
@click.option(
    "--model", default=None, help="Model fingerprint. Required for cache compatibility, not for registration."
)
@click.option("--tokenizer", default=None)
@click.option("--config-json", default="{}", show_default=True, help="Flat inference settings that affect cache reuse.")
@click.option("--backend", default="metadata-only", show_default=True)
def registry_prepare(
    path: str,
    context_id: str,
    model: str | None,
    tokenizer: str | None,
    config_json: str,
    backend: str,
) -> None:
    """Render and fingerprint a context. Cache status comes only from the backend."""
    try:
        config = json.loads(config_json)
        record = _registry.prepare_context(
            Path(path),
            context_id,
            model=model,
            tokenizer=tokenizer,
            inference_config=config,
            backend=_registry_backend(backend),
        )
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(
        json.dumps(
            {
                "id": record["id"],
                "preparation_status": record["preparation_status"],
                "cache_status": record["inference"]["cache_status"],
                "cache_backend": record["inference"]["cache_backend"],
                "fingerprints": record["fingerprints"],
            },
            indent=2,
            sort_keys=True,
        )
    )


@registry_group.command("render")
@click.argument("path")
@click.argument("context_id")
def registry_render(path: str, context_id: str) -> None:
    """Print the rendered prompt. Fails when an input file is missing."""
    try:
        record = _registry.get_context_record(Path(path), context_id)
        text = _registry.render_context(Path(path), record)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(text, nl=False)


@registry_group.command("inspect")
@click.argument("path")
@click.argument("context_id")
@click.option("--backend", default=None, help="Backend to probe. Defaults to the manifest's recorded backend.")
def registry_inspect(path: str, context_id: str, backend: str | None) -> None:
    """Probe cache compatibility without writing the manifest."""
    try:
        active = _registry_backend(backend) if backend else None
        report = _registry.inspect_context(Path(path), context_id, backend=active)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(report, indent=2, sort_keys=True))


@registry_group.command("restore")
@click.argument("path")
@click.argument("context_id")
@click.option("--backend", default=None)
def registry_restore(path: str, context_id: str, backend: str | None) -> None:
    """Rebuild a context from Worldgen inputs. Does not write. Missing inputs return rendered null."""
    try:
        active = _registry_backend(backend) if backend else None
        report = _registry.restore_context(Path(path), context_id, backend=active)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(report, indent=2, sort_keys=True))


@registry_group.command("branch")
@click.argument("path")
@click.argument("context_id")
@click.option("--name", required=True)
@click.option("--scenario", required=True, help="Hypothetical inputs. Not written into the World.")
@click.option("--expires-at", default=None, help="UTC timestamp YYYY-MM-DDTHH:MM:SSZ.")
def registry_branch(path: str, context_id: str, name: str, scenario: str, expires_at: str | None) -> None:
    """Branch a hypothetical context. Does not modify canonical World records or the parent manifest."""
    try:
        record = _registry.branch_context(Path(path), context_id, name=name, scenario=scenario, expires_at=expires_at)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(record, indent=2, sort_keys=True))


@registry_group.command("invalidate")
@click.argument("path")
@click.argument("context_id")
@click.option("--backend", default=None)
def registry_invalidate(path: str, context_id: str, backend: str | None) -> None:
    """Mark a context invalidated and drop any backend cache reference."""
    try:
        active = _registry_backend(backend) if backend else None
        record = _registry.invalidate_context(Path(path), context_id, backend=active)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(
        json.dumps(
            {
                "id": record["id"],
                "preparation_status": record["preparation_status"],
                "cache_status": record["inference"]["cache_status"],
            },
            indent=2,
            sort_keys=True,
        )
    )


@registry_group.command("retire")
@click.argument("path")
@click.argument("context_id")
@click.option("--backend", default=None)
def registry_retire(path: str, context_id: str, backend: str | None) -> None:
    """Retire a context. The manifest is kept; it is no longer an operational context."""
    try:
        active = _registry_backend(backend) if backend else None
        record = _registry.retire_context(Path(path), context_id, backend=active)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(
        json.dumps(
            {"id": record["id"], "registry_status": record["registry_status"]},
            indent=2,
            sort_keys=True,
        )
    )


@registry_group.command("extend")
@click.argument("path")
@click.argument("context_id")
@click.option("--compiled-context", "compiled_context_id", default=None, help="Existing compiled Context id.")
@click.option("--entity-id", "entity_ids", multiple=True, help="Entity id to compose (repeatable).")
@click.option("--construct-id", "construct_ids", multiple=True, help="Semantic construct id to compose (repeatable).")
@click.option("--note", default=None, help="Operator note stored in the manifest. Secrets are rejected.")
@click.option("--include-world-definition", "include_world_definition", is_flag=True, default=False)
@click.option("--no-world-definition", "no_world_definition", is_flag=True, default=False)
@click.pass_context
def registry_extend(
    ctx: click.Context,
    path: str,
    context_id: str,
    compiled_context_id: str | None,
    entity_ids: tuple[str, ...],
    construct_ids: tuple[str, ...],
    note: str | None,
    include_world_definition: bool,
    no_world_definition: bool,
) -> None:
    """Replace a registered composition and snapshot the previous head."""
    if include_world_definition and no_world_definition:
        raise click.ClickException("pass only one of --include-world-definition and --no-world-definition")

    def passed(name: str) -> bool:
        return ctx.get_parameter_source(name) != click.core.ParameterSource.DEFAULT

    include: bool | None = None
    if passed("include_world_definition"):
        include = True
    elif passed("no_world_definition"):
        include = False
    try:
        record = _registry.extend_context(
            Path(path),
            context_id,
            compiled_context_id=compiled_context_id if passed("compiled_context_id") else None,
            entity_ids=list(entity_ids) if passed("entity_ids") else None,
            construct_ids=list(construct_ids) if passed("construct_ids") else None,
            include_world_definition=include,
            note=note if passed("note") else None,
        )
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(record, indent=2, sort_keys=True))


@registry_group.command("versions")
@click.argument("path")
@click.argument("context_id")
def registry_versions(path: str, context_id: str) -> None:
    """List snapshot versions and the head for one registered context."""
    try:
        rows = _registry.list_versions(Path(path), context_id)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(rows, indent=2, sort_keys=True))


@registry_group.command("refresh")
@click.argument("path")
@click.argument("context_id")
@click.option("--backend", default=None, help="Backend to probe. Defaults to the manifest's recorded backend.")
def registry_refresh(path: str, context_id: str, backend: str | None) -> None:
    """Write the live preparation and cache fields. Does not change fingerprints."""
    try:
        active = _registry_backend(backend) if backend else None
        report = _registry.refresh_context(Path(path), context_id, backend=active)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(report, indent=2, sort_keys=True))


@registry_group.command("revalidate")
@click.argument("path")
@click.option("--backend", default=None, help="Backend to probe. Defaults to each manifest's recorded backend.")
def registry_revalidate(path: str, backend: str | None) -> None:
    """Chronos-driven revalidation: probe every manifest for drift and persist changed fields."""
    try:
        active = _registry_backend(backend) if backend else None
        report = _registry.revalidate_world(Path(path), backend=active)
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(report, indent=2, sort_keys=True))


@registry_group.command("cache-status")
@click.argument("path")
@click.option("--backend", default="metadata-only", show_default=True)
def registry_cache_status(path: str, backend: str) -> None:
    """Live cache report for every registered context. Does not write manifests."""
    try:
        report = _registry.cache_status(Path(path), backend=_registry_backend(backend))
    except (FileNotFoundError, ValueError) as exc:
        raise click.ClickException(str(exc)) from exc
    click.echo(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
