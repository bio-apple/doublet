"""Citation records. Missing bibliographic fields stay blank."""

from __future__ import annotations


def build_citation(index: int, hit: dict, gloss: str = "") -> dict:
    return {
        "citation_id": f"C{index:03d}",
        "paper_id": hit.get("filename") or "",
        "title": hit.get("title") or "",
        "authors": list(hit.get("authors") or []),
        "year": hit.get("year"),
        "doi": hit.get("doi") or "",
        "source_file": hit.get("filename") or "",
        "page": hit.get("page"),
        "chunk_id": hit.get("chunk_id") or "",
        "text": hit.get("text") or "",
        "kind": hit.get("kind") or hit.get("chunk_type") or "paragraph",
        "section": hit.get("section") or "",
        "gloss": gloss,
        "filename": hit.get("filename") or "",
        "parent_text": hit.get("parent_text") or hit.get("text") or "",
        "evidence_role": hit.get("evidence_role") or "supporting",
    }
