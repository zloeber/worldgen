"""Read-only Starlette app for the World Explorer.

Every route is a GET that renders from :mod:`worldgen.explorer_query`; nothing here writes to the World.
Requires the optional ``explorer`` extra (``pip install 'worldgen[explorer]'`` / ``uv sync --extra explorer``).
"""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlencode

try:
    from starlette.applications import Starlette
    from starlette.exceptions import HTTPException
    from starlette.requests import Request
    from starlette.responses import JSONResponse, Response
    from starlette.routing import Mount, Route
    from starlette.staticfiles import StaticFiles
    from starlette.templating import Jinja2Templates
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "The World Explorer requires optional dependencies (starlette, jinja2). "
        "Install them with `pip install 'worldgen[explorer]'` or `uv sync --extra explorer`."
    ) from exc

from . import explorer_query

PACKAGE_DIR = Path(__file__).parent
TEMPLATES_DIR = PACKAGE_DIR / "explorer_templates"
STATIC_DIR = PACKAGE_DIR / "explorer_static"

KNOWLEDGE_LIMIT = 200
STATUS_CHOICES = ("accepted", "candidate", "conflicting", "observed", "recorded", "ingested", "proposed", "rejected")

# Sections whose real views arrive in later slices; they render a stub so navigation never dead-ends.
PLACEHOLDER_SECTIONS = {
    "constructs": "Constructs",
    "sources": "Sources",
    "proposals": "Proposals",
    "context": "Context",
    "recipes": "Recipes",
}
NAV_ITEMS = [("overview", "Overview", "/"), ("knowledge", "Knowledge", "/knowledge"), ("graph", "Graph", "/graph")] + [
    (key, label, f"/{key}") for key, label in PLACEHOLDER_SECTIONS.items()
]


GRAPH_MAX_HOPS = 3
GRAPH_DEFAULT_NODES, GRAPH_DEFAULT_EDGES = 80, 160
GRAPH_HARD_NODES, GRAPH_HARD_EDGES = 200, 400
_TRUE = {"1", "true", "on", "yes"}


class _BadParam(ValueError):
    pass


def _flag(params, name: str, default: bool) -> bool:
    raw = params.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in _TRUE


def _int(params, name: str, default: int, low: int, high: int) -> int:
    raw = params.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        raise _BadParam(f"{name} must be an integer") from None
    return max(low, min(high, value))


def _neighborhood_args(params) -> dict:
    """Parse and clamp neighborhood query parameters (shared by the page and the JSON API)."""
    focus_id = params.get("focus_id", "").strip()
    if not focus_id:
        raise _BadParam("focus_id is required")
    return {
        "focus_id": focus_id,
        "hops": _int(params, "hops", 1, 1, GRAPH_MAX_HOPS),
        "include_co_occurrence": _flag(params, "include_co_occurrence", False),
        "include_inferred": _flag(params, "include_inferred", True),
        "include_rejected": _flag(params, "include_rejected", False),
        "max_nodes": _int(params, "max_nodes", GRAPH_DEFAULT_NODES, 1, GRAPH_HARD_NODES),
        "max_edges": _int(params, "max_edges", GRAPH_DEFAULT_EDGES, 0, GRAPH_HARD_EDGES),
    }


def _parse_kinds(values: list[str]) -> list[str]:
    kinds: list[str] = []
    for value in values:
        kinds.extend(part.strip() for part in value.split(",") if part.strip())
    return kinds


