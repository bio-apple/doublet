"""Parent context for the paragraphs the indexer already stores.

A child is one citation paragraph. A parent joins neighboring paragraphs from
the same section so the model can read the surrounding sentences. The cited
text stays the child. Tables and figure captions stay their own parents.
"""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from doublet_rag.config import load_settings


def _key(generation: str, filename: str, page: int, text: str) -> str:
    payload = f"{generation}\n{filename}\n{page}\n{text}"
    return hashlib.sha256(payload.encode()).hexdigest()


def _groups(paragraphs: list[dict]) -> list[list[int]]:
    groups: list[list[int]] = []
    current: list[int] = []
    current_section = None
    for index, item in enumerate(paragraphs):
        kind = item.get("kind") or "paragraph"
        if kind in {"table", "figure"}:
            if current:
                groups.append(current)
                current = []
                current_section = None
            groups.append([index])
            continue
        section = item.get("section") or ""
        if current and section != current_section:
            groups.append(current)
            current = []
        current_section = section
        current.append(index)
    if current:
        groups.append(current)
    return groups


def parent_rows(
    filename: str,
    generation: str,
    doc_ids: list[str],
    paragraphs: list[dict],
    parent_chars: int | None = None,
) -> list[dict]:
    limit = parent_chars if parent_chars is not None else int(load_settings()["parent_chars"])
    aligned = [None] * len(paragraphs)
    for group_index, indexes in enumerate(_groups(paragraphs)):
        parent_id = f"{generation}:p{group_index}"
        joined = "\n".join(paragraphs[i]["text"] for i in indexes)
        if len(joined) > limit:
            joined = joined[:limit]
        for index in indexes:
            item = paragraphs[index]
            aligned[index] = {
                "doc_id": doc_ids[index],
                "context_key": _key(generation, filename, int(item["page"]), item["text"]),
                "filename": filename,
                "generation": generation,
                "parent_id": parent_id,
                "parent_text": joined,
                "chunk_type": item.get("kind") or "paragraph",
                "page": int(item["page"]),
            }
    return [row for row in aligned if row is not None]


def _connect(data_dir: Path) -> sqlite3.Connection:
    path = Path(data_dir) / "lexical.sqlite"
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS chunk_context (
            context_key TEXT PRIMARY KEY,
            doc_id TEXT,
            filename TEXT,
            generation TEXT,
            parent_id TEXT,
            parent_text TEXT,
            chunk_type TEXT,
            page INTEGER
        )
        """
    )
    return connection


def save_context(data_dir: Path, rows: list[dict]) -> None:
    if not rows:
        return
    connection = _connect(data_dir)
    try:
        connection.executemany(
            """
            INSERT OR REPLACE INTO chunk_context (
                context_key, doc_id, filename, generation, parent_id,
                parent_text, chunk_type, page
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    row["context_key"],
                    row["doc_id"],
                    row["filename"],
                    row["generation"],
                    row["parent_id"],
                    row["parent_text"],
                    row["chunk_type"],
                    row["page"],
                )
                for row in rows
            ],
        )
        connection.commit()
    finally:
        connection.close()


def drop_other_context(data_dir: Path, filename: str, generation: str) -> None:
    path = Path(data_dir) / "lexical.sqlite"
    if not path.exists():
        return
    connection = _connect(data_dir)
    try:
        connection.execute(
            "DELETE FROM chunk_context WHERE filename = ? AND generation != ?",
            (filename, generation),
        )
        connection.commit()
    finally:
        connection.close()


def drop_context(data_dir: Path, filename: str, generation: str | None = None) -> None:
    path = Path(data_dir) / "lexical.sqlite"
    if not path.exists():
        return
    connection = _connect(data_dir)
    try:
        if generation:
            connection.execute(
                "DELETE FROM chunk_context WHERE filename = ? AND generation = ?",
                (filename, generation),
            )
        else:
            connection.execute(
                "DELETE FROM chunk_context WHERE filename = ?",
                (filename,),
            )
        connection.commit()
    finally:
        connection.close()


def attach_context(data_dir: Path, hits: list[dict]) -> list[dict]:
    path = Path(data_dir) / "lexical.sqlite"
    if not hits or not path.exists():
        return hits
    connection = _connect(data_dir)
    try:
        for hit in hits:
            generation = hit.get("generation") or ""
            key = _key(generation, hit.get("filename") or "", int(hit.get("page") or 0), hit.get("text") or "")
            found = connection.execute(
                "SELECT parent_id, parent_text, chunk_type FROM chunk_context WHERE context_key = ?",
                (key,),
            ).fetchone()
            if not found:
                hit.setdefault("parent_text", hit.get("text") or "")
                continue
            hit["parent_id"] = found[0]
            hit["parent_text"] = found[1]
            hit["chunk_type"] = found[2] or hit.get("kind") or "paragraph"
    finally:
        connection.close()
    return hits
