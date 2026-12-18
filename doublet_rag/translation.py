"""Full-sentence translation with terminology protection and sqlite cache."""

from __future__ import annotations

import hashlib
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from doublet_rag.config import load_settings
from doublet_rag.language import detect_language
from doublet_rag.terminology import load_terms

logger = logging.getLogger("doublet")

_EXTRA_PROTECT = [
    "Scrublet",
    "DoubletFinder",
    "scDblFinder",
    "Solo",
    "DoubletDetection",
    "homotypic doublet",
    "heterotypic doublet",
    "doublet detection",
    "artificial doublet",
    "ground truth",
    "ambient RNA",
    "scRNA-seq",
    "cell hashing",
    "10x Genomics",
]


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def protected_terms() -> list[str]:
    names: list[str] = []
    for entry in load_terms():
        if entry.get("canonical"):
            names.append(str(entry["canonical"]))
        names.extend(str(item) for item in entry.get("english_aliases") or [])
        names.extend(str(item) for item in entry.get("chinese_aliases") or [])
    names.extend(_EXTRA_PROTECT)
    unique: list[str] = []
    seen = set()
    for name in sorted(set(names), key=len, reverse=True):
        key = name.lower()
        if not name or key in seen:
            continue
        seen.add(key)
        unique.append(name)
    return unique


def _apply_placeholders(text: str) -> tuple[str, list[tuple[str, str]]]:
    mapping: list[tuple[str, str]] = []
    result = text
    for index, term in enumerate(protected_terms()):
        if term not in result:
            continue
        token = f"⟦T{index}⟧"
        mapping.append((token, term))
        result = result.replace(term, token)
    return result, mapping


def _restore_placeholders(text: str, mapping: list[tuple[str, str]]) -> str:
    result = text
    for token, term in mapping:
        result = result.replace(token, term)
    return result


def _pairs_substitution(target_language: str) -> list[tuple[str, str]]:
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


def _substitute(text: str, target_language: str) -> str:
    result = text or ""
    for source, target in _pairs_substitution(target_language):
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
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS sentence_translations (
            text_hash TEXT NOT NULL,
            source_language TEXT NOT NULL,
            target_language TEXT NOT NULL,
            backend TEXT NOT NULL,
            terminology_version INTEGER NOT NULL,
            model_version TEXT NOT NULL,
            translated_text TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (
                text_hash, source_language, target_language, backend, terminology_version
            )
        )
        """
    )
    return connection


def _cache_get(
    data_dir: Path,
    text: str,
    source_language: str,
    target_language: str,
    backend: str,
    terminology_version: int,
    model_version: str,
) -> str | None:
    connection = _connect(data_dir)
    try:
        row = connection.execute(
            """
            SELECT translated_text FROM sentence_translations
            WHERE text_hash = ? AND source_language = ? AND target_language = ?
              AND backend = ? AND terminology_version = ?
              AND model_version = ?
            """,
            (
                _digest(text),
                source_language,
                target_language,
                backend,
                terminology_version,
                model_version,
            ),
        ).fetchone()
    finally:
        connection.close()
    return None if row is None else row[0]


def _cache_put(
    data_dir: Path,
    text: str,
    source_language: str,
    target_language: str,
    backend: str,
    terminology_version: int,
    model_version: str,
    translated_text: str,
) -> None:
    connection = _connect(data_dir)
    try:
        connection.execute(
            """
            INSERT OR REPLACE INTO sentence_translations (
                text_hash, source_language, target_language, backend,
                terminology_version, model_version, translated_text, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                _digest(text),
                source_language,
                target_language,
                backend,
                terminology_version,
                model_version,
                translated_text,
                datetime.now(timezone.utc).isoformat(),
            ),
        )
        connection.commit()
    finally:
        connection.close()


