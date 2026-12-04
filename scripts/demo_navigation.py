#!/usr/bin/env python3
"""Run the navigation demonstration against a home-infrastructure World.

Usage:
    uv run python scripts/demo_navigation.py /tmp/worldgen-navigation-demo
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from home_infra import build_home_infra_world  # noqa: E402
from worldgen.navigation.demo import narrative, run_scenario  # noqa: E402


def main() -> None:
    destination = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/worldgen-navigation-demo")
    world = build_home_infra_world(destination)
    print(narrative(run_scenario(world)))


if __name__ == "__main__":
    main()
