from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("starlette")
pytest.importorskip("jinja2")
pytest.importorskip("httpx")

from starlette.testclient import TestClient

from home_infra import build_home_infra_world, load_answers
from worldgen import review
from worldgen.explorer_app import create_app
from worldgen.utils import read_json


def _snapshot(world: Path) -> dict[str, str]:
    return {
        str(p.relative_to(world)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(world.rglob("*"))
        if p.is_file()
    }


@pytest.fixture
def world(tmp_path: Path) -> Path:
    from worldgen.constructs import propose_constructs, register_construct_handler
    from worldgen.proposals import generate_domain_proposals

    w = build_home_infra_world(tmp_path / "world")
    register_construct_handler()
    propose_constructs(w)
    generate_domain_proposals(w)
    return w


@pytest.fixture
def client(world: Path) -> TestClient:
    return TestClient(create_app(world), follow_redirects=False)


def _proposal(world: Path, proposal_type: str) -> dict:
    for file in sorted((world / "proposals").glob("*.json")):
        record = read_json(file)
        if record.get("proposal_type") == proposal_type:
            return record
    raise AssertionError(proposal_type)


def _status(world: Path, proposal_id: str) -> str:
    return read_json(world / "proposals" / f"{proposal_id}.json")["status"]


# --- proposals: read-only GETs ----------------------------------------------------------------------


def test_proposals_list_shows_all_with_links_and_status_filter(client: TestClient, world: Path) -> None:
    from worldgen.explorer_query import list_proposals

    rows = list_proposals(world)
    assert rows
    response = client.get("/proposals")
    assert response.status_code == 200
    for row in rows:
        assert f'href="/proposals/{row["id"]}"' in response.text
    accepted = client.get("/proposals", params={"status": "accepted"})
    assert accepted.status_code == 200
    assert f'href="/proposals/{rows[0]["id"]}"' not in accepted.text
    assert "No proposals" in accepted.text
    proposed = client.get("/proposals", params={"status": "proposed"})
    assert f'href="/proposals/{rows[0]["id"]}"' in proposed.text


def test_proposal_detail_shows_rationale_evidence_and_buttons(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    response = client.get(f"/proposals/{record['id']}")
    assert response.status_code == 200
    text = response.text
    assert record["title"] in text
    assert record["approach"] in text
    for evidence_id in record["evidence_ids"]:
        assert f'href="/records/{evidence_id}"' in text
    assert "Canonical record" in text
    assert f'action="/proposals/{record["id"]}/accept"' in text
    assert f'action="/proposals/{record["id"]}/reject"' in text
    assert 'method="post"' in text
    assert "Accept proposal" in text
    assert "Reject proposal" in text
    assert 'name="note"' in text


def test_construct_proposal_detail_links_to_construct_view(client: TestClient, world: Path) -> None:
    record = _proposal(world, "semantic_construct")
    response = client.get(f"/proposals/{record['id']}")
    assert response.status_code == 200
    assert f'href="/constructs/{record["id"]}"' in response.text


def test_decided_proposal_has_no_review_buttons(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    review.reject_proposal(world, record["id"], decision_note="not useful <b>")
    response = client.get(f"/proposals/{record['id']}")
    assert response.status_code == 200
    assert "Accept proposal" not in response.text
    assert "/reject" not in response.text
    assert "not useful &lt;b&gt;" in response.text


def test_proposal_detail_unknown_is_404(client: TestClient) -> None:
    assert client.get("/proposals/does-not-exist").status_code == 404
    assert client.get("/proposals/..%2Fworld").status_code == 404
    assert client.get("/proposals/e-plex").status_code == 404  # entity, not a proposal


def test_get_routes_do_not_mutate_world(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    client.post("/contexts/compile", data={"purpose": "plex"})
    before = _snapshot(world)
    context_id = read_json(next((world / "contexts").glob("*.json")))["id"]
    for path in [
        "/proposals",
        "/proposals?status=proposed",
        f"/proposals/{record['id']}",
        f"/proposals/{record['id']}/accept",
        "/contexts",
        "/contexts/compile",
        f"/contexts/{context_id}",
    ]:
        client.get(path)
    assert _snapshot(world) == before


def test_mutation_routes_reject_get(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    assert client.get(f"/proposals/{record['id']}/accept").status_code == 405
    assert client.get(f"/proposals/{record['id']}/reject").status_code == 405
    assert _status(world, record["id"]) == "proposed"


# --- proposals: POST mutations ----------------------------------------------------------------------


def test_post_accept_changes_status_and_records_note(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    response = client.post(f"/proposals/{record['id']}/accept", data={"note": "looks right"})
    assert response.status_code == 303
    assert response.headers["location"] == f"/proposals/{record['id']}"
    saved = read_json(world / "proposals" / f"{record['id']}.json")
    assert saved["status"] == "accepted"
    assert saved["decision"]["note"] == "looks right"


def test_post_reject_changes_status_without_note(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    response = client.post(f"/proposals/{record['id']}/reject")
    assert response.status_code == 303
    saved = read_json(world / "proposals" / f"{record['id']}.json")
    assert saved["status"] == "rejected"
    assert saved["decision"]["note"] is None


def test_post_accept_blank_note_is_none(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    client.post(f"/proposals/{record['id']}/accept", data={"note": "   "})
    assert read_json(world / "proposals" / f"{record['id']}.json")["decision"]["note"] is None


def test_post_accept_runs_typed_handler_for_construct(client: TestClient, world: Path) -> None:
    record = _proposal(world, "semantic_construct")
    response = client.post(f"/proposals/{record['id']}/accept")
    assert response.status_code == 303
    assert _status(world, record["id"]) == "accepted"
    follow = client.get(response.headers["location"])
    assert "accepted" in follow.text


def test_post_accept_characterization_applies_definition(client: TestClient, world: Path) -> None:
    from worldgen.characterize import propose_characterization

    proposal_id = propose_characterization(world, load_answers())
    assert read_json(world / "world.json").get("definition") is None
    assert client.post(f"/proposals/{proposal_id}/accept").status_code == 303
    assert read_json(world / "world.json").get("definition")


def test_post_twice_is_conflict_and_does_not_change_decision(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    client.post(f"/proposals/{record['id']}/accept", data={"note": "first"})
    before = _snapshot(world)
    response = client.post(f"/proposals/{record['id']}/reject", data={"note": "second"})
    assert response.status_code == 409
    assert "status is" in response.text
    assert _snapshot(world) == before


def test_post_unknown_or_invalid_proposal_is_404(client: TestClient, world: Path) -> None:
    before = _snapshot(world)
    assert client.post("/proposals/does-not-exist/accept").status_code == 404
    assert client.post("/proposals/..%2Fworld/accept").status_code == 404
    assert client.post("/proposals/e-plex/reject").status_code == 404
    assert _snapshot(world) == before


def test_post_handler_failure_leaves_proposal_unchanged(client: TestClient, world: Path) -> None:
    record = _proposal(world, "semantic_construct")
    path = world / "proposals" / f"{record['id']}.json"
    broken = {**record, "body": {**record["body"], "member_entity_ids": ["e-missing"]}}
    from worldgen.utils import write_json

    write_json(path, broken)
    before = _snapshot(world)
    response = client.post(f"/proposals/{record['id']}/accept")
    assert response.status_code == 409
    assert _snapshot(world) == before


def test_post_oversized_form_is_rejected(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    response = client.post(f"/proposals/{record['id']}/accept", data={"note": "x" * 100_000})
    assert response.status_code == 413
    assert _status(world, record["id"]) == "proposed"


def test_post_cross_origin_is_forbidden(client: TestClient, world: Path) -> None:
    record = _proposal(world, "organizational_structure")
    url = f"/proposals/{record['id']}/accept"
    assert client.post(url, headers={"Origin": "http://evil.example"}).status_code == 403
    assert client.post(url, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert _status(world, record["id"]) == "proposed"
    ok = client.post(url, headers={"Origin": "http://testserver", "Sec-Fetch-Site": "same-origin"})
    assert ok.status_code == 303
    assert _status(world, record["id"]) == "accepted"


# --- contexts ---------------------------------------------------------------------------------------


def test_contexts_empty_list_and_form(client: TestClient) -> None:
    response = client.get("/contexts")
    assert response.status_code == 200
    assert "No contexts" in response.text
    assert 'action="/contexts/compile"' in response.text
    assert 'name="purpose"' in response.text
    assert 'name="entity_ids"' in response.text
    assert 'name="max_entities"' in response.text
    assert 'name="max_assertions"' in response.text
    assert client.get("/contexts/compile").status_code == 200


def test_compile_creates_context_files_and_redirects(client: TestClient, world: Path) -> None:
    response = client.post("/contexts/compile", data={"purpose": "Debug the Plex media server"})
    assert response.status_code == 303
    location = response.headers["location"]
    context_id = location.removeprefix("/contexts/")
    assert (world / "contexts" / f"{context_id}.json").is_file()
    assert (world / "contexts" / f"{context_id}.md").is_file()
    record = read_json(world / "contexts" / f"{context_id}.json")
    assert record["purpose"] == "Debug the Plex media server"
    page = client.get(location)
    assert page.status_code == 200
    assert "Debug the Plex media server" in page.text
    assert "# Context: Debug the Plex media server" in page.text  # markdown view
    assert record["entity_ids"][0] in page.text
    listing = client.get("/contexts")
    assert f'href="/contexts/{context_id}"' in listing.text


def test_compile_passes_entity_ids_and_limits(client: TestClient, world: Path) -> None:
    response = client.post(
        "/contexts/compile",
        data={
            "purpose": "storage review",
            "entity_ids": "e-plex, e-nas\ne-plex",
            "max_entities": "2",
            "max_assertions": "3",
        },
    )
    assert response.status_code == 303
    context_id = response.headers["location"].removeprefix("/contexts/")
    record = read_json(world / "contexts" / f"{context_id}.json")
    assert record["compilation"]["input_entity_ids"] == ["e-nas", "e-plex"]
    assert record["compilation"]["limits"] == {"max_entities": 2, "max_assertions": 3}
    assert len(record["entity_ids"]) <= 2
    assert {"e-plex", "e-nas"} <= set(record["entity_ids"])


def test_compile_blank_limits_use_defaults(client: TestClient, world: Path) -> None:
    from worldgen.context import DEFAULT_MAX_ASSERTIONS, DEFAULT_MAX_ENTITIES

    response = client.post("/contexts/compile", data={"purpose": "plex", "max_entities": "", "max_assertions": ""})
    assert response.status_code == 303
    record = read_json(world / "contexts" / f"{response.headers['location'].removeprefix('/contexts/')}.json")
    assert record["compilation"]["limits"] == {
        "max_entities": DEFAULT_MAX_ENTITIES,
        "max_assertions": DEFAULT_MAX_ASSERTIONS,
    }


@pytest.mark.parametrize(
    ("data", "fragment"),
    [
        ({"purpose": "   "}, "purpose"),
        ({}, "purpose"),
        ({"purpose": "plex", "entity_ids": "e-unknown"}, "unknown entity ids"),
        ({"purpose": "plex", "max_entities": "abc"}, "max_entities"),
        ({"purpose": "plex", "max_assertions": "0"}, "max_assertions"),
        ({"purpose": "plex", "max_entities": "-4"}, "max_entities"),
    ],
)
def test_compile_errors_rerender_form_without_writing(
    client: TestClient, world: Path, data: dict, fragment: str
) -> None:
    before = _snapshot(world)
    response = client.post("/contexts/compile", data=data)
    assert response.status_code == 400
    assert fragment in response.text
    assert 'name="purpose"' in response.text
    assert _snapshot(world) == before


def test_compile_error_escapes_and_preserves_input(client: TestClient) -> None:
    response = client.post("/contexts/compile", data={"purpose": "<script>x</script>", "entity_ids": "<bad>"})
    assert response.status_code == 400
    assert "<script>x</script>" not in response.text
    assert "&lt;script&gt;x&lt;/script&gt;" in response.text


def test_compile_cross_origin_is_forbidden(client: TestClient, world: Path) -> None:
    before = _snapshot(world)
    response = client.post("/contexts/compile", data={"purpose": "plex"}, headers={"Origin": "http://evil.example"})
    assert response.status_code == 403
    assert _snapshot(world) == before


def test_context_detail_unknown_is_404(client: TestClient) -> None:
    assert client.get("/contexts/does-not-exist").status_code == 404
    assert client.get("/contexts/..%2Fworld").status_code == 404


def test_context_detail_tolerates_missing_markdown(client: TestClient, world: Path) -> None:
    response = client.post("/contexts/compile", data={"purpose": "plex"})
    context_id = response.headers["location"].removeprefix("/contexts/")
    (world / "contexts" / f"{context_id}.md").unlink()
    page = client.get(f"/contexts/{context_id}")
    assert page.status_code == 200
    assert "Markdown file is missing" in page.text


def test_context_detail_escapes_markdown(client: TestClient, world: Path) -> None:
    response = client.post("/contexts/compile", data={"purpose": "plex"})
    context_id = response.headers["location"].removeprefix("/contexts/")
    (world / "contexts" / f"{context_id}.md").write_text("<script>alert(1)</script>", encoding="utf-8")
    assert "<script>alert(1)</script>" not in client.get(f"/contexts/{context_id}").text


def test_nav_links_to_proposals_and_contexts(client: TestClient) -> None:
    text = client.get("/").text
    assert 'href="/proposals"' in text
    assert 'href="/contexts"' in text
