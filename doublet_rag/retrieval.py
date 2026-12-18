"""Retrieve with the original question and the English term list.

Dense and keyword search stay in ``corpus.retrieve``. A second call runs only
when the English expansion is not already contained in the first query.
Results are fused, then capped by the existing per-paper limits.
"""

from __future__ import annotations

from pathlib import Path

from doublet_rag.config import load_settings
from doublet_rag.corpus import retrieve as retrieve_passages
from doublet_rag.corpus import select_hits
from doublet_rag.fusion import fuse_branches
from doublet_rag.language import resolve_response_language
from doublet_rag.query_expansion import expand_query
from doublet_rag.query_rewriter import rewrite_query


def collect(
    question: str,
    previous: str | None,
    data_dir: Path,
    embed,
    requested_language: str | None = None,
) -> tuple[list[dict], dict]:
    history = [{"role": "user", "content": previous}] if previous else []
    rewritten = rewrite_query(question, history)
    language = resolve_response_language(question, requested_language)
    expanded = expand_query(rewritten or question, language, load_settings()["terminology_enabled"])
    primary_parts = [part for part in (previous, question, rewritten) if part]
    primary = "\n".join(dict.fromkeys(primary_parts))
    keywords = " ".join(expanded["keyword_queries"])
    if keywords:
        primary = primary + "\n" + keywords
    original_hits = retrieve_passages(primary, data_dir, embed)
    branches = [("original", original_hits, float(load_settings()["branch_weight"]))]
    english = (expanded.get("english_query") or "").strip()
    if english and english not in primary:
        branches.append(("english", retrieve_passages(english, data_dir, embed), float(load_settings()["branch_weight"])))
    fused = fuse_branches(branches, k=int(load_settings()["rrf_k"]))
    settings = load_settings()
    chosen = select_hits(
        fused,
        min_similarity=float(settings["min_similarity"]),
        max_hits=int(settings["max_hits"]),
        max_per_paper=int(settings["max_per_paper"]),
    )
    return chosen, {
        "rewritten_query": rewritten,
        "english_query": english,
        "domain_terms": expanded["domain_terms"],
        "response_language": language,
        "branches": [name for name, _hits, _weight in branches],
    }
