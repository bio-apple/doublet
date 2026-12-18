"""One literature question: align the folder, retrieve, then write or refuse."""

from __future__ import annotations

import logging
from pathlib import Path

from doublet_rag.citation import build_citation
from doublet_rag.config import runtime_settings
from doublet_rag.conversation import save_turn
from doublet_rag.corpus import sync
from doublet_rag.diagnostics import StepTimer
from doublet_rag.evidence import assess_evidence, find_conflicts
from doublet_rag.retrieval import collect
from doublet_rag.translation import translate
from doublet_rag.verification import claims_from_conclusion, verify_numbers

logger = logging.getLogger("doublet")

NO_EVIDENCE = "库里没有依据。"
_INSUFFICIENT = {
    "zh": "这些段落没有直接写出所问的测定结果。",
    "en": "The retrieved passages do not state the requested measurement.",
}


def failure_line(exc: BaseException) -> str:
    """Exception type and its first line, for the status under a failed question."""
    first = ""
    for line in str(exc).splitlines():
        if line.strip():
            first = line.strip()
            break
    if not first:
        return type(exc).__name__
    return f"{type(exc).__name__}: {first[:200]}"


def _remember(data_dir: Path, role: str, content: str) -> None:
    try:
        save_turn(data_dir, role, content)
    except Exception as exc:
        logger.warning("conversation: %s", failure_line(exc))


def _citations(hits: list[dict], glosses: list[str]) -> list[dict]:
    rows = []
    for index, hit in enumerate(hits, start=1):
        gloss = glosses[index - 1] if index - 1 < len(glosses) else ""
        row = build_citation(index, hit, gloss)
        if hit.get("section"):
            row["section"] = hit["section"]
        if hit.get("evidence_translation"):
            row["evidence_translation"] = hit["evidence_translation"]
        rows.append(row)
    return rows


def answer_question(
    pdf_dir: Path,
    data_dir: Path,
    question: str,
    previous: str | None,
    embed,
    generate,
    on_progress=None,
    response_language: str | None = None,
    reranker_enabled: bool | None = None,
    translation_enabled: bool | None = None,
) -> dict:
    settings = runtime_settings(
        reranker_enabled=reranker_enabled,
        translation_enabled=translation_enabled,
    )
    timer = StepTimer()
    sync(pdf_dir, data_dir, embed, on_progress)
    if on_progress:
        on_progress("正在检索相关段落…")
    with timer.track("collect_ms"):
        hits, diagnostics = collect(
            question,
            previous,
            data_dir,
            embed,
            response_language,
            settings=settings,
            timer=timer,
        )
    diagnostics["timings_ms"] = timer.steps
    assessment = assess_evidence(diagnostics.get("rewritten_query") or question, hits)
    conflicts = find_conflicts(hits)
    conflict_files = set()
    for item in conflicts:
        conflict_files.add(item["left"]["filename"])
        conflict_files.add(item["right"]["filename"])
    language = diagnostics.get("response_language") or "zh"
    for index, hit in enumerate(hits, start=1):
        hit["response_language"] = language
        if assessment["status"] == "insufficient":
            hit["evidence_role"] = "insufficient"
        elif hit.get("filename") in conflict_files:
            hit["evidence_role"] = "conflicting"
        elif index in assessment["direct_evidence_ids"]:
            hit["evidence_role"] = "direct"
        else:
            hit["evidence_role"] = "supporting"
        if assessment["status"] != "sufficient":
            hit["evidence_note"] = assessment["reason"]
    if not hits:
        _remember(data_dir, "user", question)
        _remember(data_dir, "assistant", NO_EVIDENCE)
        return {
            "conclusion": NO_EVIDENCE,
            "citations": [],
            "evidence": assessment,
            "conflicts": [],
            "claims": [],
            "diagnostics": diagnostics,
        }
    if assessment["status"] == "insufficient":
        conclusion = _INSUFFICIENT.get(language, _INSUFFICIENT["zh"])
        citations = _citations(hits, [])
        _remember(data_dir, "user", question)
        _remember(data_dir, "assistant", conclusion)
        return {
            "conclusion": conclusion,
            "citations": citations,
            "evidence": assessment,
            "conflicts": conflicts,
            "claims": [],
            "diagnostics": diagnostics,
        }
    if (
        settings.get("translate_evidence")
        and settings.get("translation_enabled")
        and language == "zh"
    ):
        with timer.track("translation_ms"):
            for index, hit in enumerate(hits, start=1):
                chunk_id = hit.get("chunk_id") or f"hit:{index}"
                result = translate(
                    hit.get("text") or "",
                    "en",
                    "zh",
                    data_dir=data_dir,
                )
                hit["evidence_translation"] = result["translated_text"]
                hit["translation_backend"] = result["translation_backend"]
        diagnostics["timings_ms"] = timer.steps
    if on_progress:
        on_progress("正在根据段落写结论…")
    with timer.track("generate_ms"):
        conclusion, glosses = generate(question, hits, previous)
    conclusion = verify_numbers(conclusion, hits)
    citations = _citations(hits, glosses)
    claims = claims_from_conclusion(conclusion, hits)
    _remember(data_dir, "user", question)
    _remember(data_dir, "assistant", conclusion)
    return {
        "conclusion": conclusion,
        "citations": citations,
        "evidence": assessment,
        "conflicts": conflicts,
        "claims": claims,
        "diagnostics": diagnostics,
    }