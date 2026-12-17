"""Dense vectors from BGE-M3. This model does not run inside mlx-lm."""

from __future__ import annotations

EMBEDDING_MODEL = "BAAI/bge-m3"
EMBEDDING_DIM = 1024

_model = None


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    model = _load()
    array = model.encode(
        texts,
        normalize_embeddings=True,
        batch_size=8,
        show_progress_bar=False,
    )
    return array.tolist()


def _load():
    global _model
    if _model is None:
        import torch
        from sentence_transformers import SentenceTransformer

        device = "mps" if torch.backends.mps.is_available() else "cpu"
        _model = SentenceTransformer(EMBEDDING_MODEL, device=device)
    return _model
