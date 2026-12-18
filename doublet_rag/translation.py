"""On-demand terminology translation and a sqlite cache.

No neural translation model is loaded. Known dictionary terms are substituted.
Everything else is returned unchanged, and the caller keeps the English
passage as the evidence. A changed source chunk misses the cache because the
key includes the text hash.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from doublet_rag.terminology import load_terms

_MODEL = "terminology-substitution"


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def _pairs(target_language: str) -> list[tuple[str, str]]:
    pairs = []
    for entry in load_terms():
        canonical = entry.get("canonical") or ""
        chinese = entry.get("chinese_aliases") or []
        if target_language == "en":
            for alias in chinese:
                if alias and canonical:
                    pairs.append((alias, canonical))
        elif target_language == "zh" and chinese and canonical:
            pairs.append((canonical, chinese[0]))
    pairs.sort(key=lambda item: len(item[0]), reverse=True)
    return pairs


def translate_query(text: str, target_language: str = "en") -> str:
    result = text or ""
    for source, target in _pairs(target_language):
        result = result.replace(source, target)
    return result


def _connect(data_dir: Path) -> sqlite3.Connection:
    folder = Path(data_dir) / "translations"
    folder.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(folder / "cache.sqlite")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS translations (
            chunk_id TEXT,
            text_hash TEXT,
            source_language TEXT,
            target_language TEXT,
            model TEXT,
            translated_text TEXT,
            created_at TEXT,
            PRIMARY KEY (chunk_id, text_hash, target_language)
        )
        """
    )
    return connection


def get_translation_cache(data_dir: Path, chunk_id: str, text: str, target_language: str) -> str | None:
    path = Path(data_dir) / "translations" / "cache.sqlite"
    if not path.exists():
        return None
    connection = _connect(data_dir)
    try:
        row = connection.execute(
            """
            SELECT translated_text FROM translations
            WHERE chunk_id = ? AND text_hash = ? AND target_language = ?
            """,
            (chunk_id, _digest(text), target_language),
        ).fetchone()
    finally:
        connection.close()
    return None if row is None else row[0]


def save_translation_cache(
    data_dir: Path,
    chunk_id: str,
    text: str,
    translated_text: str,
    target_language: str,
    source_language: str = "en",
) -> None:
    connection = _connect(data_dir)
    try:
        connection.execute(
            """
            INSERT OR REPLACE INTO translations (
                chunk_id, text_hash, source_language, target_language,
                model, translated_text, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chunk_id,
                _digest(text),
                source_language,
                target_language,
                _MODEL,
                translated_text,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        connection.commit()
    finally:
        connection.close()


def translate_passage(
    data_dir: Path,
    chunk_id: str,
    text: str,
    target_language: str = "zh",
) -> str:
    cached = get_translation_cache(data_dir, chunk_id, text, target_language)
    if cached is not None:
        return cached
    translated = translate_query(text, target_language)
    save_translation_cache(data_dir, chunk_id, text, translated, target_language)
    return translated
