"""The daily update check: counts commits on origin/main, never changes the checkout."""

from __future__ import annotations

import subprocess
from pathlib import Path

from jarvis.updates import UpdateWatcher, commits_behind


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd,
                          capture_output=True, text=True, check=True).stdout.strip()


def make_repos(tmp: Path) -> tuple[Path, Path]:
    origin, local = tmp / "origin", tmp / "local"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    git(origin, "commit", "-q", "--allow-empty", "-m", "one")
    git(tmp, "clone", "-q", str(origin), str(local))
    return origin, local


def test_counts_new_commits_without_touching_the_checkout(tmp_path):
    origin, local = make_repos(tmp_path)
    assert commits_behind(local) == 0
    git(origin, "commit", "-q", "--allow-empty", "-m", "two")
    git(origin, "commit", "-q", "--allow-empty", "-m", "three")
    head = git(local, "rev-parse", "HEAD")
    assert commits_behind(local) == 2
    assert git(local, "rev-parse", "HEAD") == head  # only fetched, never pulled


def test_offline_or_not_a_repo_is_none(tmp_path):
    assert commits_behind(tmp_path) is None


def test_toast_shows_once_per_update():
    w = UpdateWatcher(core=None)  # type: ignore[arg-type]
    assert w.toast() is None
    w.behind = 3
    first = w.toast()
    assert first and "3 changes" in first["message"]
    assert w.toast() is None
