#!/usr/bin/env python3
"""Retrieve cited passages from the local doublet-paper index.

    python3 rag/query.py "expected doublet rate" -k 5
"""

from __future__ import annotations

import argparse
import json
import math
import re
from collections import Counter
from pathlib import Path

INDEX_PATH = Path(__file__).resolve().parent / "index" / "chunks.jsonl"
TOKEN = re.compile(r"[a-z0-9]+(?:[-/][a-z0-9]+)?", re.I)
K1 = 1.5
B = 0.75


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in TOKEN.findall(text)]


def load_chunks() -> list[dict]:
    if not INDEX_PATH.exists():
        raise SystemExit("Index missing. Run: /opt/miniconda3/bin/python rag/ingest.py")
    with INDEX_PATH.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def search(chunks: list[dict], query: str, k: int) -> list[tuple[float, dict]]:
    docs = [tokenize(chunk["text"]) for chunk in chunks]
    doc_freq: Counter[str] = Counter()
    for tokens in docs:
        doc_freq.update(set(tokens))
    avg_len = sum(len(tokens) for tokens in docs) / len(docs)
    n_docs = len(docs)
    query_terms = tokenize(query)
    scored: list[tuple[float, dict]] = []
    for tokens, chunk in zip(docs, chunks):
        counts = Counter(tokens)
        score = 0.0
        for term in query_terms:
            freq = counts[term]
            if not freq:
                continue
            idf = math.log(1 + (n_docs - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
            denom = freq + K1 * (1 - B + B * len(tokens) / avg_len)
            score += idf * (freq * (K1 + 1)) / denom
        if score > 0:
            scored.append((score, chunk))
    scored.sort(key=lambda item: item[0], reverse=True)

    # Keep the best chunk per paper page so one page does not fill the list.
    chosen: list[tuple[float, dict]] = []
    seen: set[tuple[str, int]] = set()
    for score, chunk in scored:
        identity = (chunk["cite_key"], chunk["page"])
        if identity in seen:
            continue
        seen.add(identity)
        chosen.append((score, chunk))
        if len(chosen) >= k:
            break
    return chosen


def snippet(text: str, query: str, width: int = 420) -> str:
    folded = text.replace("\n", " ")
    folded = re.sub(r"\s+", " ", folded).strip()
    terms = tokenize(query)
    lower = folded.lower()
    at = 0
    for term in terms:
        found = lower.find(term)
        if found != -1:
            at = found
            break
    start = max(0, at - width // 4)
    end = min(len(folded), start + width)
    piece = folded[start:end].strip()
    if start > 0:
        piece = "..." + piece
    if end < len(folded):
        piece = piece + "..."
    return piece


def main() -> None:
    parser = argparse.ArgumentParser(description="Search the local doublet-paper library.")
    parser.add_argument("query", help="Question or keywords")
    parser.add_argument("-k", type=int, default=5, help="Number of pages to return")
    args = parser.parse_args()

    hits = search(load_chunks(), args.query, args.k)
    if not hits:
        print("No matching passage.")
        return
    for rank, (score, chunk) in enumerate(hits, start=1):
        print(
            f"{rank}. {chunk['citation']}  p.{chunk['page']}  "
            f"[{chunk['cite_key']}]  doi:{chunk['doi']}  score={score:.2f}"
        )
        print(f"   {snippet(chunk['text'], args.query)}")
        print()


if __name__ == "__main__":
    main()
