from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("starlette")
pytest.importorskip("jinja2")
pytest.importorskip("httpx")

from starlette.testclient import TestClient

from home_infra import build_home_infra_world
from worldgen.explorer_app import create_app
from worldgen.explorer_query import search


def _snapshot(world: Path) -> dict[str, str]:
    return {
        str(p.relative_to(world)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(world.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def world(tmp_path: Path) -> Path:
    return build_home_infra_world(tmp_path / "world")


@pytest.fixture
def client(world: Path) -> TestClient:
    return TestClient(create_app(world))


def test_app_state_holds_world_path(world: Path) -> None:
    app = create_app(world)
    assert app.state.world_path == world


def test_overview_renders_world_summary(client: TestClient) -> None:
    response = client.get("/")
    assert response.status_code == 200
    assert "Home Lab" in response.text
    assert "Entity" in response.text
    assert "/knowledge" in response.text
    assert "/static/app.css" in response.text


def test_static_css_served(client: TestClient) -> None:
    response = client.get("/static/app.css")
    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]


def test_knowledge_lists_records(client: TestClient, world: Path) -> None:
    response = client.get("/knowledge")
    assert response.status_code == 200
    first = search(world, "")[0]
    assert first["id"] in response.text


def test_knowledge_filters_by_query_kind_and_status(client: TestClient, world: Path) -> None:
    expected = search(world, "", kinds=["Entity"])
    assert expected
    response = client.get("/knowledge", params={"kinds": "Entity"})
    assert response.status_code == 200
    assert expected[0]["id"] in response.text
    other = next(r for r in search(world, "") if r["kind"] != "Entity")
    assert f"/records/{other['id']}" not in response.text

    none = client.get("/knowledge", params={"q": "zzz-no-such-thing-zzz"})
    assert none.status_code == 200
    assert "No matching records" in none.text

    status = expected[0]["status"]
    filtered = client.get("/knowledge", params={"kinds": "Entity", "status": status})
    assert filtered.status_code == 200
    assert f"/records/{expected[0]['id']}" in filtered.text


def test_knowledge_escapes_query(client: TestClient) -> None:
    response = client.get("/knowledge", params={"q": "<script>alert(1)</script>"})
    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in response.text


def test_record_detail_shows_canonical_json(client: TestClient, world: Path) -> None:
    record = search(world, "", kinds=["Entity"])[0]
    response = client.get(f"/records/{record['id']}")
    assert response.status_code == 200
    assert record["id"] in response.text
    assert record["kind"] in response.text


def test_record_detail_unknown_is_404(client: TestClient) -> None:
    assert client.get("/records/does-not-exist").status_code == 404
    assert client.get("/records/..%2Fworld.json").status_code == 404


def test_recipes_page_lists_catalog_and_history(client: TestClient, world: Path) -> None:
    from worldgen.utils import write_json

    write_json(
        world / "recipes" / "executions" / "recipe-exec-older.json",
        {
            "execution_id": "recipe-exec-older",
            "recipe_id": "seed-foundation",
            "recipe_version": "1.0.0",
            "status": "completed",
            "started_at": "2026-01-01T00:00:00Z",
            "proposed_mutations": ["world.json"],
        },
    )
    write_json(
        world / "recipes" / "executions" / "recipe-exec-newer.json",
        {
            "execution_id": "recipe-exec-newer",
            "recipe_id": "ingest-source",
            "status": "failed",
            "started_at": "2026-02-01T00:00:00Z",
            "failure": "boom <b>bad</b>",
        },
    )
    response = client.get("/recipes")
    assert response.status_code == 200
    text = response.text
    assert "seed-foundation" in text
    assert "compile-context" in text
    assert "implemented" in text and "planned" in text
    assert text.index("recipe-exec-newer") < text.index("recipe-exec-older")
    assert "boom &lt;b&gt;bad&lt;/b&gt;" in text
    assert "<form" not in text
    assert client.post("/recipes").status_code == 405


def test_recipes_page_empty_history(client: TestClient) -> None:
    response = client.get("/recipes")
    assert response.status_code == 200
    assert "No recipe executions recorded yet." in response.text


def test_get_routes_do_not_mutate_world(client: TestClient, world: Path) -> None:
    record = search(world, "", kinds=["Entity"])[0]
    before = _snapshot(world)
    for path in [
        "/",
        "/knowledge",
        "/knowledge?q=router&kinds=Entity&status=accepted",
        f"/records/{record['id']}",
        "/graph",
        "/graph?focus_id=e-plex&hops=2",
        "/api/neighborhood?focus_id=e-plex&include_co_occurrence=true",
        "/constructs",
        "/constructs?status=proposed",
        "/sources",
        "/sources/src-runbook",
        "/proposals",
        "/contexts",
        "/recipes",
        "/navigate",
        "/navigate?op=locate&q=NAS",
    ]:
        client.get(path)
    assert _snapshot(world) == before


def test_non_get_methods_not_allowed(client: TestClient) -> None:
    assert client.post("/knowledge").status_code == 405


def test_create_app_requires_world(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        create_app(tmp_path / "missing")


def test_overview_renders_definition_foundation_and_questions(world: Path) -> None:
    from worldgen.utils import read_json, write_json

    data = read_json(world / "world.json")
    data["definition"] = {"purpose": "Track <home> infra", "scope": {"in": ["network", "storage"]}}
    data["foundation"] = {"open_questions": ["Which NAS holds backups?"]}
    write_json(world / "world.json", data)
    response = TestClient(create_app(world)).get("/")
    assert response.status_code == 200
    assert "Track &lt;home&gt; infra" in response.text
    assert "storage" in response.text
    assert "Which NAS holds backups?" in response.text


def _ids(items: list[dict]) -> set[str]:
    return {item["id"] for item in items}


def test_graph_page_loads_without_focus(client: TestClient) -> None:
    response = client.get("/graph")
    assert response.status_code == 200
    assert 'name="focus_id"' in response.text
    assert "/static/htmx.min.js" in response.text
    assert client.get("/static/graph.js").status_code == 200
    assert client.get("/static/htmx.min.js").status_code == 200


def test_graph_page_with_focus_lists_nodes_linking_to_records(client: TestClient) -> None:
    response = client.get("/graph", params={"focus_id": "e-plex"})
    assert response.status_code == 200
    assert "/records/e-nas" in response.text
    assert "/api/neighborhood?" in response.text
    assert "/static/graph.js" in response.text
    assert "focus_id=e-plex" in response.text


def test_graph_page_unknown_focus_is_404(client: TestClient) -> None:
    assert client.get("/graph", params={"focus_id": "nope"}).status_code == 404


def test_neighborhood_api_defaults_skip_co_occurrence(client: TestClient) -> None:
    response = client.get("/api/neighborhood", params={"focus_id": "e-backup"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    data = response.json()
    assert data["focus_id"] == "e-backup"
    assert data["hops"] == 1
    assert "r-backup-proxmox-co" not in _ids(data["edges"])
    assert all(e["relationship_basis"] != "co_occurrence" for e in data["edges"])
    opted = client.get("/api/neighborhood", params={"focus_id": "e-backup", "include_co_occurrence": "true"}).json()
    assert "r-backup-proxmox-co" in _ids(opted["edges"])


def test_neighborhood_api_respects_hops_and_caps(client: TestClient) -> None:
    one = _ids(client.get("/api/neighborhood", params={"focus_id": "e-plex"}).json()["nodes"])
    two = _ids(client.get("/api/neighborhood", params={"focus_id": "e-plex", "hops": 2}).json()["nodes"])
    assert one < two
    capped = client.get("/api/neighborhood", params={"focus_id": "e-plex", "max_nodes": 2}).json()
    assert len(capped["nodes"]) == 2
    assert capped["truncated"] is True
    edge_capped = client.get("/api/neighborhood", params={"focus_id": "e-plex", "max_edges": 1}).json()
    assert len(edge_capped["edges"]) == 1
    assert edge_capped["truncated"] is True
    huge = client.get("/api/neighborhood", params={"focus_id": "e-plex", "hops": 99, "max_nodes": 10**9}).json()
    assert huge["hops"] == 3


def test_neighborhood_api_bad_requests(client: TestClient) -> None:
    assert client.get("/api/neighborhood").status_code == 400
    assert client.get("/api/neighborhood", params={"focus_id": ""}).status_code == 400
    assert client.get("/api/neighborhood", params={"focus_id": "e-plex", "hops": "x"}).status_code == 400
    assert client.get("/api/neighborhood", params={"focus_id": "e-plex", "max_nodes": "x"}).status_code == 400
    missing = client.get("/api/neighborhood", params={"focus_id": "nope"})
    assert missing.status_code == 404
    assert "error" in missing.json()
    assert client.post("/api/neighborhood", params={"focus_id": "e-plex"}).status_code == 405


@pytest.fixture
def construct_world(world: Path) -> Path:
    from worldgen.constructs import propose_constructs, register_construct_handler

    register_construct_handler()
    assert propose_constructs(world)
    return world


@pytest.fixture
def construct_client(construct_world: Path) -> TestClient:
    return TestClient(create_app(construct_world))


def test_constructs_list_links_to_detail(construct_client: TestClient, construct_world: Path) -> None:
    from worldgen.explorer_query import list_constructs

    rows = list_constructs(construct_world)
    assert rows
    response = construct_client.get("/constructs")
    assert response.status_code == 200
    for row in rows:
        assert f"/constructs/{row['id']}" in response.text
        assert row["label"] in response.text
    assert "deterministic" in response.text


def test_constructs_list_filters_by_status(construct_client: TestClient, construct_world: Path) -> None:
    from worldgen.explorer_query import list_constructs

    rows = list_constructs(construct_world)
    assert all(r["status"] == "proposed" for r in rows)
    proposed = construct_client.get("/constructs", params={"status": "proposed"})
    assert f"/constructs/{rows[0]['id']}" in proposed.text
    accepted = construct_client.get("/constructs", params={"status": "accepted"})
    assert accepted.status_code == 200
    assert f"/constructs/{rows[0]['id']}" not in accepted.text
    assert "No constructs" in accepted.text


def test_constructs_list_empty_world(client: TestClient) -> None:
    response = client.get("/constructs")
    assert response.status_code == 200
    assert "No constructs" in response.text


def test_construct_detail_shows_members_evidence_overlaps_method(
    construct_client: TestClient, construct_world: Path
) -> None:
    from worldgen.explorer_query import get_record, list_constructs

    rows = list_constructs(construct_world)
    row = next(r for r in rows if get_record(construct_world, r["id"])["body"]["overlaps"])
    body = get_record(construct_world, row["id"])["body"]
    response = construct_client.get(f"/constructs/{row['id']}")
    assert response.status_code == 200
    text = response.text
    assert body["label"] in text
    assert body["discovery_method"] in text
    assert body["basis"] in text
    for entity_id in body["member_entity_ids"]:
        assert f'href="/records/{entity_id}"' in text
    for evidence_id in body["supporting_evidence_ids"]:
        assert f'href="/records/{evidence_id}"' in text
    for overlap in body["overlaps"]:
        assert f'href="/constructs/{overlap["construct_id"]}"' in text
        for entity_id in overlap["shared_entity_ids"]:
            assert f'href="/records/{entity_id}"' in text
    assert "Canonical record" in text


def test_construct_detail_unknown_or_not_a_construct_is_404(construct_client: TestClient) -> None:
    assert construct_client.get("/constructs/does-not-exist").status_code == 404
    assert construct_client.get("/constructs/e-plex").status_code == 404  # an entity, not a construct
    assert construct_client.get("/constructs/..%2Fworld.json").status_code == 404


def test_sources_list_and_detail(client: TestClient, world: Path) -> None:
    from worldgen.explorer_query import list_sources

    rows = list_sources(world)
    assert len(rows) == 2
    response = client.get("/sources")
    assert response.status_code == 200
    for row in rows:
        assert f'href="/sources/{row["id"]}"' in response.text
        assert row["title"] in response.text
    detail = client.get("/sources/src-runbook")
    assert detail.status_code == 200
    assert "Sysadmin runbook" in detail.text
    assert "fixture://home-infra/runbook" in detail.text
    assert "notes" in detail.text
    assert "Canonical record" in detail.text


def test_source_detail_unknown_or_not_a_source_is_404(client: TestClient) -> None:
    assert client.get("/sources/does-not-exist").status_code == 404
    assert client.get("/sources/e-plex").status_code == 404  # an entity, not a source
    assert client.get("/sources/..%2Fworld.json").status_code == 404


def test_construct_and_source_views_escape_html(construct_world: Path) -> None:
    from worldgen.explorer_query import list_constructs
    from worldgen.utils import read_json, write_json

    manifest = construct_world / "sources" / "manifests" / "src-runbook.json"
    data = read_json(manifest)
    data["display_name"] = "<script>alert(1)</script>"
    write_json(manifest, data)
    row = list_constructs(construct_world)[0]
    path = construct_world / "proposals" / f"{row['id']}.json"
    proposal = read_json(path)
    proposal["body"]["label"] = "<img src=x onerror=alert(1)>"
    write_json(path, proposal)
    c = TestClient(create_app(construct_world))
    for url in ("/sources", "/sources/src-runbook", "/constructs", f"/constructs/{row['id']}"):
        text = c.get(url).text
        assert "<script>alert(1)</script>" not in text
        assert "<img src=x" not in text


def test_construct_and_source_gets_do_not_mutate_world(construct_client: TestClient, construct_world: Path) -> None:
    from worldgen.explorer_query import list_constructs

    ids = [r["id"] for r in list_constructs(construct_world)]
    before = _snapshot(construct_world)
    for path in ["/constructs", "/constructs?status=proposed", "/sources", "/sources/src-inventory"] + [
        f"/constructs/{i}" for i in ids
    ]:
        assert construct_client.get(path).status_code == 200
    assert _snapshot(construct_world) == before
    assert construct_client.post("/constructs").status_code == 405
    assert construct_client.post("/sources").status_code == 405
