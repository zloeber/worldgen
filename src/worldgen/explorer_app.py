"""Starlette app for the World Explorer.

Browsing routes are GETs that render from :mod:`worldgen.explorer_query` and never write to the World. The only
mutations are explicit, same-origin form POSTs that call the existing services: ``review.accept_proposal`` /
``reject_proposal`` and ``context.compile_context``. Requires the optional ``explorer`` extra (``pip install 'worldgen[explorer]'`` / ``uv sync --extra explorer``).
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

try:
    from starlette.applications import Starlette
    from starlette.exceptions import HTTPException
    from starlette.requests import Request
    from starlette.responses import JSONResponse, RedirectResponse, Response
    from starlette.routing import Mount, Route
    from starlette.staticfiles import StaticFiles
    from starlette.templating import Jinja2Templates
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "The World Explorer requires optional dependencies (starlette, jinja2). "
        "Install them with `pip install 'worldgen[explorer]'` or `uv sync --extra explorer`."
    ) from exc

from . import context as _context
from . import explorer_query, review
from .navigation.address import AddressError, address_for_record, resolve_address
from .navigation.engine import locate, reflect, traverse
from .utils import read_json

PACKAGE_DIR = Path(__file__).parent
TEMPLATES_DIR = PACKAGE_DIR / "explorer_templates"
STATIC_DIR = PACKAGE_DIR / "explorer_static"

KNOWLEDGE_LIMIT = 200
STATUS_CHOICES = ("accepted", "candidate", "conflicting", "observed", "recorded", "ingested", "proposed", "rejected")

# Sections whose real views arrive in later slices; they render a stub so navigation never dead-ends.
PLACEHOLDER_SECTIONS: dict[str, str] = {}
NAV_ITEMS = [
    ("overview", "Overview", "/"),
    ("knowledge", "Knowledge", "/knowledge"),
    ("graph", "Graph", "/graph"),
    ("navigate", "Navigate", "/navigate"),
    ("constructs", "Constructs", "/constructs"),
    ("sources", "Sources", "/sources"),
    ("proposals", "Proposals", "/proposals"),
    ("contexts", "Contexts", "/contexts"),
    ("recipes", "Recipes", "/recipes"),
] + [(key, label, f"/{key}") for key, label in PLACEHOLDER_SECTIONS.items()]


SOURCE_FIELDS = [
    ("source_type", "Type"),
    ("origin", "Origin"),
    ("content_hash", "Content hash"),
    ("created_at", "Ingested at"),
    ("contract_version", "Contract version"),
]

GRAPH_MAX_HOPS = 3
GRAPH_DEFAULT_NODES, GRAPH_DEFAULT_EDGES = 80, 160
GRAPH_HARD_NODES, GRAPH_HARD_EDGES = 200, 400
_TRUE = {"1", "true", "on", "yes"}

MAX_FORM_BYTES = 32 * 1024
MAX_NOTE_CHARS = 2000
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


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


class _FormError(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _check_same_origin(request: Request) -> None:
    """Reject cross-site form posts. Requests without Origin/Sec-Fetch-Site (CLI clients, tests) are allowed."""
    site = request.headers.get("sec-fetch-site")
    if site is not None and site not in ("same-origin", "none"):
        raise _FormError(403, "Cross-site requests are not allowed.")
    origin = request.headers.get("origin")
    if origin is not None and (origin == "null" or urlsplit(origin).netloc != request.headers.get("host", "")):
        raise _FormError(403, "Cross-origin requests are not allowed.")


async def _read_form(request: Request) -> dict[str, str]:
    """Same-origin check plus a bounded urlencoded form parse (first value wins)."""
    _check_same_origin(request)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_FORM_BYTES:
            raise _FormError(413, "Form is too large.")
    try:
        parsed = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=50)
    except (UnicodeDecodeError, ValueError):
        raise _FormError(400, "Malformed form body.") from None
    return {key: values[0] for key, values in parsed.items() if values}


def _optional_limit(form: dict[str, str], name: str, default: int) -> int:
    raw = form.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ValueError(f"{name} must be an integer") from None
    if value < 1:
        raise ValueError(f"{name} must be at least 1")
    return value


def _split_ids(raw: str) -> list[str]:
    return sorted({part for part in re.split(r"[\s,]+", raw) if part})


def _parse_kinds(values: list[str]) -> list[str]:
    kinds: list[str] = []
    for value in values:
        kinds.extend(part.strip() for part in value.split(",") if part.strip())
    return kinds


def _str_list(value: object) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _construct_view(record: dict) -> dict:
    """Shape a ``semantic_construct`` proposal for its template, tolerating missing or malformed optional fields."""
    body = record["body"]
    members = []
    for m in body.get("members") if isinstance(body.get("members"), list) else []:
        if isinstance(m, dict) and isinstance(m.get("entity_id"), str):
            members.append(
                {
                    "entity_id": m["entity_id"],
                    "label": m.get("label") if isinstance(m.get("label"), str) else "",
                    "relationship_ids": _str_list(m.get("supporting_relationship_ids")),
                    "assertion_ids": _str_list(m.get("supporting_assertion_ids")),
                    "evidence_ids": _str_list(m.get("supporting_evidence_ids")),
                }
            )
    if not members:  # fall back to the bare member list
        members = [
            {"entity_id": i, "label": "", "relationship_ids": [], "assertion_ids": [], "evidence_ids": []}
            for i in _str_list(body.get("member_entity_ids"))
        ]
    overlaps = [
        {
            "construct_id": o["construct_id"],
            "label": o.get("label") if isinstance(o.get("label"), str) else "",
            "shared_entity_ids": _str_list(o.get("shared_entity_ids")),
        }
        for o in (body.get("overlaps") if isinstance(body.get("overlaps"), list) else [])
        if isinstance(o, dict) and isinstance(o.get("construct_id"), str)
    ]
    distribution = body.get("source_distribution")
    by_source = distribution.get("by_source") if isinstance(distribution, dict) else None
    sources = [{"id": k, "count": v} for k, v in sorted(by_source.items())] if isinstance(by_source, dict) else []
    return {
        "members": members,
        "overlaps": overlaps,
        "evidence_ids": _str_list(body.get("supporting_evidence_ids")) or _str_list(record.get("evidence_ids")),
        "sources": sources,
    }


def _asset_version() -> str:
    """Short content hash of the theme-critical static files, used to bust browser caches on upgrade.

    The stylesheet and ``theme.js`` must change together; a stale cached stylesheet with a new script
    would apply ``data-theme="dark"`` to a page that has no dark rules.
    """
    digest = hashlib.sha256()
    for name in ("app.css", "theme.js"):
        digest.update((STATIC_DIR / name).read_bytes())
    return digest.hexdigest()[:10]


def create_app(world_path: Path) -> Starlette:
    world_path = Path(world_path)
    if not (world_path / "world.json").is_file():
        raise FileNotFoundError(f"not a World: {world_path}")

    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    templates.env.globals["asset_version"] = _asset_version()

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
        world = read_json(request.app.state.world_path / "world.json")
        try:
            address = address_for_record(world["id"], record)
        except (AddressError, KeyError, TypeError):
            address = None
        return render(
            request,
            "record_detail.html",
            "knowledge",
            record=record,
            address=address,
            record_json=json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False),
        )

    async def constructs_page(request: Request) -> Response:
        status = request.query_params.get("status", "").strip() or None
        world = request.app.state.world_path
        every = explorer_query.list_constructs(world)
        statuses = {c["status"] for c in every if c.get("status")} | ({status} if status else set())
        constructs = [c for c in every if status is None or c.get("status") == status]
        return render(
            request,
            "constructs.html",
            "constructs",
            constructs=constructs,
            selected_status=status or "",
            status_choices=sorted(statuses),
        )

    async def construct_page(request: Request) -> Response:
        construct_id = request.path_params["construct_id"]
        try:
            record = explorer_query.get_record(request.app.state.world_path, construct_id)
        except FileNotFoundError:
            record = None
        if (
            record is None
            or record.get("kind") != "Proposal"
            or record.get("proposal_type") != "semantic_construct"
            or not isinstance(record.get("body"), dict)
        ):
            raise HTTPException(status_code=404, detail=f"No construct with id {construct_id!r}")
        view = _construct_view(record)
        alternatives = record["body"].get("alternatives")
        return render(
            request,
            "construct_detail.html",
            "constructs",
            record=record,
            body=record["body"],
            alternatives_json=json.dumps(alternatives, indent=2, sort_keys=True, ensure_ascii=False),
            record_json=json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False),
            **view,
        )

    async def sources_page(request: Request) -> Response:
        return render(
            request, "sources.html", "sources", sources=explorer_query.list_sources(request.app.state.world_path)
        )

    async def source_page(request: Request) -> Response:
        source_id = request.path_params["source_id"]
        try:
            record = explorer_query.get_record(request.app.state.world_path, source_id)
        except FileNotFoundError:
            record = None
        if record is None or record.get("kind") != "Source":
            raise HTTPException(status_code=404, detail=f"No source with id {source_id!r}")
        return render(
            request,
            "source_detail.html",
            "sources",
            record=record,
            fields=SOURCE_FIELDS,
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

    def _proposal_or_404(world: Path, proposal_id: str) -> dict:
        if not _SAFE_ID.match(proposal_id) or not (world / "proposals" / f"{proposal_id}.json").is_file():
            raise HTTPException(status_code=404, detail=f"No proposal with id {proposal_id!r}")
        record = read_json(world / "proposals" / f"{proposal_id}.json")
        if not isinstance(record, dict) or record.get("kind") != "Proposal":
            raise HTTPException(status_code=404, detail=f"No proposal with id {proposal_id!r}")
        return record

    async def proposals_page(request: Request) -> Response:
        status = request.query_params.get("status", "").strip() or None
        world = request.app.state.world_path
        every = explorer_query.list_proposals(world)
        statuses = {p["status"] for p in every} | ({status} if status else set())
        return render(
            request,
            "proposals.html",
            "proposals",
            proposals=[p for p in every if status is None or p["status"] == status],
            selected_status=status or "",
            status_choices=sorted(statuses),
        )

    async def proposal_page(request: Request) -> Response:
        record = _proposal_or_404(request.app.state.world_path, request.path_params["proposal_id"])
        body = record.get("body") if isinstance(record.get("body"), dict) else {}
        decision = record.get("decision") if isinstance(record.get("decision"), dict) else None
        return render(
            request,
            "proposal_detail.html",
            "proposals",
            record=record,
            body=body,
            decision=decision,
            evidence_ids=_str_list(record.get("evidence_ids")),
            reviewable=record.get("status") == "proposed",
            is_construct=record.get("proposal_type") == "semantic_construct",
            record_json=json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False),
        )

    def _decide(action):
        async def endpoint(request: Request) -> Response:
            world = request.app.state.world_path
            proposal_id = request.path_params["proposal_id"]
            try:
                form = await _read_form(request)
            except _FormError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
            _proposal_or_404(world, proposal_id)
            note = form.get("note", "").strip()[:MAX_NOTE_CHARS] or None
            try:
                action(world, proposal_id, decision_note=note)
            except FileNotFoundError:
                raise HTTPException(status_code=404, detail=f"No proposal with id {proposal_id!r}") from None
            except ValueError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from None
            except RuntimeError as exc:
                raise HTTPException(status_code=500, detail=str(exc)) from None
            return RedirectResponse(f"/proposals/{proposal_id}", status_code=303)

        return endpoint

    def compile_form(request: Request, status_code: int = 200, **context: object) -> Response:
        context.setdefault("form", {})
        context.setdefault("error", None)
        return render(
            request,
            "contexts.html",
            "contexts",
            status_code=status_code,
            contexts=explorer_query.list_contexts(request.app.state.world_path),
            **context,
        )

    async def contexts_page(request: Request) -> Response:
        return compile_form(request)

    async def compile_page(request: Request) -> Response:
        return compile_form(request)

    async def compile_post(request: Request) -> Response:
        world = request.app.state.world_path
        try:
            form = await _read_form(request)
        except _FormError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None
        try:
            record = _context.compile_context(
                world,
                form.get("purpose", ""),
                entity_ids=_split_ids(form.get("entity_ids", "")) or None,
                max_entities=_optional_limit(form, "max_entities", _context.DEFAULT_MAX_ENTITIES),
                max_assertions=_optional_limit(form, "max_assertions", _context.DEFAULT_MAX_ASSERTIONS),
            )
        except ValueError as exc:
            return compile_form(request, 400, form=form, error=str(exc))
        return RedirectResponse(f"/contexts/{record['id']}", status_code=303)

    async def context_page(request: Request) -> Response:
        context_id = request.path_params["context_id"]
        world = request.app.state.world_path
        path = world / "contexts" / f"{context_id}.json"
        record = read_json(path) if _SAFE_ID.match(context_id) and path.is_file() else None
        if not isinstance(record, dict) or record.get("id") != context_id:
            raise HTTPException(status_code=404, detail=f"No context with id {context_id!r}")
        md_path = world / "contexts" / f"{context_id}.md"
        markdown = md_path.read_text(encoding="utf-8") if md_path.is_file() else None
        compilation = record.get("compilation") if isinstance(record.get("compilation"), dict) else {}
        counts = [
            (label, len(record[key]))
            for key, label in (
                ("entity_ids", "Entities"),
                ("assertion_ids", "Assertions"),
                ("relationship_ids", "Relationships"),
                ("evidence_ids", "Evidence"),
                ("construct_ids", "Constructs"),
            )
            if isinstance(record.get(key), list)
        ]
        return render(
            request,
            "context_detail.html",
            "contexts",
            record=record,
            compilation=compilation,
            counts=counts,
            markdown=markdown,
            missing_knowledge=_str_list(record.get("missing_knowledge")),
            epistemic_notes=_str_list(record.get("epistemic_notes")),
            record_json=json.dumps(record, indent=2, sort_keys=True, ensure_ascii=False),
        )

    async def recipes_page(request: Request) -> Response:
        world = request.app.state.world_path
        executions = sorted(
            (e for e in explorer_query.list_recipe_executions(world) if isinstance(e, dict)),
            key=lambda e: str(e.get("started_at") or ""),
            reverse=True,
        )
        return render(
            request,
            "recipes.html",
            "recipes",
            catalog=explorer_query.list_recipe_catalog(world),
            executions=executions,
        )

    async def navigate_page(request: Request) -> Response:
        world = request.app.state.world_path
        op = request.query_params.get("op", "").strip()
        address = request.query_params.get("address", "").strip()
        query = request.query_params.get("q", "").strip()
        try:
            depth = max(0, min(3, int(request.query_params.get("depth", "1"))))
        except ValueError:
            depth = 1
        result = None
        error = None
        try:
            if op == "resolve" and address:
                result = resolve_address(world, address)
            elif op == "locate" and query:
                result = locate(world, query)
            elif op == "traverse" and address:
                result = traverse(world, address, depth=depth)
            elif op == "reflect" and address:
                result = reflect(world, address, depth=depth)
            elif op:
                error = "Choose resolve, locate, traverse, or reflect."
        except (AddressError, FileNotFoundError, ValueError) as exc:
            error = str(exc)
        sessions = []
        root = world / "navigation" / "sessions"
        if root.is_dir():
            for path in sorted(root.glob("*/session.json")):
                try:
                    record = read_json(path)
                except (OSError, ValueError):
                    continue
                if isinstance(record, dict):
                    sessions.append(record)
        return render(
            request,
            "navigate.html",
            "navigate",
            op=op,
            address=address,
            q=query,
            depth=depth,
            error=error,
            result=result,
            suggestions=(result or {}).get("suggestions") or [],
            paths=(result or {}).get("path") or [],
            excluded=(result or {}).get("excluded") or [],
            sessions=sessions,
            result_json=json.dumps(result, indent=2, sort_keys=True, ensure_ascii=False) if result else "",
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
        Route("/constructs", constructs_page, methods=["GET"]),
        Route("/constructs/{construct_id}", construct_page, methods=["GET"]),
        Route("/sources", sources_page, methods=["GET"]),
        Route("/sources/{source_id}", source_page, methods=["GET"]),
        Route("/proposals", proposals_page, methods=["GET"], name="proposals"),
        Route("/proposals/{proposal_id}", proposal_page, methods=["GET"]),
        Route("/proposals/{proposal_id}/accept", _decide(review.accept_proposal), methods=["POST"]),
        Route("/proposals/{proposal_id}/reject", _decide(review.reject_proposal), methods=["POST"]),
        Route("/contexts", contexts_page, methods=["GET"], name="contexts"),
        Route("/contexts/compile", compile_page, methods=["GET"]),
        Route("/contexts/compile", compile_post, methods=["POST"]),
        Route("/contexts/{context_id}", context_page, methods=["GET"]),
        Route("/recipes", recipes_page, methods=["GET"], name="recipes"),
        Route("/graph", graph_page, methods=["GET"], name="graph"),
        Route("/navigate", navigate_page, methods=["GET"], name="navigate"),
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
