"""Retrieve, fuse, optionally rerank, then apply per-paper caps."""

from __future__ import annotations

from pathlib import Path

from doublet_rag.config import load_settings
from doublet_rag.corpus import retrieve_fused, select_hits
from doublet_rag.diagnostics import StepTimer
from doublet_rag.fusion import fuse_branches
from doublet_rag.language import detect_language, resolve_response_language
from doublet_rag.query_expansion import expand_query
from doublet_rag.query_rewriter import rewrite_query
from doublet_rag.reranker import rerank as rerank_hits
from doublet_rag.translation import translate


def _dedupe(hits: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    rows = []
    for hit in hits:
        key = (hit.get("filename"), hit.get("page"), hit.get("text"))
        if key in seen:
            continue
        seen.add(key)
        rows.append(hit)
    return rows


def _branch(
    name: str,
    query: str,
    data_dir: Path,
    embed,
    dense_k: int,
    sparse_k: int,
    weight: float,
    bucket: list[tuple[str, list[dict], float]],
) -> None:
    if not query.strip():
        return
    bucket.append(
        (
            name,
            retrieve_fused(query, data_dir, embed, dense_k=dense_k, sparse_k=sparse_k),
            weight,
        )
    )


def collect(
    question: str,
    previous: str | None,
    data_dir: Path,
    embed,
    requested_language: str | None = None,
    settings: dict | None = None,
    timer: StepTimer | None = None,
) -> tuple[list[dict], dict]:
    settings = settings or load_settings()
    history = [{"role": "user", "content": previous}] if previous else []
    rewritten = rewrite_query(question, history)
    language = resolve_response_language(question, requested_language)
    expanded = expand_query(
        rewritten or question,
        language,
        settings["terminology_enabled"],
    )
    primary_parts = [part for part in (previous, question, rewritten) if part]
    primary = "\n".join(dict.fromkeys(primary_parts))
    keywords = " ".join(expanded["keyword_queries"])
    if keywords:
        primary = primary + "\n" + keywords

    dense_k = max(int(settings["dense_k"]), int(settings["reranker_initial_top_k"]))
    sparse_k = max(int(settings["sparse_k"]), int(settings["reranker_initial_top_k"]))
    weight = float(settings["branch_weight"])
    branches: list[tuple[str, list[dict], float]] = []
    english_sentence = (expanded.get("english_query") or "").strip()

    def build_branches() -> None:
        nonlocal english_sentence
        _branch("original", primary, data_dir, embed, dense_k, sparse_k, weight, branches)
        if english_sentence and english_sentence not in primary:
            _branch(
                "english_terms",
                english_sentence,
                data_dir,
                embed,
                dense_k,
                sparse_k,
                weight,
                branches,
            )
        if settings.get("translate_query") and settings.get("translation_enabled"):
            source = detect_language(rewritten or question)
            if source in {"zh", "mixed"}:
                translated = translate(
                    rewritten or question,
                    "zh" if source == "mixed" else source,
                    "en",
                    data_dir=data_dir,
                )["translated_text"].strip()
                if translated and translated not in primary and translated != english_sentence:
                    english_sentence = translated
                    _branch(
                        "english_sentence",
                        translated,
                        data_dir,
                        embed,
                        dense_k,
                        sparse_k,
                        weight,
                        branches,
                    )

    if timer:
        with timer.track("retrieve_ms"):
            build_branches()
    else:
        build_branches()

    fused = _dedupe(fuse_branches(branches, k=int(settings["rrf_k"])))
    pool = fused[: int(settings["reranker_initial_top_k"])]
    if timer:
        with timer.track("rerank_ms"):
            ranked, rerank_mode = rerank_hits(
                question.strip(),
                pool,
                top_k=int(settings["reranker_final_top_k"]),
            )
    else:
        ranked, rerank_mode = rerank_hits(
            question.strip(),
            pool,
            top_k=int(settings["reranker_final_top_k"]),
        )
    chosen = select_hits(
        ranked,
        min_similarity=float(settings["min_similarity"]),
        max_hits=int(settings["max_hits"]),
        max_per_paper=int(settings["max_per_paper"]),
    )
    return chosen, {
        "rewritten_query": rewritten,
        "english_query": english_sentence,
        "domain_terms": expanded["domain_terms"],
        "response_language": language,
        "branches": [name for name, _hits, _weight in branches],
        "rerank_mode": rerank_mode,
        "pool_size": len(pool),
    }