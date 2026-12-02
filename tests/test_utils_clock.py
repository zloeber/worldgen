from __future__ import annotations

import re

import pytest

from worldgen.utils import utc_now

ISO_Z = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def test_utc_now_is_iso_utc_by_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORLDGEN_FIXED_TIME", raising=False)
    assert ISO_Z.match(utc_now())


def test_utc_now_honors_fixed_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORLDGEN_FIXED_TIME", "2026-01-01T00:00:00Z")
    assert utc_now() == "2026-01-01T00:00:00Z"
