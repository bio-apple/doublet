"""Collect figure captions as their own citations."""

from __future__ import annotations

import re

_FIGURE_ID = re.compile(r"^(figure|fig\.|图)\s*S?\s*\d+", re.IGNORECASE)


def parse_figures(paragraphs: list[dict]) -> list[dict]:
    figures = []
    for item in paragraphs:
        if (item.get("kind") or "") != "figure":
            continue
        text = item.get("text") or ""
        match = _FIGURE_ID.match(text.strip())
        figures.append(
            {
                "chunk_type": "figure",
                "figure_id": match.group(0) if match else "",
                "caption": text,
                "page": item.get("page"),
                "panels": [],
            }
        )
    return figures
