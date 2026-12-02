#!/bin/sh
# Cursor beforeShellExecution: ensure git push cannot skip local lint + tests.
set -eu

# Capture Cursor's JSON stdin before handing a program to Python.
input=$(cat)

# JSON / push detection stays in Python; the wrapper is POSIX sh.
printf '%s\n' "$input" | python3 -c '
import json
import os
import re
import shutil
import subprocess
import sys

payload = json.load(sys.stdin)
command = payload.get("command") or ""

push_re = re.compile(r"(^|[\s;|&])git(?:\s+-[^\s]+)*\s+push(?:\s|$)")
# Only --no-verify bypasses hooks. Note: `git push -n` means --dry-run, not a bypass.
no_verify_re = re.compile(r"(^|\s)--no-verify(\s|=|$)")

# Quoted text (commit messages, echo arguments) is not a command; strip it before deciding if this is a push.
quoted_re = re.compile(r"\"[^\"]*\"|\x27[^\x27]*\x27")
unquoted = quoted_re.sub("\"\"", command)

if not push_re.search(unquoted):
    print(json.dumps({"permission": "allow"}))
    raise SystemExit(0)

if no_verify_re.search(command):
    print(
        json.dumps(
            {
                "permission": "deny",
                "user_message": (
                    "git push --no-verify is blocked for this repo. "
                    "Run task prepush (or fix failures), then push without --no-verify. "
                    "Emergency bypass: WORLDGEN_SKIP_PRE_PUSH=1."
                ),
                "agent_message": (
                    "Do not use git push --no-verify. Run task prepush, "
                    "fix lint/test failures, then push normally."
                ),
            }
        )
    )
    raise SystemExit(0)

root = subprocess.check_output(
    ["git", "rev-parse", "--show-toplevel"],
    text=True,
).strip()
os.chdir(root)

hooks_path = subprocess.run(
    ["git", "config", "--get", "core.hooksPath"],
    capture_output=True,
    text=True,
).stdout.strip()

if hooks_path == ".githooks" and os.access(".githooks/pre-push", os.X_OK):
    print(json.dumps({"permission": "allow"}))
    raise SystemExit(0)

print(
    "worldgen Cursor pre-push gate: core.hooksPath not set; running lint + tests now",
    file=sys.stderr,
)


def deny(user_message, agent_message):
    print(
        json.dumps(
            {
                "permission": "deny",
                "user_message": user_message,
                "agent_message": agent_message,
            }
        )
    )
    raise SystemExit(0)


if shutil.which("task"):
    if subprocess.run(["task", "prepush"]).returncode != 0:
        deny(
            "Local lint/tests failed. Fix issues, then push again. Prefer: task setup (installs git hooks).",
            "task prepush failed. Fix lint/test failures before pushing. Run task setup so .githooks/pre-push is installed.",
        )
elif shutil.which("uv"):
    checks = [
        ["uv", "run", "ruff", "check", "src/worldgen", "tests"],
        ["uv", "run", "ruff", "format", "--check", "src/worldgen", "tests"],
        ["uv", "run", "pytest"],
    ]
    for cmd in checks:
        if subprocess.run(cmd).returncode != 0:
            deny(
                "Local lint/tests failed. Fix issues, then push again.",
                "Lint or tests failed. Fix before pushing. Also run: git config core.hooksPath .githooks",
            )
else:
    deny(
        "Cannot verify lint/tests (task/uv missing). Run task setup, then retry push.",
        "Install toolchain with task setup, configure core.hooksPath to .githooks, then push.",
    )

print(json.dumps({"permission": "allow"}))
'
