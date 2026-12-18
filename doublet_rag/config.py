"""Safe defaults for retrieval, chunking, language, and models.

YAML files under config/ override these keys. Missing files keep the defaults,
which match the pipeline that is already indexed on this machine.
"""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"

DEFAULTS = {
    "embedding_model": "BAAI/bge-m3",
    "generation_model": "mlx-community/Qwen3-4B-Instruct-2507-4bit",
    "generation_backend": "mlx",
    "reranker_model": "",
    "reranker_enabled": False,
    "translation_model": "",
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
    "translation_enabled": True,
    "terminology_enabled": True,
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
    for name in ("models.yaml", "retrieval.yaml", "chunking.yaml", "language.yaml"):
        _load_file(folder / name, settings)
    return settings
