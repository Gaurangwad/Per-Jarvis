"""Daily "is there an update?" check while Jarvis runs as the desktop app.

It only looks: `git fetch` plus a count of commits on origin/main that this
copy doesn't have. Installing happens in scripts/update-jarvis.ps1, which runs
on every fresh start (or by hand), so a running Jarvis is never swapped out
from under you. When an update is waiting, the next summon shows a toast once.
"""

from __future__ import annotations

import asyncio
import logging
import subprocess
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .server import Core

log = logging.getLogger(__name__)

REPO = Path(__file__).resolve().parents[2]
FIRST_CHECK = 120  # seconds after start: leave start-up to the start script's own update
EVERY = 24 * 3600


def _git(repo: Path, *args: str, timeout: float = 30) -> str:
    out = subprocess.run(
        ["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if out.returncode != 0:
        raise RuntimeError(out.stderr.strip()[:200])
    return out.stdout.strip()


def commits_behind(repo: Path = REPO) -> int | None:
    """How many commits origin/main has that HEAD doesn't; None if it can't tell (offline, no git)."""
    try:
        _git(repo, "fetch", "--quiet", "origin", "main")
        return int(_git(repo, "rev-list", "--count", "HEAD..origin/main"))
    except Exception as exc:
        log.info("update check skipped: %s", exc)
        return None


class UpdateWatcher:
    def __init__(self, core: "Core", repo: Path = REPO) -> None:
        self.core = core
        self.repo = repo
        self.behind = 0
        self.announced = False
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._run())

    def stop(self) -> None:
        if self._task:
            self._task.cancel()

    async def _run(self) -> None:
        await asyncio.sleep(FIRST_CHECK)
        while True:
            n = await asyncio.to_thread(commits_behind, self.repo)
            if n and n != self.behind:
                self.behind, self.announced = n, False
                log.info("update ready: %d new commit(s) on GitHub", n)
            await asyncio.sleep(EVERY)

    def toast(self) -> dict | None:
        """The one-time 'update ready' toast, if there is one to show."""
        if not self.behind or self.announced:
            return None
        self.announced = True
        plural = "s" if self.behind != 1 else ""
        return {
            "type": "toast",
            "level": "info",
            "message": f"Jarvis update ready ({self.behind} change{plural}): it installs next time Jarvis starts, "
                       "or run scripts\\update-jarvis.ps1 now.",
        }
