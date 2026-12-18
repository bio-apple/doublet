"""Build the retrieval strings for one question.

Chinese questions keep their original wording and gain the canonical English
terms. English questions stay in English. Expansion does not call a model.
"""

from __future__ import annotations

from doublet_rag.language import detect_language
from doublet_rag.terminology import normalize_terminology


def expand_query(
    query: str,
    response_language: str,
    terminology_enabled: bool = True,
) -> dict:
    original = (query or "").strip()
    language = detect_language(original)
    terms = normalize_terminology(original) if terminology_enabled and original else ([original] if original else [])
    english_terms = [
        term
        for term in terms
        if term != original and any(char.isascii() and char.isalpha() for char in term)
    ]
    keyword_queries = list(dict.fromkeys(english_terms))
    english_query = " ".join(keyword_queries)
    if language == "en":
        english_query = original
        keyword_queries = list(dict.fromkeys([original, *keyword_queries]))
    return {
        "original_query": original,
        "language": language,
        "english_query": english_query,
        "domain_terms": keyword_queries,
        "keyword_queries": keyword_queries,
        "response_language": response_language,
    }
