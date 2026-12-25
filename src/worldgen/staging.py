"""Staged-write strategy for recipe mutation safety.

Recipe operations may touch several canonical files. Without staging, a failure
mid-operation leaves a partially mutated World. ``staged_operation`` collects
every write, validates the result against the World contract, and either commits
atomically (os.replace per file) or rolls back untouched originals.

Filesystem stays canonical: staging is an in-memory overlay over the same JSON
files. No second database, no transaction log. The staged overlay is applied
through ``write_json`` semantics (indent=2, sorted keys, trailing newline) so
committed bytes are identical to direct writes.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .contracts import validate_world
from .utils import read_json, write_json


class StagedWrite:
    """In-memory overlay of JSON file writes, committed atomically or rolled back.

    Usage::

        staged = StagedWrite(world_path)
        staged.write(relative_path, payload)   # buffered
        staged.write(relative_path, payload)   # replaces the buffer
        errors = staged.validate()             # contract-check the overlay
        if not errors:
            staged.commit()
    """

    def __init__(self, world_path: Path) -> None:
        self.world_path = Path(world_path)
        self._buffers: dict[Path, dict[str, Any]] = {}
        self._originals: dict[Path, bytes | None] = {}

    def write(self, relative_path: Path | str, payload: dict[str, Any]) -> None:
        path = self._resolve(relative_path)
        if path not in self._originals:
            self._originals[path] = path.read_bytes() if path.is_file() else None
        self._buffers[path] = payload

    def read(self, relative_path: Path | str) -> dict[str, Any]:
        """Buffered value when staged, otherwise the on-disk record."""
        path = self._resolve(relative_path)
        if path in self._buffers:
            return self._buffers[path]
        if path.is_file():
            return read_json(path)
        raise FileNotFoundError(f"staged file not found: {relative_path}")

    def paths(self) -> list[Path]:
        return sorted(self._buffers)

    def relative_paths(self) -> list[str]:
        return sorted(p.relative_to(self.world_path).as_posix() for p in self._buffers)

    def validate(self) -> list[Any]:
        """Contract-validate the World with staged content overlaid.

        Returns the same ``ValidationError`` list as ``validate_world``. The
        overlay is materialized into a temporary mirror so referential integrity
        sees staged records as canonical.
        """
        import shutil
        import tempfile

        with tempfile.TemporaryDirectory(prefix="worldgen-staged-") as tmp:
            mirror = Path(tmp) / "world"
            shutil.copytree(self.world_path, mirror, dirs_exist_ok=True)
            for path, payload in self._buffers.items():
                target = mirror / path.relative_to(self.world_path)
                write_json(target, payload)
            return validate_world(mirror)

    def commit(self) -> list[str]:
        """Apply buffered writes atomically per file and return committed relative paths.

        Per-file atomicity: each file is written to a temporary sibling and moved
        into place with ``os.replace``. A crash between replaces leaves a mix of
        old and new files — the same exposure a direct multi-file write has — but
        no file is ever half-written.
        """
        committed: list[str] = []
        for path, payload in self._buffers.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(path.suffix + ".staged-tmp")
            import json

            tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            os.replace(tmp, path)
            committed.append(path.relative_to(self.world_path).as_posix())
        return committed

    def rollback(self) -> list[str]:
        """Restore every touched file to its pre-staged state and return the restored paths."""
        restored: list[str] = []
        for path, original in self._originals.items():
            if original is None:
                if path.is_file():
                    path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(original)
            restored.append(path.relative_to(self.world_path).as_posix())
        self._buffers.clear()
        self._originals.clear()
        return restored

    def _resolve(self, relative_path: Path | str) -> Path:
        path = Path(relative_path)
        if path.is_absolute():
            return path
        return self.world_path / path


def staged_operation(world_path: Path, mutate) -> dict[str, Any]:
    """Run ``mutate(staged)`` with staged-write semantics.

    ``mutate`` receives the ``StagedWrite`` and may write records, read buffered
    values, and raise. On success the overlay is contract-validated and committed.
    On validation failure or exception every touched file is restored and the
    error propagates.

    Returns ``{"committed": [...relative paths...], "validation_errors": []}``.
    """
    staged = StagedWrite(world_path)
    try:
        mutate(staged)
        errors = staged.validate()
        if errors:
            staged.rollback()
            raise ValueError(f"staged world failed validation: {errors}")
        committed = staged.commit()
    except Exception:
        staged.rollback()
        raise
    return {"committed": committed, "validation_errors": []}


def snapshot_world(world_path: Path) -> dict[Path, bytes | None]:
    """Byte snapshot of every JSON file under the World, for rollback."""
    snapshot: dict[Path, bytes | None] = {}
    for path in sorted(Path(world_path).rglob("*.json")):
        snapshot[path] = path.read_bytes()
    return snapshot


def restore_snapshot(world_path: Path, snapshot: dict[Path, bytes | None]) -> list[str]:
    """Restore a ``snapshot_world`` result: revert changed files, delete files created since."""
    world_path = Path(world_path)
    restored: list[str] = []
    for path, original in snapshot.items():
        if original is None:
            if path.is_file():
                path.unlink()
                restored.append(path.relative_to(world_path).as_posix())
        elif not path.is_file() or path.read_bytes() != original:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(original)
            restored.append(path.relative_to(world_path).as_posix())
    current = {path for path in world_path.rglob("*.json")}
    for path in sorted(current - set(snapshot)):
        path.unlink()
        restored.append(path.relative_to(world_path).as_posix())
    return sorted(restored)
