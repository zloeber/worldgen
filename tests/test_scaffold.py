from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

from click.testing import CliRunner

from worldgen.cli import main
from worldgen.contracts import validate_world
from worldgen.scaffold import REGENERABLE_CORPUS_DIRS, scaffold_world
from worldgen.world import init_world

FIXTURES = Path(__file__).parent / "fixtures"
CLI_ENV = {"WORLDGEN_MODEL": "", "WORLDGEN_MODEL_API_BASE": "", "OLLAMA_API_BASE": "", "OPENAI_API_BASE": ""}


def test_init_world_scaffolds_rebuild_convention(tmp_path: Path) -> None:
    world_path = tmp_path / "world"
    init_world(world_path, name="Fixture World", description="Synthetic data world")

    gitignore = (world_path / ".gitignore").read_text(encoding="utf-8")
    assert "sources/raw/" in gitignore  # raw sources are the ingest input, not regenerable
    for directory in REGENERABLE_CORPUS_DIRS:
        assert f"{directory}/" in gitignore

    rebuild = world_path / "rebuild.sh"
    assert rebuild.exists()
    assert rebuild.stat().st_mode & stat.S_IXUSR  # executable
    script = rebuild.read_text(encoding="utf-8")
    assert script.startswith("#!/usr/bin/env bash")
    assert "--refresh" in script
    assert "sources/manifests/*.json" in script  # manifests must go, or idempotent ingest skips everything
    for directory in REGENERABLE_CORPUS_DIRS:
        assert directory in script


def test_scaffold_world_is_idempotent(tmp_path: Path) -> None:
    world_path = tmp_path / "world"
    world_path.mkdir()
    first = scaffold_world(world_path)
    marker = (world_path / "rebuild.sh").read_text(encoding="utf-8")
    second = scaffold_world(world_path)
    assert first == second
    assert (world_path / "rebuild.sh").read_text(encoding="utf-8") == marker


def test_rebuild_script_restores_corpus_from_tracked_raw_sources(tmp_path: Path) -> None:
    """End-to-end: ingest, wipe the corpus via rebuild.sh, verify the World comes back."""
    if shutil.which("bash") is None or shutil.which("python3") is None:
        import pytest

        pytest.skip("rebuild.sh needs bash and python3")

    runner = CliRunner()
    world_path = tmp_path / "world"
    init_world(world_path, name="Fixture World", description="Synthetic data world")

    ingest = runner.invoke(
        main,
        [
            "ingest",
            str(world_path),
            "chatgpt_export",
            str(FIXTURES / "chatgpt_export"),
            "--source-name",
            "chatgpt fixture",
            "--origin",
            "fixture://chatgpt",
        ],
        env=CLI_ENV,
    )
    assert ingest.exit_code == 0, ingest.output
    assert json.loads(ingest.output)["observations"] > 0

    # Record corpus state, then wipe everything rebuild.sh is responsible for rebuilding.
    # The manifests stay: they are the record of what to re-ingest, and rebuild.sh
    # snapshots them before wiping (ingest is idempotent by content hash, so wiping
    # the corpus alone would make ingest skip everything).
    observations_before = sorted(p.name for p in (world_path / "observations").glob("*.json"))
    assert observations_before
    manifests_before = sorted(p.name for p in (world_path / "sources" / "manifests").glob("*.json"))
    assert manifests_before
    for directory in REGENERABLE_CORPUS_DIRS:
        shutil.rmtree(world_path / directory)
        (world_path / directory).mkdir(parents=True)
    (world_path / "sources" / "ingest-log.jsonl").write_text("", encoding="utf-8")

    # The worldgen binary is not installed in the test env; point the script at it.
    worldgen_bin = tmp_path / "worldgen-bin.sh"
    worldgen_bin.write_text('#!/usr/bin/env bash\nexec uv run worldgen "$@"\n', encoding="utf-8")
    worldgen_bin.chmod(worldgen_bin.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    env = dict(os.environ, WORLDGEN_BIN=str(worldgen_bin), PATH=os.environ["PATH"])
    result = subprocess.run(
        ["bash", str(world_path / "rebuild.sh")],
        cwd=world_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Rebuild complete" in result.stdout

    observations_after = sorted(p.name for p in (world_path / "observations").glob("*.json"))
    assert observations_after == observations_before
    manifests = sorted(p.name for p in (world_path / "sources" / "manifests").glob("*.json"))
    assert len(manifests) == 1
    assert validate_world(world_path) == []

    # Re-running is safe: the corpus comes back identical.
    rerun = subprocess.run(
        ["bash", str(world_path / "rebuild.sh"), "--refresh"],
        cwd=world_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert rerun.returncode == 0, rerun.stdout + rerun.stderr
    assert sorted(p.name for p in (world_path / "observations").glob("*.json")) == observations_before
