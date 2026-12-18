"""Detect the question language and choose the answer language.

Translation of a whole question is terminology substitution in
``translation.py``. This module does not load a model.
"""

from __future__ import annotations

import re

_CJK = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")


def detect_language(text: str) -> str:
    raw = text or ""
    cjk = len(_CJK.findall(raw))
    latin = len(_LATIN.findall(raw))
    if cjk == 0 and latin == 0:
        return "unknown"
    if cjk and latin:
        return "mixed"
    if cjk:
        return "zh"
    return "en"


def resolve_response_language(
    query: str,
    requested_language: str | None = None,
) -> str:
    choice = (requested_language or "").strip().lower()
    if choice in {"zh", "en"}:
        return choice
    detected = detect_language(query)
    if detected == "en":
        return "en"
    if detected == "mixed":
        cjk = len(_CJK.findall(query or ""))
        latin = len(_LATIN.findall(query or ""))
        return "en" if latin > cjk else "zh"
    return "zh"