def create_app(world_path: Path) -> Starlette:
    world_path = Path(world_path)
    if not (world_path / "world.json").is_file():
        raise FileNotFoundError(f"not a World: {world_path}")

    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

    def render(request: Request, name: str, active: str, status_code: int = 200, **context: object) -> Response:
        context.update(active=active, nav_items=NAV_ITEMS, world_path=str(request.app.state.world_path))
        return templates.TemplateResponse(request, name, context, status_code=status_code)

    async def overview_page(request: Request) -> Response:
        data = explorer_query.overview(request.app.state.world_path)
        return render(request, "overview.html", "overview", overview=data)

    async def knowledge_page(request: Request) -> Response:
        params = request.query_params
        q = params.get("q", "").strip()
        kinds = _parse_kinds(params.getlist("kinds"))
        status = params.get("status", "").strip() or None
        world = request.app.state.world_path
        results = explorer_query.search(world, q, kinds=kinds or None, status=status, limit=KNOWLEDGE_LIMIT)
        overview = explorer_query.overview(world)
        return render(
            request,
            "knowledge.html",
            "knowledge",
            q=q,
            selected_kinds=kinds,
            selected_status=status or "",
            kind_choices=sorted(set(overview.counts) | set(kinds)),
            status_choices=sorted(set(STATUS_CHOICES) | ({status} if status else set())),
            results=results,
            limit=KNOWLEDGE_LIMIT,
            truncated=len(results) >= KNOWLEDGE_LIMIT,
        )

    async def record_page(request: Request) -> Response:
        record_id = request.path_params["record_id"]
        try:
            record = explorer_query.get_record(request.app.state.world_path, record_id)
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail=f"No record with id {record_id!r}") from None
        return render(
            request,
            "record_detail.html",
            "knowledge",
            record=record,
            record_json=json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False),
        )

    async def neighborhood_api(request: Request) -> Response:
        try:
            args = _neighborhood_args(request.query_params)
            data = explorer_query.neighborhood(request.app.state.world_path, **args)
        except _BadParam as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except FileNotFoundError:
            return JSONResponse({"error": f"No graphable record with id {args['focus_id']!r}"}, status_code=404)
        return JSONResponse(data)

    async def graph_page(request: Request) -> Response:
        params = request.query_params
        form = {
            "focus_id": params.get("focus_id", "").strip(),
            "hops": 1,
            "include_co_occurrence": _flag(params, "include_co_occurrence", False),
            "include_inferred": _flag(params, "include_inferred", True),
            "include_rejected": _flag(params, "include_rejected", False),
            "max_nodes": GRAPH_DEFAULT_NODES,
            "max_edges": GRAPH_DEFAULT_EDGES,
        }
        data = None
        if form["focus_id"]:
            try:
                args = _neighborhood_args(params)
                form.update({k: v for k, v in args.items() if k != "focus_id"})
                data = explorer_query.neighborhood(request.app.state.world_path, **args)
            except _BadParam as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from None
            except FileNotFoundError:
                raise HTTPException(
                    status_code=404, detail=f"No graphable record with id {form['focus_id']!r}"
                ) from None
        return render(
            request,
            "graph.html",
            "graph",
            form=form,
            data=data,
            api_query=urlencode({k: str(v).lower() if isinstance(v, bool) else v for k, v in form.items()}),
        )

    def placeholder(key: str, label: str):
        async def page(request: Request) -> Response:
            return render(request, "placeholder.html", key, section=label)

        return page

    async def http_error(request: Request, exc: Exception) -> Response:
        assert isinstance(exc, HTTPException)
        return render(request, "error.html", "", status_code=exc.status_code, status=exc.status_code, detail=exc.detail)

    routes = [
        Route("/", overview_page, methods=["GET"]),
        Route("/knowledge", knowledge_page, methods=["GET"]),
        Route("/records/{record_id}", record_page, methods=["GET"]),
        Route("/graph", graph_page, methods=["GET"], name="graph"),
        Route("/api/neighborhood", neighborhood_api, methods=["GET"]),
        *(
            Route(f"/{key}", placeholder(key, label), methods=["GET"], name=key)
            for key, label in PLACEHOLDER_SECTIONS.items()
        ),
        Mount("/static", app=StaticFiles(directory=str(STATIC_DIR)), name="static"),
    ]
    app = Starlette(routes=routes, exception_handlers={HTTPException: http_error})
    app.state.world_path = world_path
    return app
