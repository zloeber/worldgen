from __future__ import annotations

from pathlib import Path

from worldgen.templates import load_template


def test_bundled_template_runtime_path_is_a_real_file(tmp_path: Path) -> None:
    path = Path(load_template(tmp_path, "home-infrastructure")["resolution"]["path"])
    assert path.is_file()


def test_bundled_template_persisted_path_is_package_relative(tmp_path: Path) -> None:
    from worldgen import templates

    resolution = load_template(tmp_path, "home-infrastructure")["resolution"]
    assert templates._portable_path(resolution) == "bundled_templates/home-infrastructure/1.0.0/template.json"
