"""Decide whether the retrieved paragraphs address the question.

This is a deterministic check of overlap and numbers. It does not call a
second model. A paragraph that merely shares a method name is supporting
evidence. A question that asks for a metric the paragraphs never state is
insufficient.
"""

from __future__ import annotations

import re

_CUES = re.compile(
    r"precision|recall|sensitivity|specificity|auroc|auprc|f1|fdr|"
    r"灵敏度|精确率|召回率|特异度|深度|准确率|阈值|threshold",
    re.IGNORECASE,
)
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9_+-]{2,}|[\u4e00-\u9fff]{2,}")
_NUMBER = re.compile(r"\d")


def _terms(question: str) -> list[str]:
    return [token.lower() for token in _WORD.findall(question or "")]


def assess_evidence(question: str, candidates: list[dict]) -> dict:
    if not candidates:
        return {
            "status": "insufficient",
            "reason": "没有检索到段落。",
            "direct_evidence_ids": [],
            "supporting_evidence_ids": [],
            "missing_information": ["没有段落"],
        }
    terms = _terms(question)
    direct = []
    supporting = []
    for index, hit in enumerate(candidates, start=1):
        text = (hit.get("text") or "").lower()
        if any(term in text for term in terms):
            direct.append(index)
        else:
            supporting.append(index)
    asks_number = bool(_CUES.search(question or ""))
    has_number = any(_NUMBER.search(hit.get("text") or "") for hit in candidates)
    cue_in_text = any(_CUES.search(hit.get("text") or "") for hit in candidates)
    if asks_number and not has_number and not cue_in_text:
        return {
            "status": "insufficient",
            "reason": "检索到的段落没有写出所问的数值或指标。",
            "direct_evidence_ids": direct,
            "supporting_evidence_ids": supporting,
            "missing_information": ["所问的数值"],
        }
    if direct:
        return {
            "status": "sufficient",
            "reason": "至少一段原文包含问题中的词语。",
            "direct_evidence_ids": direct,
            "supporting_evidence_ids": supporting,
            "missing_information": [],
        }
    return {
        "status": "partial",
        "reason": "检索到的段落没有直接出现问题中的关键词。",
        "direct_evidence_ids": [],
        "supporting_evidence_ids": supporting or list(range(1, len(candidates) + 1)),
        "missing_information": ["与问题直接对应的表述"],
    }


def find_conflicts(candidates: list[dict]) -> list[dict]:
    """Mark two papers that state different decimals for the same metric word."""
    metric = re.compile(r"(precision|recall|f1|auroc|auprc|sensitivity)", re.IGNORECASE)
    number = re.compile(r"\d+\.\d+")
    found: list[tuple[str, str, str]] = []
    for hit in candidates:
        text = hit.get("text") or ""
        decimals = number.findall(text)
        if not decimals:
            continue
        for name in {item.lower() for item in metric.findall(text)}:
            found.append((name, hit.get("filename") or "", decimals[0]))
    conflicts = []
    seen: set[tuple] = set()
    for index, left in enumerate(found):
        for right in found[index + 1 :]:
            if left[0] != right[0] or left[1] == right[1] or left[2] == right[2]:
                continue
            key = (left[0], left[1], right[1], left[2], right[2])
            if key in seen:
                continue
            seen.add(key)
            conflicts.append(
                {
                    "metric": left[0],
                    "left": {"filename": left[1], "value": left[2]},
                    "right": {"filename": right[1], "value": right[2]},
                }
            )
    return conflicts
