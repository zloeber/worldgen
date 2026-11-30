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


@pytest.mark.parametrize("path", ["/graph", "/constructs", "/sources", "/proposals", "/context", "/recipes"])
def test_placeholder_sections_return_200(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert "next slice" in response.text


def test_get_routes_do_not_mutate_world(client: TestClient, world: Path) -> None:
    record = search(world, "", kinds=["Entity"])[0]
    before = _snapshot(world)
    for path in [
        "/",
        "/knowledge",
        "/knowledge?q=router&kinds=Entity&status=accepted",
        f"/records/{record['id']}",
        "/graph",
        "/constructs",
        "/sources",
        "/proposals",
        "/context",
        "/recipes",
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
