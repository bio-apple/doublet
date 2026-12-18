"""Optional cross-encoder rerank.

The default configuration leaves this off. A missing model returns the fused
order and records the fallback. Tests can pass a scorer callable.
"""

from __future__ import annotations

import logging

from doublet_rag.config import load_settings
from doublet_rag.exceptions import OptionalModelUnavailable

logger = logging.getLogger("doublet")


def _load_scorer(model_name: str):
    try:
        from sentence_transformers import CrossEncoder
    except Exception as exc:
        raise OptionalModelUnavailable(str(exc)) from exc
    try:
        encoder = CrossEncoder(model_name)
    except Exception as exc:
        raise OptionalModelUnavailable(str(exc)) from exc

    def score(query: str, text: str) -> float:
        result = encoder.predict([(query, text)])
        return float(result[0])

    return score


def rerank(query: str, hits: list[dict], scorer=None) -> tuple[list[dict], str]:
    if not hits:
        return [], "empty"
    settings = load_settings()
    if scorer is None:
        if not settings.get("reranker_enabled") or not settings.get("reranker_model"):
            return list(hits), "fused"
        try:
            scorer = _load_scorer(str(settings["reranker_model"]))
        except OptionalModelUnavailable as exc:
            logger.warning("reranker unavailable: %s", exc)
            return list(hits), "fallback"
    scored = []
    for hit in hits:
        item = dict(hit)
        item["rerank_score"] = float(scorer(query, item.get("text") or ""))
        scored.append(item)
    scored.sort(key=lambda item: item["rerank_score"], reverse=True)
    return scored, "reranker"
