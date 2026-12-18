"""Drop decimal or percent values the cited passage does not contain.

A value stays only when the same digits appear in a passage marked in that
sentence. A sentence with no in-range mark loses its values.
"""

from __future__ import annotations

import re

_VALUE = re.compile(r"\d+\.\d+%?|\d+%")
_SENTENCE = re.compile(r".+?(?:[。！？!?]|\.(?!\d))(?:\s*\[\d+\])*|.+", re.S)


def _cited_text(sentence: str, passages: list[dict]) -> str:
    numbers = [int(item) for item in re.findall(r"\[(\d+)\]", sentence)]
    texts = [
        passages[number - 1].get("text") or ""
        for number in numbers
        if 1 <= number <= len(passages)
    ]
    return "\n".join(texts)


def verify_numbers(conclusion: str, passages: list[dict]) -> str:
    text = conclusion or ""
    if not text:
        return ""
    pieces = []
    for sentence in _SENTENCE.findall(text):
        sources = _cited_text(sentence, passages)

        def keep(match: re.Match, sources: str = sources) -> str:
            token = match.group(0)
            digits = token.rstrip("%")
            if digits in sources or token in sources:
                return token
            return ""

        pieces.append(_VALUE.sub(keep, sentence))
    return "".join(pieces)


def claims_from_conclusion(conclusion: str, passages: list[dict]) -> list[dict]:
    claims = []
    for index, sentence in enumerate(re.split(r"(?<=[。！？.!?])\s*", conclusion or ""), start=1):
        text = sentence.strip()
        if not text:
            continue
        numbers = [int(item) for item in re.findall(r"\[(\d+)\]", text)]
        evidence_ids = [
            str(number)
            for number in numbers
            if 1 <= number <= len(passages)
        ]
        claims.append(
            {
                "claim_id": f"claim_{index:03d}",
                "text": text,
                "evidence_ids": evidence_ids,
                "claim_type": "direct" if evidence_ids else "unsupported",
            }
        )
    return claims
