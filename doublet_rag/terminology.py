"""Map Chinese questions onto the English terms used in the papers.

Related terms are stored so a reader can see the distinction. They are not
added to the query. Homotypic does not expand to heterotypic, a multiplet
does not expand to doublet, and donor assignment does not expand to doublet
detection. Sensitivity does not expand to recall.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TERM_DIRS = (
    Path(__file__).resolve().parent / "terms",
    ROOT / "data" / "terminology",
)


@lru_cache(maxsize=1)
def load_terms() -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    for folder in TERM_DIRS:
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.json")):
            payload = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(payload, list):
                continue
            for item in payload:
                if not isinstance(item, dict):
                    continue
                key = item.get("canonical") or ""
                if key in seen:
                    continue
                seen.add(key)
                rows.append(item)
    return rows


def _aliases(entry: dict) -> list[tuple[str, str]]:
    pairs = [(entry.get("canonical") or "", entry.get("canonical") or "")]
    for alias in entry.get("english_aliases") or []:
        pairs.append((alias, entry.get("canonical") or alias))
    for alias in entry.get("chinese_aliases") or []:
        pairs.append((alias, entry.get("canonical") or alias))
    return [(name, canonical) for name, canonical in pairs if name]


def normalize_terminology(query: str, direction: str = "both") -> list[str]:
    """Return the original query plus canonical English forms, longest match first."""
    text = query or ""
    found: list[str] = [text] if text else []
    seen = {item.lower() for item in found}
    matches: list[tuple[int, str]] = []
    for entry in load_terms():
        for name, canonical in _aliases(entry):
            if name and name in text:
                matches.append((len(name), canonical))
    for _length, canonical in sorted(matches, key=lambda item: item[0], reverse=True):
        key = canonical.lower()
        if key in seen:
            continue
        if direction == "en" and not any(char.isascii() and char.isalpha() for char in canonical):
            continue
        seen.add(key)
        found.append(canonical)
    return found


def keyword_terms(text: str) -> str:
    """Original wording plus canonical English names for keyword search."""
    text = text or ""
    extras = [item for item in normalize_terminology(text) if item != text]
    if not extras:
        return text
    return text + "\n" + " ".join(extras)
