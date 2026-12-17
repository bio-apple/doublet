#!/usr/bin/env python3
"""Parse the local doublet PDFs and write a page-aware chunk index.

Requires liteparse 2.15.0 (the liteparse skill). This machine has it on
the conda interpreter:

    /opt/miniconda3/bin/python rag/ingest.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from liteparse import LiteParse

ROOT = Path(__file__).resolve().parents[1]
BIB_PATH = Path(__file__).resolve().parent / "references.bib"
INDEX_PATH = Path(__file__).resolve().parent / "index" / "chunks.jsonl"

# Filename prefix is enough: each paper in this folder starts with a unique stem.
# DOIs were checked against PDF metadata before these prefixes were assigned.
PDF_PREFIX_BY_DOI = {
    "10.1016/j.cels.2020.11.008": "2020-Benchmarking",
    "10.1016/j.xpro.2021.100699": "2021-Protocol",
    "10.1186/s13059-024-03224-8": "2024-Demuxafy",
    "10.1016/j.xgen.2024.100592": "2024-Synthetic",
    "10.1016/j.csbj.2025.01.009": "2025-Improving",
}

CHUNK_SIZE = 900
CHUNK_OVERLAP = 150


def parse_bib(path: Path) -> dict[str, dict[str, str]]:
    text = path.read_text(encoding="utf-8")
    entries: dict[str, dict[str, str]] = {}
    for match in re.finditer(r"@\w+\{([^,]+),(.*?)\n\}", text, flags=re.S):
        key = match.group(1).strip()
        body = match.group(2)
        fields: dict[str, str] = {}
        for field in re.finditer(
            r"(\w+)\s*=\s*\{((?:[^{}]|\{[^{}]*\})*)\}", body, flags=re.S
        ):
            fields[field.group(1).lower()] = re.sub(r"\s+", " ", field.group(2)).strip()
        entries[key] = fields
    return entries


def plain(value: str) -> str:
    return re.sub(r"[{}]", "", value)


def short_citation(fields: dict[str, str]) -> str:
    authors = plain(fields.get("author", ""))
    surnames = []
    for author in authors.split(" and "):
        name = author.strip()
        if not name:
            continue
        surnames.append(name.split(",")[0].strip())
    if len(surnames) <= 2:
        who = " and ".join(surnames)
    else:
        who = f"{surnames[0]} et al."
    year = fields.get("year", "n.d.")
    journal = plain(fields.get("journal", ""))
    return f"{who}, {year}, {journal}"


def split_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return []
    if len(text) <= size:
        return [text]
    parts: list[str] = []
    start = 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            window = text[start:end]
            cut = max(window.rfind("\n\n"), window.rfind(". "))
            if cut > size // 3:
                end = start + cut + 1
        chunk = text[start:end].strip()
        if len(chunk) >= 80:
            parts.append(chunk)
        if end >= len(text):
            break
        next_start = end - overlap
        if next_start <= start:
            next_start = start + 1
        start = next_start
    return parts


def page_body(page) -> str:
    markdown = (getattr(page, "markdown", None) or "").strip()
    text = (getattr(page, "text", None) or "").strip()
    return markdown or text


def pdf_for_doi(doi: str) -> Path:
    prefix = PDF_PREFIX_BY_DOI[doi]
    matches = [path for path in ROOT.glob("*.pdf") if path.name.startswith(prefix)]
    if len(matches) != 1:
        raise SystemExit(f"Expected one PDF starting with {prefix!r}, found {len(matches)}")
    return matches[0]


def main() -> None:
    papers = parse_bib(BIB_PATH)
    missing = [key for key, fields in papers.items() if fields.get("doi") not in PDF_PREFIX_BY_DOI]
    if missing:
        raise SystemExit(f"No PDF mapped for: {', '.join(missing)}")

    parser = LiteParse(ocr_enabled=False, quiet=True)
    records: list[dict] = []
    for key, fields in papers.items():
        doi = fields["doi"]
        pdf_path = pdf_for_doi(doi)
        result = parser.parse(str(pdf_path))
        citation = short_citation(fields)
        for page in result.pages:
            body = page_body(page)
            for index, chunk in enumerate(split_text(body)):
                records.append(
                    {
                        "id": f"{key}-p{page.page_num}-{index}",
                        "cite_key": key,
                        "doi": doi,
                        "title": plain(fields.get("title", "")),
                        "year": fields.get("year", ""),
                        "journal": plain(fields.get("journal", "")),
                        "citation": citation,
                        "pdf": pdf_path.name,
                        "page": page.page_num,
                        "text": chunk,
                    }
                )
        print(f"{key}: {result.num_pages} pages")

    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    with INDEX_PATH.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    print(f"wrote {len(records)} chunks to {INDEX_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
