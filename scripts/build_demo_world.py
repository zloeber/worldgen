#!/usr/bin/env python3
"""Build the checked-in demo World Package from the synthetic home-lab fixture.

The flow mirrors ``tests/test_home_infra_e2e.py``: characterize and accept, apply and accept the
``home-infrastructure`` template, discover and accept the "Plex group" construct, then compile the Context
for the Plex/NAS restore task. Nothing here adds domain logic; it only drives the existing CLI.

Usage:
    uv run python scripts/build_demo_world.py                 # regenerate examples/demo-world/
    uv run python scripts/build_demo_world.py --dest DIR      # build somewhere else
    uv run python scripts/build_demo_world.py --check         # fail if committed demo drifts
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from click.testing import CliRunner  # noqa: E402

from home_infra import FIXTURE_DIR, NOW, build_home_infra_world  # noqa: E402
from worldgen.cli import main as cli_main  # noqa: E402
from worldgen.contracts import validate_world  # noqa: E402
from worldgen.indexer import rebuild_index  # noqa: E402

TASK = "Plex is down: restore the media library from the NAS backup"
DEFAULT_DEST = ROOT / "examples" / "demo-world"
INDEX_RELATIVE = Path("indexes") / "sqlite" / "world.db"
MODEL_ENV = ("WORLDGEN_MODEL", "WORLDGEN_MODEL_API_BASE", "OLLAMA_API_BASE", "OPENAI_API_BASE")
CLI_ENV = {name: "" for name in MODEL_ENV}


def _refuse_if_model_configured() -> None:
    configured = [name for name in MODEL_ENV if os.environ.get(name)]
    if configured:
        raise SystemExit(f"demo builder must be deterministic; unset: {', '.join(configured)}")


def _cli(*args: str) -> str:
    result = CliRunner().invoke(cli_main, list(args), env=CLI_ENV)
    if result.exit_code != 0:
        raise RuntimeError(f"worldgen {' '.join(args)} failed:\n{result.output}")
    return result.output


def _json(*args: str) -> Any:
    return json.loads(_cli(*args))


def _prepare_for_git(world: Path) -> None:
    """Make the layout survive a git clone.

    Git does not track empty directories, but ``validate_world`` requires several of them. Write a ``.gitkeep``
    into every empty directory, and re-include ``sources/raw/.gitkeep`` past the world's default raw-source ignore.
    """
    for directory in sorted(p for p in world.rglob("*") if p.is_dir()):
        if not any(directory.iterdir()):
            (directory / ".gitkeep").write_text("", encoding="utf-8")
    (world / ".gitignore").write_text("sources/raw/*\n!sources/raw/.gitkeep\n", encoding="utf-8")


def build_demo(dest: Path) -> Path:
    """Build the demo World at ``dest`` (must not exist) and return its path."""
    _refuse_if_model_configured()
    previous = os.environ.get("WORLDGEN_FIXED_TIME")
    os.environ["WORLDGEN_FIXED_TIME"] = NOW
    try:
        world = build_home_infra_world(dest)
        path = str(world)

        proposed = _json("characterize", path, "--answers-json", str(FIXTURE_DIR / "answers.json"))
        _cli("review", "accept", path, proposed["proposal_id"], "--note", "reviewed")

        applied = _json("template", "apply", path, "home-infrastructure")
        _cli("review", "accept", path, applied["proposal_id"])

        _json("constructs", "discover", path)
        listed = _json("constructs", "list", path)
        plex_group = next(row for row in listed if row["label"] == "Plex group")
        _cli("review", "accept", path, plex_group["id"])

        _json("context", "compile", path, TASK)
        rebuild_index(world)

        _prepare_for_git(world)
        errors = validate_world(world)
        if errors:
            raise RuntimeError(f"demo World failed validation: {errors}")
        return world
    finally:
        if previous is None:
            os.environ.pop("WORLDGEN_FIXED_TIME", None)
        else:
            os.environ["WORLDGEN_FIXED_TIME"] = previous


def _files(root: Path) -> set[str]:
    return {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}


def _db_dump(db: Path) -> str:
    connection = sqlite3.connect(db)
    try:
        return "\n".join(connection.iterdump())
    finally:
        connection.close()


def compare(fresh: Path, committed: Path) -> list[str]:
    """Return human-readable differences. The SQLite index is compared by logical dump, not raw bytes."""
    if not committed.exists():
        return [f"missing committed demo: {committed}"]
    fresh_files, committed_files = _files(fresh), _files(committed)
    problems = [f"missing from committed: {p}" for p in sorted(fresh_files - committed_files)]
    problems += [f"unexpected in committed: {p}" for p in sorted(committed_files - fresh_files)]
    for rel in sorted(fresh_files & committed_files):
        if rel == INDEX_RELATIVE.as_posix():
            if _db_dump(fresh / rel) != _db_dump(committed / rel):
                problems.append(f"index rows differ: {rel}")
        elif (fresh / rel).read_bytes() != (committed / rel).read_bytes():
            problems.append(f"content differs: {rel}")
    return problems


def _rebuild_in_place(dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    staging = dest.parent / f".{dest.name}.staging"
    if staging.exists():
        shutil.rmtree(staging)
    try:
        build_demo(staging)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    if dest.exists():
        shutil.rmtree(dest)
    staging.rename(dest)


def _check(dest: Path) -> int:
    with tempfile.TemporaryDirectory() as tmp:
        fresh = build_demo(Path(tmp) / "demo-world")
        problems = compare(fresh, dest)
    if problems:
        print("demo world drift detected; run `task demo:rebuild` and commit the result:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    print(f"demo world up to date: {dest}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="World directory to write or check.")
    parser.add_argument("--check", action="store_true", help="Fail if the committed demo differs from a fresh build.")
    args = parser.parse_args(argv)
    dest = args.dest.resolve()
    if args.check:
        return _check(dest)
    _rebuild_in_place(dest)
    print(f"wrote demo world: {dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
