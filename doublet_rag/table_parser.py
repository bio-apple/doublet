"""Collect table citations without inventing cells.

The text-layer parser stores a table caption and the following table text as
one paragraph. Column headers and row values are left empty when that grid
was not recovered.
"""

from __future__ import annotations

import re

_TABLE_ID = re.compile(r"^(table|表)\s*S?\s*\d+", re.IGNORECASE)


def parse_tables(paragraphs: list[dict]) -> list[dict]:
    tables = []
    for item in paragraphs:
        if (item.get("kind") or "") != "table":
            continue
        text = item.get("text") or ""
        match = _TABLE_ID.match(text.strip())
        tables.append(
            {
                "chunk_type": "table",
                "table_id": match.group(0) if match else "",
                "title": text[:240],
                "headers": [],
                "rows": [],
                "footnotes": [],
                "page": item.get("page"),
                "text": text,
            }
        )
    return tables
