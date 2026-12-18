"""One literature question: align the folder, retrieve, then write or refuse."""

from __future__ import annotations

from pathlib import Path

from doublet_rag.corpus import retrieval_query, retrieve, sync

NO_EVIDENCE = "库里没有依据。"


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


def answer_question(
    pdf_dir: Path,
    data_dir: Path,
    question: str,
    previous: str | None,
    embed,
    generate,
    on_progress=None,
) -> dict:
    """Return a Chinese conclusion and the passages it may cite.

    ``embed`` turns texts into vectors. ``generate`` reads the question,
    the retrieved passages, and the previous question, then returns
    ``(conclusion, glosses)``. Passages are the only evidence.
    """
    sync(pdf_dir, data_dir, embed, on_progress)
    if on_progress:
        on_progress("正在检索相关段落…")
    hits = retrieve(retrieval_query(previous, question), data_dir, embed)
    if not hits:
        return {"conclusion": NO_EVIDENCE, "citations": []}

    if on_progress:
        on_progress("正在根据段落写结论…")
    conclusion, glosses = generate(question, hits, previous)
    citations = []
    for hit, gloss in zip(hits, glosses):
        row = {
            "title": hit["title"],
            "page": hit["page"],
            "filename": hit["filename"],
            "text": hit["text"],
            "kind": hit.get("kind") or "paragraph",
            "gloss": gloss,
        }
        if hit.get("section"):
            row["section"] = hit["section"]
        citations.append(row)
    return {"conclusion": conclusion, "citations": citations}
