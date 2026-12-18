"""Store the chat on disk. Stored turns are not evidence."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _connect(data_dir: Path) -> sqlite3.Connection:
    path = Path(data_dir) / "conversation.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS turns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    return connection


def save_turn(data_dir: Path, role: str, content: str) -> None:
    text = (content or "").strip()
    if not text:
        return
    connection = _connect(data_dir)
    try:
        connection.execute(
            "INSERT INTO turns (role, content, created_at) VALUES (?, ?, ?)",
            (role, text, datetime.now(timezone.utc).isoformat()),
        )
        connection.commit()
    finally:
        connection.close()


def recent_user_questions(data_dir: Path, limit: int = 6) -> list[dict]:
    path = Path(data_dir) / "conversation.sqlite"
    if not path.exists():
        return []
    connection = _connect(data_dir)
    try:
        rows = connection.execute(
            """
            SELECT content FROM turns
            WHERE role = 'user'
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        connection.close()
    return [{"role": "user", "content": row[0]} for row in reversed(rows)]
