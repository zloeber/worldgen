from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / ".github" / "scripts" / "next-version.sh"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


def _init_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    return repo


def _commit(repo: Path, message: str) -> None:
    notes = repo / "notes.txt"
    notes.write_text(f"{message}\n", encoding="utf-8")
    _git(repo, "add", "notes.txt")
    _git(repo, "commit", "-m", message)


def _next_version(repo: Path) -> str:
    result = subprocess.run(["bash", str(SCRIPT)], cwd=repo, check=True, capture_output=True, text=True)
    return result.stdout.strip()


def test_fix_without_a_tag_bumps_the_baseline_patch(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit(repo, "fix: correct export parsing")
    assert _next_version(repo) == "0.1.1"


def test_subjects_without_a_release_prefix_do_not_bump(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit(repo, "Add Click CLI and packaging")
    _git(repo, "tag", "0.1.0")
    _commit(repo, "docs: describe the pipeline")
    assert _next_version(repo) == ""


def test_feat_and_fix_take_the_higher_bump(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit(repo, "chore: start")
    _git(repo, "tag", "0.1.0")
    _commit(repo, "fix(cli): handle zip exports")
    _commit(repo, "feat(ingest): read split conversation files")
    assert _next_version(repo) == "0.2.0"


def test_breaking_prefix_bumps_major(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit(repo, "chore: start")
    _git(repo, "tag", "1.4.2")
    _commit(repo, "feat!: replace the world contract")
    assert _next_version(repo) == "2.0.0"


def test_branch_name_inside_a_merge_subject_is_not_a_feature(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    _commit(repo, "chore: start")
    _git(repo, "tag", "0.1.0")
    _commit(repo, "Merge pull request #5 from zloeber/feat/worldgen-development-bootstrap")
    _commit(repo, "fix: change scaffold directory")
    assert _next_version(repo) == "0.1.1"