def _qwen_translate(text: str, target_language: str) -> str:
    from mlx_lm import generate
    from mlx_lm.sample_utils import make_sampler

    from doublet_rag.answer import MODEL_ID, _load

    model, tokenizer = _load()
    if target_language == "zh":
        instruction = (
            "把下面的英文科研文字译成中文。保留⟦T…⟧占位符不变，不要添加原文中没有的内容。\n\n"
            + text
        )
    else:
        instruction = (
            "Translate the following Chinese scientific text into English. "
            "Keep ⟦T…⟧ placeholders unchanged.\n\n" + text
        )
    messages = [
        {"role": "system", "content": "You translate scientific text only."},
        {"role": "user", "content": instruction},
    ]
    prompt = tokenizer.apply_chat_template(
        messages, tokenize=False, add_generation_prompt=True
    )
    raw = generate(
        model,
        tokenizer,
        prompt=prompt,
        max_tokens=min(900, max(120, len(text) // 2)),
        sampler=make_sampler(temp=0.0),
        verbose=False,
    )
    return (raw or "").strip()


def translate(
    text: str,
    source_language: str,
    target_language: str,
    data_dir: Path | None = None,
    preserve_terms: bool = True,
) -> dict:
    original = text or ""
    settings = load_settings()
    used: list[str] = []
    if not original.strip():
        return {
            "original_text": original,
            "translated_text": original,
            "source_language": source_language,
            "target_language": target_language,
            "translation_backend": "empty",
            "terminology_used": used,
        }
    if source_language == target_language:
        return {
            "original_text": original,
            "translated_text": original,
            "source_language": source_language,
            "target_language": target_language,
            "translation_backend": "none",
            "terminology_used": used,
        }
    if preserve_terms:
        for term in protected_terms():
            if term in original:
                used.append(term)
        body, mapping = _apply_placeholders(original)
    else:
        body, mapping = original, []
    backend = str(settings.get("translation_backend") or "qwen_local")
    terminology_version = int(settings.get("terminology_version") or 1)
    model_version = str(settings.get("generation_model") or "")
    if (
        data_dir is not None
        and settings.get("translation_enabled", True)
        and settings.get("translation_cache_enabled", True)
    ):
        cached = _cache_get(
            data_dir,
            original,
            source_language,
            target_language,
            backend,
            terminology_version,
            model_version,
        )
        if cached is not None:
            return {
                "original_text": original,
                "translated_text": cached,
                "source_language": source_language,
                "target_language": target_language,
                "translation_backend": f"{backend}:cache",
                "terminology_used": used,
            }
    translated = ""
    mode = backend
    if settings.get("translation_enabled", True) and backend == "qwen_local":
        try:
            translated = _qwen_translate(body, target_language)
        except Exception as exc:
            logger.warning("qwen translation failed: %s", exc)
            translated = _substitute(body, target_language)
            mode = "terminology-fallback"
    else:
        translated = _substitute(body, target_language)
        mode = "terminology-substitution"
    translated = _restore_placeholders(translated, mapping)
    translated = _substitute(translated, target_language)
    if data_dir is not None and settings.get("translation_cache_enabled", True):
        _cache_put(
            data_dir,
            original,
            source_language,
            target_language,
            mode,
            terminology_version,
            model_version,
            translated,
        )
    return {
        "original_text": original,
        "translated_text": translated,
        "source_language": source_language,
        "target_language": target_language,
        "translation_backend": mode,
        "terminology_used": used,
    }


def translate_query(text: str, target_language: str = "en", data_dir: Path | None = None) -> str:
    source = detect_language(text)
    if source == "unknown":
        source = "zh" if target_language == "en" else "en"
    result = translate(text, source, target_language, data_dir=data_dir)
    return result["translated_text"]


def translate_passage(
    data_dir: Path,
    chunk_id: str,
    text: str,
    target_language: str = "zh",
) -> str:
    result = translate(text, "en", target_language, data_dir=data_dir)
    return result["translated_text"]