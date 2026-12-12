"""SQLite: task log (feeds phone pushes + nightly summary), usage counter, chat history,
and the things you ask Jarvis to remember."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS task_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    task TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS usage (
    day TEXT NOT NULL,
    provider TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (day, provider)
);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL
);
"""


class Store:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or data_dir() / "jarvis.db"
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.executescript(SCHEMA)
        self._db.commit()

    # --- task log -------------------------------------------------------
    def log_task(self, task: str, result: Any) -> None:
        text = result if isinstance(result, str) else json.dumps(result)[:2000]
        with self._lock:
            self._db.execute(
                "INSERT INTO task_log (ts, task, result) VALUES (?, ?, ?)",
                (datetime.now().isoformat(timespec="seconds"), task, text),
            )
            self._db.commit()

    def tasks_for_day(self, day: str) -> list[dict[str, str]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT ts, task, result FROM task_log WHERE ts LIKE ? ORDER BY id",
                (f"{day}%",),
            ).fetchall()
        return [{"ts": r[0], "task": r[1], "result": r[2]} for r in rows]

    # --- small key/value state (job last-run days, cached locality) ---------
    def kv_get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            row = self._db.execute("SELECT value FROM kv WHERE key = ?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def kv_set(self, key: str, value: Any) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(value)),
            )
            self._db.commit()

    def usage_for_day(self, day: str) -> dict[str, int]:
        with self._lock:
            rows = self._db.execute("SELECT provider, requests FROM usage WHERE day = ?", (day,)).fetchall()
        return {r[0]: r[1] for r in rows}

    # --- usage counter --------------------------------------------------
    def count_request(self, provider: str) -> None:
        day = datetime.now().date().isoformat()
        with self._lock:
            self._db.execute(
                "INSERT INTO usage (day, provider, requests) VALUES (?, ?, 1) "
                "ON CONFLICT(day, provider) DO UPDATE SET requests = requests + 1",
                (day, provider),
            )
            self._db.commit()

    def usage_today(self) -> dict[str, int]:
        day = datetime.now().date().isoformat()
        with self._lock:
            rows = self._db.execute(
                "SELECT provider, requests FROM usage WHERE day = ?", (day,)
            ).fetchall()
        return {r[0]: r[1] for r in rows}

    # --- chat history ---------------------------------------------------
    def add_message(self, role: str, content: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO history (ts, role, content) VALUES (?, ?, ?)",
                (datetime.now().isoformat(timespec="seconds"), role, content),
            )
            self._db.commit()

    def recent_messages(self, turns: int) -> list[dict[str, str]]:
        with self._lock:
            rows = self._db.execute(
                "SELECT role, content FROM history ORDER BY id DESC LIMIT ?",
                (turns * 2,),
            ).fetchall()
        return [{"role": r[0], "content": r[1]} for r in reversed(rows)]

    # --- memories ("remember my passport expires in May") ------------------
    def add_memory(self, text: str) -> int:
        with self._lock:
            cur = self._db.execute(
                "INSERT INTO memories (ts, text) VALUES (?, ?)",
                (datetime.now().isoformat(timespec="seconds"), text.strip()),
            )
            self._db.commit()
            return int(cur.lastrowid)

    def memories(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute("SELECT id, ts, text FROM memories ORDER BY id DESC").fetchall()
        return [{"id": r[0], "ts": r[1], "text": r[2]} for r in rows]

    def delete_memory(self, memory_id: int) -> bool:
        with self._lock:
            cur = self._db.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
            self._db.commit()
            return cur.rowcount > 0

    def clear_history(self) -> None:
        with self._lock:
            self._db.execute("DELETE FROM history")
            self._db.commit()
