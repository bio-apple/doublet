"""Resolve a follow-up pronoun from the previous question.

The rewritten string is for retrieval only. The generator still receives the
user's original question. Conversation text is not evidence.
"""

from __future__ import annotations

import re

_PRONOUN = re.compile(r"它|其|该方法|这个方法|这种|its\b|this method\b|this approach\b", re.IGNORECASE)
_NAME = re.compile(r"\b[A-Z][A-Za-z0-9.+-]{2,}\b")


def _anchor(history: list[dict]) -> str:
    for item in reversed(history or []):
        content = (item.get("content") or "").strip()
        if item.get("role") not in {None, "user"}:
            continue
        if not content:
            continue
        names = _NAME.findall(content)
        if names:
            return names[0]
        return content[:80]
    return ""


def rewrite_query(current_query: str, conversation_history: list[dict]) -> str:
    current = (current_query or "").strip()
    if not current or not _PRONOUN.search(current):
        return current
    anchor = _anchor(conversation_history)
    if not anchor:
        return current
    return _PRONOUN.sub(anchor, current, count=1)
