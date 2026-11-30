from __future__ import annotations

import sys
from pathlib import Path

import pytest
from click.testing import CliRunner

from worldgen.cli import main


def test_explore_ui_help_lists_options() -> None:
    result = CliRunner().invoke(main, ["explore-ui", "--help"])
    assert result.exit_code == 0
    for text in ("--host", "--port", "--open", "--no-open", "127.0.0.1", "8765"):
        assert text in result.output


def test_explore_command_unchanged() -> None:
    result = CliRunner().invoke(main, ["explore", "--help"])
    assert result.exit_code == 0
    assert "summary" in result.output and "--host" not in result.output


def test_explore_ui_starts_uvicorn(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("uvicorn")
    pytest.importorskip("starlette")
    pytest.importorskip("jinja2")
    import uvicorn

    from home_infra import build_home_infra_world

    world = build_home_infra_world(tmp_path / "world")
    calls: list[tuple] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append((app, kw)))
    result = CliRunner().invoke(main, ["explore-ui", str(world), "--port", "9123", "--no-open"])
    assert result.exit_code == 0, result.output
    assert "http://127.0.0.1:9123/" in result.output
    ((app, kwargs),) = calls
    assert kwargs["host"] == "127.0.0.1" and kwargs["port"] == 9123
    assert app.state.world_path == world


def test_explore_ui_open_flag_opens_browser(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("uvicorn")
    pytest.importorskip("starlette")
    pytest.importorskip("jinja2")
    import threading

    import uvicorn

    from home_infra import build_home_infra_world

    world = build_home_infra_world(tmp_path / "world")
    started: list[tuple] = []

    class FakeTimer:
        def __init__(self, delay, fn, args=()):
            started.append((delay, fn, args))

        def start(self) -> None:
            pass

    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: None)
    monkeypatch.setattr(threading, "Timer", FakeTimer)
    result = CliRunner().invoke(main, ["explore-ui", str(world), "--open"])
    assert result.exit_code == 0, result.output
    assert started and started[0][2] == ("http://127.0.0.1:8765/",)


def test_explore_ui_rejects_non_world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pytest.importorskip("uvicorn")
    pytest.importorskip("starlette")
    pytest.importorskip("jinja2")
    result = CliRunner().invoke(main, ["explore-ui", str(tmp_path / "missing")])
    assert result.exit_code != 0
    assert "not a World" in result.output


def test_explore_ui_reports_missing_extra(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(
        sys.modules, "worldgen.explorer_app", None
    )  # makes `from .explorer_app import ...` raise ImportError
    result = CliRunner().invoke(main, ["explore-ui", str(tmp_path)])
    assert result.exit_code != 0
    assert "worldgen[explorer]" in result.output
