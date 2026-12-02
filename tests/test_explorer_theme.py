from __future__ import annotations

import re
from pathlib import Path

import pytest

pytest.importorskip("starlette")
pytest.importorskip("jinja2")
pytest.importorskip("httpx")

from starlette.testclient import TestClient

from home_infra import build_home_infra_world
from worldgen.explorer_app import STATIC_DIR, create_app


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(build_home_infra_world(tmp_path / "world")))


def test_pages_load_theme_script_before_styles_paint(client: TestClient) -> None:
    head = client.get("/").text.split("</head>")[0]
    assert re.search(r'<script src="/static/theme\.js\?v=[0-9a-f]{10}"></script>', head)


def test_assets_are_versioned_so_stale_caches_cannot_mix_old_css_with_new_js(client: TestClient) -> None:
    html = client.get("/").text
    css = re.search(r'href="/static/app\.css\?v=([0-9a-f]{10})"', html)
    js = re.search(r'src="/static/theme\.js\?v=([0-9a-f]{10})"', html)
    assert css and js and css.group(1) == js.group(1)
    # the query string must not break static serving
    assert client.get(f"/static/app.css?v={css.group(1)}").status_code == 200


def test_asset_version_changes_with_content(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from worldgen import explorer_app

    (tmp_path / "app.css").write_text("a", encoding="utf-8")
    (tmp_path / "theme.js").write_text("b", encoding="utf-8")
    monkeypatch.setattr(explorer_app, "STATIC_DIR", tmp_path)
    first = explorer_app._asset_version()
    assert first == explorer_app._asset_version()
    (tmp_path / "app.css").write_text("changed", encoding="utf-8")
    assert explorer_app._asset_version() != first


def test_pages_have_accessible_theme_toggle(client: TestClient) -> None:
    html = client.get("/").text
    button = re.search(r"<button[^>]*id=\"theme-toggle\"[^>]*>", html)
    assert button, "theme toggle button missing"
    assert 'type="button"' in button.group(0)  # must not submit forms
    assert "aria-pressed=" in button.group(0)


def test_theme_script_is_served(client: TestClient) -> None:
    response = client.get("/static/theme.js")
    assert response.status_code == 200
    assert "data-theme" in response.text
    assert "localStorage" in response.text
    assert "prefers-color-scheme" in response.text


def test_css_defines_a_dark_palette() -> None:
    css = (STATIC_DIR / "app.css").read_text(encoding="utf-8")
    assert ':root[data-theme="dark"]' in css
    assert "color-scheme: dark" in css


def test_css_colors_come_from_variables() -> None:
    """Every hard-coded color lives in a palette block so both themes stay complete."""
    css = (STATIC_DIR / "app.css").read_text(encoding="utf-8")
    without_palettes = re.sub(r":root(?:\[data-theme=\"dark\"\])?\s*\{[^}]*\}", "", css)
    assert re.findall(r"#[0-9a-fA-F]{3,8}\b", without_palettes) == []


def test_dark_palette_overrides_every_light_variable() -> None:
    css = (STATIC_DIR / "app.css").read_text(encoding="utf-8")
    light = re.search(r":root\s*\{([^}]*)\}", css)
    dark = re.search(r':root\[data-theme="dark"\]\s*\{([^}]*)\}', css)
    assert light and dark
    names = lambda block: set(re.findall(r"(--[\w-]+)\s*:", block))  # noqa: E731
    assert names(light.group(1)) <= names(dark.group(1))
