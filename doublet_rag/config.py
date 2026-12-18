"""Safe defaults for retrieval, chunking, language, models, and OCR."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"

DEFAULTS = {
    "embedding_model": "BAAI/bge-m3",
    "generation_model": "mlx-community/Qwen3-4B-Instruct-2507-4bit",
    "generation_backend": "mlx",
    "reranker_model": "BAAI/bge-reranker-v2-m3",
    "reranker_enabled": False,
    "reranker_initial_top_k": 40,
    "reranker_final_top_k": 8,
    "reranker_batch_size": 8,
    "reranker_max_length": 1024,
    "reranker_fallback": True,
    "translation_model": "",
    "translation_backend": "qwen_local",
    "translation_enabled": True,
    "translation_cache_enabled": True,
    "translate_query": True,
    "translate_evidence": True,
    "terminology_enabled": True,
    "terminology_version": 1,
    "dense_k": 24,
    "sparse_k": 24,
    "rrf_k": 60,
    "max_hits": 6,
    "max_per_paper": 2,
    "min_similarity": 0.40,
    "branch_weight": 1.0,
    "parent_chars": 4000,
    "max_chunk_chars": 1200,
    "max_table_chars": 2000,
    "default_response_language": "zh",
    "ocr_enabled": True,
    "ocr_backend": "ocrmypdf",
    "ocr_auto_detect": True,
    "ocr_timeout_seconds": 600,
}


def _parse_scalar(raw: str):
    text = raw.strip().strip('"').strip("'")
    lowered = text.lower()
    if lowered in {"true", "yes"}:
        return True
    if lowered in {"false", "no"}:
        return False
    if lowered in {"", "null", "none"}:
        return ""
    try:
        if "." in text:
            return float(text)
        return int(text)
    except ValueError:
        return text


def _load_file(path: Path, settings: dict) -> None:
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        body = line.split("#", 1)[0].strip()
        if not body or ":" not in body:
            continue
        key, raw = body.split(":", 1)
        key = key.strip()
        if key in DEFAULTS:
            settings[key] = _parse_scalar(raw)


def load_settings(config_dir: Path | None = None) -> dict:
    settings = dict(DEFAULTS)
    folder = Path(config_dir) if config_dir else CONFIG_DIR
    for name in (
        "models.yaml",
        "retrieval.yaml",
        "chunking.yaml",
        "language.yaml",
        "ocr.yaml",
    ):
        _load_file(folder / name, settings)
    return settings


def runtime_settings(
    *,
    reranker_enabled: bool | None = None,
    translation_enabled: bool | None = None,
    translate_query: bool | None = None,
    translate_evidence: bool | None = None,
) -> dict:
    settings = load_settings()
    if reranker_enabled is not None:
        settings["reranker_enabled"] = reranker_enabled
    if translation_enabled is not None:
        settings["translation_enabled"] = translation_enabled
    if translate_query is not None:
        settings["translate_query"] = translate_query
    if translate_evidence is not None:
        settings["translate_evidence"] = translate_evidence
    return settings