"""Drop decimal or percent values the cited passages do not contain.

Passage numbers in square brackets are left to ``bind_passage_marks``.
A value is kept when the same digits appear in any cited paragraph.
"""

from __future__ import annotations

import re

_VALUE = re.compile(r"\d+\.\d+%?|\d+%")


def verify_numbers(conclusion: str, passages: list[dict]) -> str:
    sources = "\n".join(item.get("text") or "" for item in passages)

    def keep(match: re.Match) -> str:
        token = match.group(0)
        digits = token.rstrip("%")
        if digits in sources or token in sources:
            return token
        return ""

    return _VALUE.sub(keep, conclusion or "")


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
