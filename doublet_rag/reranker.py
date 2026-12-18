"""Cross-encoder rerank via sentence-transformers (not MLX).

Default configuration keeps this off. Any load or inference failure falls back
to the fused retrieval order.
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from doublet_rag.config import load_settings
from doublet_rag.exceptions import OptionalModelUnavailable

logger = logging.getLogger("doublet")

_BACKEND: "RerankerBackend | None" = None


class RerankerBackend:
  def __init__(self) -> None:
    self._encoder: Any = None
    self._model_name = ""

  def is_available(self, settings: dict | None = None) -> bool:
    settings = settings or load_settings()
    return bool(settings.get("reranker_enabled") and settings.get("reranker_model"))

  def load(self, settings: dict | None = None) -> None:
    settings = settings or load_settings()
    model_name = str(settings.get("reranker_model") or "")
    if not model_name:
      raise OptionalModelUnavailable("reranker model not configured")
    if self._encoder is not None and self._model_name == model_name:
      return
    self.unload()
    try:
      from sentence_transformers import CrossEncoder
    except Exception as exc:
      raise OptionalModelUnavailable(str(exc)) from exc
    try:
      self._encoder = CrossEncoder(
        model_name,
        max_length=int(settings.get("reranker_max_length") or 1024),
      )
    except Exception as exc:
      raise OptionalModelUnavailable(str(exc)) from exc
    self._model_name = model_name

  def unload(self) -> None:
    self._encoder = None
    self._model_name = ""

  def predict(self, query: str, documents: list[str], settings: dict | None = None) -> list[float]:
    settings = settings or load_settings()
    if not documents:
      return []
    self.load(settings)
    batch_size = int(settings.get("reranker_batch_size") or 8)
    pairs = [(query, doc) for doc in documents]
    scores = self._encoder.predict(pairs, batch_size=batch_size)
    return [float(item) for item in scores]

  def rerank(
    self,
    query: str,
    candidates: list[dict],
    top_k: int,
    settings: dict | None = None,
    scorer: Callable[[str, str], float] | None = None,
  ) -> tuple[list[dict], str]:
    if not candidates:
      return [], "empty"
    settings = settings or load_settings()
    model_name = str(settings.get("reranker_model") or "")
    documents = [item.get("text") or "" for item in candidates]
    if scorer is not None:
      scores = [float(scorer(query, doc)) for doc in documents]
      mode = "reranker"
    elif not self.is_available(settings):
      return list(candidates[:top_k]), "fused"
    else:
      try:
        scores = self.predict(query, documents, settings)
        mode = "reranker"
      except OptionalModelUnavailable as exc:
        if settings.get("reranker_fallback", True):
          logger.warning("reranker unavailable: %s", exc)
          return list(candidates[:top_k]), "fallback"
        raise
      except Exception as exc:
        if settings.get("reranker_fallback", True):
          logger.warning("reranker failed: %s", exc)
          return list(candidates[:top_k]), "fallback"
        raise
    ranked = []
    for position, (hit, score) in enumerate(
      sorted(zip(candidates, scores), key=lambda pair: pair[1], reverse=True)
    ):
      item = dict(hit)
      item["rerank_score"] = score
      item["rerank_position"] = position
      item["reranker_model"] = model_name
      ranked.append(item)
    return ranked[:top_k], mode


def backend() -> RerankerBackend:
  global _BACKEND
  if _BACKEND is None:
    _BACKEND = RerankerBackend()
  return _BACKEND


def load() -> None:
  backend().load()


def unload() -> None:
  backend().unload()


def is_available() -> bool:
  return backend().is_available()


def predict(query: str, documents: list[str]) -> list[float]:
  return backend().predict(query, documents)


def rerank(
  query: str,
  hits: list[dict],
  top_k: int | None = None,
  scorer=None,
) -> tuple[list[dict], str]:
  settings = load_settings()
  limit = top_k if top_k is not None else int(settings.get("reranker_final_top_k") or 8)
  return backend().rerank(query, hits, limit, settings=settings, scorer=scorer)