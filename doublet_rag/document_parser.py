"""Normalize one PDF into a paper record.

The reader is the existing MinerU text layer. Scanned pages stay excluded.
This module does not run OCR and does not fill in a DOI, year, or author list.
"""

from __future__ import annotations

from pathlib import Path

from doublet_rag.corpus import extract_paper


def parse_pdf(path: Path) -> dict:
    path = Path(path)
    title, reason, paragraphs, method = extract_paper(path)
    sections = sorted({item.get("section") for item in paragraphs if item.get("section")})
    return {
        "paper_id": path.name,
        "title": title,
        "language": "en",
        "doi": None,
        "year": None,
        "authors": [],
        "source_file": path.name,
        "exclusion": reason,
        "sections": sections,
        "chunks": paragraphs,
        "extraction_method": method,
    }
