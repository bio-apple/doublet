"""Keep a paragraph index aligned with the pdf folder."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import fitz

ROOT = Path(__file__).resolve().parents[1]
PDF_DIR = ROOT / "pdf"
DATA_DIR = ROOT / "data"

MIN_CHARS = 80
MIN_SIMILARITY = 0.40
MAX_HITS = 6
MAX_PER_PAPER = 2
REF_HEADING = re.compile(
    r"^(references|bibliography|literature cited)\b",
    re.IGNORECASE,
)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def list_pdfs(pdf_dir: Path) -> list[Path]:
    return sorted(
        path
        for path in Path(pdf_dir).glob("*.pdf")
        if path.is_file() and not path.name.startswith(".")
    )


def clean_block(text: str) -> str:
    text = (
        text.replace("\u00ad", "")
        .replace("ﬁ", "fi")
        .replace("ﬂ", "fl")
        .replace("ﬃ", "ffi")
        .replace("ﬄ", "ffl")
    )
    merged: list[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if merged and merged[-1].endswith("-") and line[:1].islower():
            merged[-1] = merged[-1][:-1] + line
        else:
            merged.append(line)
    return re.sub(r"\s+", " ", " ".join(merged)).strip()


def is_reference_heading(text: str) -> bool:
    return bool(REF_HEADING.match(text.strip()))


def title_from_first_page(doc: fitz.Document) -> str | None:
    lines: list[tuple[float, str]] = []
    for block in doc[0].get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans") or []
            text = clean_block("".join(span.get("text", "") for span in spans))
            if not text:
                continue
            size = max((float(span.get("size", 0)) for span in spans), default=0.0)
            lines.append((size, text))
    candidates = [(size, text) for size, text in lines if len(text) >= 18 and size >= 12]
    if not candidates:
        return None
    top = max(size for size, _ in candidates)
    parts: list[str] = []
    for size, text in candidates:
        if size >= top - 0.8:
            parts.append(text)
        elif parts:
            break
    title = re.sub(r"\s+", " ", " ".join(parts)).strip(" |•-")
    if len(title) < 12:
        return None
    return title[:240]


def extract_paper(path: Path) -> tuple[str, str, list[dict]]:
    """Return title, exclusion reason, and page-tagged paragraphs.

    An empty reason means the paper can be indexed.
    """
    try:
        doc = fitz.open(path)
    except Exception as exc:
        return path.stem, f"打不开：{exc}", []
    try:
        if doc.page_count == 0:
            return path.stem, "没有页面，未纳入", []
        title = title_from_first_page(doc) or path.stem
        raw_chars = 0
        paragraphs: list[dict] = []
        in_refs = False
        for page in doc:
            raw_chars += len(page.get_text().strip())
            if in_refs:
                continue
            for block in page.get_text("blocks", sort=True) or []:
                if len(block) < 7 or block[6] != 0:
                    continue
                text = clean_block(block[4] or "")
                if not text:
                    continue
                if is_reference_heading(text):
                    in_refs = True
                    break
                if len(text) < MIN_CHARS:
                    continue
                paragraphs.append({"page": page.number + 1, "text": text})
        if paragraphs:
            return title, "", paragraphs
        if raw_chars < 40:
            return title, "没有可选中文字，未纳入", []
        return title, "没有足够长的段落，未纳入", []
    finally:
        doc.close()


def load_manifest(data_dir: Path) -> dict:
    path = Path(data_dir) / "manifest.json"
    if not path.exists():
        return {"files": {}}
    return json.loads(path.read_text())


def save_manifest(data_dir: Path, manifest: dict) -> None:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2)
    )


def sidebar_rows(pdf_dir: Path, manifest: dict) -> list[dict]:
    files = manifest.get("files", {})
    rows = []
    for path in list_pdfs(pdf_dir):
        record = files.get(path.name)
        if record is None:
            rows.append(
                {
                    "filename": path.name,
                    "title": path.stem,
                    "status": "pending",
                    "reason": "尚未索引",
                    "chunks": 0,
                }
            )
        else:
            rows.append(
                {
                    "filename": record["filename"],
                    "title": record["title"],
                    "status": record["status"],
                    "reason": record.get("reason") or "",
                    "chunks": record.get("chunks") or 0,
                }
            )
    return rows


def _collection(data_dir: Path):
    import chromadb

    client = chromadb.PersistentClient(path=str(Path(data_dir) / "chroma"))
    return client.get_or_create_collection(
        name="paragraphs",
        metadata={"hnsw:space": "cosine"},
        embedding_function=None,
    )


def _count_file(collection, filename: str) -> int:
    found = collection.get(where={"filename": filename})
    return len(found.get("ids") or [])


def _drop_file(collection, filename: str) -> None:
    if _count_file(collection, filename):
        collection.delete(where={"filename": filename})


def sync(pdf_dir: Path, data_dir: Path, embed, on_progress=None) -> list[dict]:
    """Index new and changed PDFs, drop deleted ones, skip unchanged files."""
    on_progress = on_progress or (lambda _message: None)
    pdf_dir = Path(pdf_dir)
    data_dir = Path(data_dir)
    manifest = load_manifest(data_dir)
    files = manifest.setdefault("files", {})
    collection = _collection(data_dir)
    on_disk = list_pdfs(pdf_dir)
    names = {path.name for path in on_disk}
    changed = False

    for name in list(files):
        if name not in names:
            on_progress(f"正在移除：{name}")
            _drop_file(collection, name)
            del files[name]
            save_manifest(data_dir, manifest)
            changed = True

    for path in on_disk:
        name = path.name
        digest = sha256_file(path)
        record = files.get(name)
        if record and record.get("sha256") == digest:
            if record.get("status") == "excluded":
                continue
            if record.get("status") == "included" and _count_file(collection, name) == record.get("chunks"):
                continue

        on_progress(f"正在处理：{name}")
        changed = True
        title, reason, paragraphs = extract_paper(path)
        _drop_file(collection, name)
        if reason or not paragraphs:
            files[name] = {
                "filename": name,
                "title": title,
                "status": "excluded",
                "reason": reason or "没有足够长的段落，未纳入",
                "chunks": 0,
                "sha256": digest,
            }
            save_manifest(data_dir, manifest)
            on_progress(f"未纳入：{name}（{files[name]['reason']}）")
            continue

        on_progress(f"正在把段落变成向量：{title}")
        vectors = embed([item["text"] for item in paragraphs])
        ids = [f"{digest[:16]}:{index}" for index in range(len(paragraphs))]
        metadatas = [
            {
                "filename": name,
                "title": title,
                "page": item["page"],
                "sha256": digest,
            }
            for item in paragraphs
        ]
        documents = [item["text"] for item in paragraphs]
        for start in range(0, len(ids), 128):
            end = start + 128
            collection.add(
                ids=ids[start:end],
                embeddings=vectors[start:end],
                documents=documents[start:end],
                metadatas=metadatas[start:end],
            )
        files[name] = {
            "filename": name,
            "title": title,
            "status": "included",
            "reason": "",
            "chunks": len(paragraphs),
            "sha256": digest,
        }
        save_manifest(data_dir, manifest)

    if not changed:
        on_progress("文献没有变化")
    return sidebar_rows(pdf_dir, manifest)


def select_hits(
    hits: list[dict],
    min_similarity: float = MIN_SIMILARITY,
    max_hits: int = MAX_HITS,
    max_per_paper: int = MAX_PER_PAPER,
) -> list[dict]:
    chosen: list[dict] = []
    per_paper: dict[str, int] = {}
    for hit in sorted(hits, key=lambda item: item["score"], reverse=True):
        if hit["score"] < min_similarity:
            continue
        filename = hit["filename"]
        if per_paper.get(filename, 0) >= max_per_paper:
            continue
        chosen.append(hit)
        per_paper[filename] = per_paper.get(filename, 0) + 1
        if len(chosen) >= max_hits:
            break
    return chosen


def retrieve(query: str, data_dir: Path, embed) -> list[dict]:
    collection = _collection(data_dir)
    total = collection.count()
    if total == 0 or not query.strip():
        return []
    vector = embed([query])[0]
    found = collection.query(
        query_embeddings=[vector],
        n_results=min(24, total),
        include=["documents", "metadatas", "distances"],
    )
    hits = []
    for text, meta, distance in zip(
        found["documents"][0],
        found["metadatas"][0],
        found["distances"][0],
    ):
        hits.append(
            {
                "text": text,
                "title": meta["title"],
                "page": int(meta["page"]),
                "filename": meta["filename"],
                "score": 1.0 - float(distance),
            }
        )
    return select_hits(hits)


def retrieval_query(previous: str | None, current: str) -> str:
    previous = (previous or "").strip()
    current = current.strip()
    if previous:
        return previous + "\n" + current
    return current
