"""Paper fields that are actually known.

Title and source file come from parsing. DOI, authors, journal, methods,
species, platforms, and datasets stay empty until a source states them.
"""

from __future__ import annotations


def paper_record(paper_id: str, title: str, source_file: str) -> dict:
    return {
        "paper_id": paper_id,
        "title": title,
        "authors": [],
        "year": None,
        "journal": "",
        "doi": "",
        "language": "en",
        "methods": [],
        "species": [],
        "platforms": [],
        "datasets": [],
        "source_file": source_file,
    }
