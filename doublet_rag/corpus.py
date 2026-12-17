"""Keep a paragraph index aligned with the pdf folder."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PDF_DIR = ROOT / "pdf"
DATA_DIR = ROOT / "data"

MIN_CHARS = 80
MIN_SENTENCE = 20
MIN_SIMILARITY = 0.40
MAX_HITS = 6
MAX_PER_PAPER = 2
PARSER_ID = "mineru-pdftext-hybrid-v1"
REF_HEADING = re.compile(
    r"^(references|bibliography|literature cited|参考文献)\b",
    re.IGNORECASE,
)
FIGURE_CAPTION = re.compile(r"^(figure|fig\.|图)\s*\d", re.IGNORECASE)
TABLE_CAPTION = re.compile(r"^(table|表)\s*\d", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.?!。！？]$")
SKIP_BLOCK_TYPES = {"header", "footer", "page_number", "aside_text"}
REFERENCE_TYPES = {"ref_text", "reference"}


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
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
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


def text_kind(text: str) -> str:
    if TABLE_CAPTION.match(text):
        return "table"
    if FIGURE_CAPTION.match(text):
        return "figure"
    return "paragraph"


def keep_text(text: str) -> bool:
    """Keep a whole paragraph, a complete short sentence, or a table/figure caption."""
    if len(text) >= MIN_CHARS:
        return True
    if len(text) < MIN_SENTENCE:
        return False
    return bool(SENTENCE_END.search(text) or text_kind(text) != "paragraph")


def _span_text(content) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return " ".join(_span_text(item) for item in content)
    if isinstance(content, dict):
        return _span_text(content.get("content") or content.get("text") or "")
    return str(content)


def _item_text(item: dict) -> str:
    if item.get("list_items"):
        return " ".join(str(piece) for piece in item["list_items"])
    return _span_text(item.get("text") or item.get("content"))


def _block_text(block: dict) -> str:
    parts: list[str] = []
    for line in block.get("lines") or []:
        for span in line.get("spans") or []:
            piece = span.get("text") or ""
            if piece:
                parts.append(piece)
    return clean_block(" ".join(parts))


_TITLE_KICKERS = {
    "abstract",
    "article",
    "article info",
    "author",
    "authors",
    "correspondence",
    "graphical abstract",
    "highlights",
    "in brief",
    "introduction",
    "keywords",
    "method",
    "open access",
    "summary",
    "technology",
}


def _is_title_kicker(text: str) -> bool:
    return text.strip().lower().rstrip(":") in _TITLE_KICKERS


def _skip_front_matter(text: str) -> bool:
    lowered = text.lower()
    if _is_title_kicker(text):
        return True
    if any(mark in text for mark in ("©", "http://", "https://", "doi.org")):
        return True
    if "licensed under" in lowered or "creativecommons" in lowered:
        return True
    if re.search(r"\bet al\.", text):
        return True
    return False


def _looks_like_authors(text: str) -> bool:
    if "@" in text:
        return True
    if text.count(",") >= 2 and re.search(r"[A-Z][a-z]+\s+[A-Z]", text):
        return True
    return False


def title_from_page_data(page_data: dict) -> str | None:
    spans: list[tuple[float, str]] = []
    blocks: list[str] = []
    for block in page_data.get("blocks") or []:
        pieces: list[str] = []
        for line in block.get("lines") or []:
            for span in line.get("spans") or []:
                text = clean_block(span.get("text") or "")
                if not text:
                    continue
                font = span.get("font") or {}
                spans.append((float(font.get("size") or 0), text))
                pieces.append(text)
        block_text = clean_block(" ".join(pieces))
        if block_text:
            blocks.append(block_text)
    sized = [(size, text) for size, text in spans if len(text) >= 18 and size >= 12]
    if sized:
        top = max(size for size, _ in sized)
        parts = [text for size, text in sized if size >= top - 0.8]
        title = re.sub(r"\s+", " ", " ".join(parts)).strip(" |•-")
        if len(title) >= 12:
            return title[:240]
    parts = []
    for text in blocks:
        if _skip_front_matter(text):
            if parts:
                break
            continue
        if parts and (_looks_like_authors(text) or (len(text) > 140 and text.endswith("."))):
            break
        if not parts and len(text) < 12:
            continue
        parts.append(text)
        if len(parts) >= 6:
            break
    title = re.sub(r"\s+", " ", " ".join(parts)).strip(" |•-")
    if len(title) < 12:
        return None
    return title[:240]


def paragraphs_from_document(items: list, fallback_title: str) -> tuple[str, str, list[dict]]:
    """Turn a MinerU content list into a title, an exclusion reason, and paragraphs."""
    if not items:
        return fallback_title, "没有页面，未纳入", []
    title = ""
    raw_chars = 0
    paragraphs: list[dict] = []
    in_refs = False
    for item in items:
        kind = item.get("type") or ""
        subtype = item.get("sub_type") or ""
        if kind in SKIP_BLOCK_TYPES or subtype in SKIP_BLOCK_TYPES:
            continue
        text = clean_block(_item_text(item))
        if not text:
            continue
        raw_chars += len(text)
        page_no = int(item.get("page_idx", 0)) + 1
        if not title and item.get("text_level") == 1 and len(text) >= 12:
            title = text[:240]
        if in_refs or subtype in REFERENCE_TYPES or kind in REFERENCE_TYPES or is_reference_heading(text):
            in_refs = True
            continue
        if not keep_text(text):
            continue
        paragraphs.append({"page": page_no, "text": text, "kind": text_kind(text)})
    title = title or fallback_title
    if paragraphs:
        return title, "", paragraphs
    if raw_chars < 40:
        return title, "没有可选中文字，未纳入", []
    return title, "没有足够长的段落，未纳入", []


def extract_paper(path: Path) -> tuple[str, str, list[dict]]:
    """Return title, exclusion reason, and page-tagged paragraphs.

    An empty reason means the paper can be indexed. Uses MinerU's pdftext
    layer reader (txt mode); scanned pages stay out instead of OCR.
    """
    try:
        import pypdfium2 as pdfium
        from mineru.utils.pdf_text_tool import get_page

        document = pdfium.PdfDocument(str(path))
    except Exception as exc:
        return path.stem, f"打不开：{exc}", []
    try:
        page_count = len(document)
        if page_count == 0:
            return path.stem, "没有页面，未纳入", []
        title = title_from_page_data(get_page(document[0])) or path.stem
        raw_chars = 0
        paragraphs: list[dict] = []
        in_refs = False
        for index in range(page_count):
            page_no = index + 1
            page_data = get_page(document[index])
            if in_refs:
                continue
            for block in page_data.get("blocks") or []:
                text = _block_text(block)
                if not text:
                    continue
                raw_chars += len(text)
                if is_reference_heading(text):
                    in_refs = True
                    break
                if not keep_text(text):
                    continue
                paragraphs.append(
                    {"page": page_no, "text": text, "kind": text_kind(text)}
                )
        if paragraphs:
            return title, "", paragraphs
        if raw_chars < 40:
            return title, "没有可选中文字，未纳入", []
        return title, "没有足够长的段落，未纳入", []
    except Exception as exc:
        return path.stem, f"打不开：{exc}", []
    finally:
        document.close()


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
            _drop_lexical(data_dir, name)
            del files[name]
            save_manifest(data_dir, manifest)
            changed = True

    for path in on_disk:
        name = path.name
        digest = sha256_file(path)
        record = files.get(name)
        if (
            record
            and record.get("sha256") == digest
            and record.get("parser") == PARSER_ID
        ):
            if record.get("status") == "excluded":
                continue
            if record.get("status") == "included" and _count_file(collection, name) == record.get("chunks"):
                continue

        on_progress(f"正在处理：{name}")
        changed = True
        title, reason, paragraphs = extract_paper(path)
        _drop_file(collection, name)
        _drop_lexical(data_dir, name)
        if reason or not paragraphs:
            files[name] = {
                "filename": name,
                "title": title,
                "status": "excluded",
                "reason": reason or "没有可引用的段落，未纳入",
                "chunks": 0,
                "sha256": digest,
                "parser": PARSER_ID,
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
                "kind": item.get("kind") or "paragraph",
            }
            for item in paragraphs
        ]
        _replace_lexical(data_dir, name, paragraphs, title)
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
            "parser": PARSER_ID,
        }
        save_manifest(data_dir, manifest)

    if not changed:
        on_progress("文献没有变化")
    return sidebar_rows(pdf_dir, manifest)


def _lexical_path(data_dir: Path) -> Path:
    return Path(data_dir) / "lexical.sqlite"


def _lexical(data_dir: Path) -> sqlite3.Connection:
    path = _lexical_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute(
        """
        CREATE VIRTUAL TABLE IF NOT EXISTS passages USING fts5(
            body,
            filename UNINDEXED,
            title UNINDEXED,
            page UNINDEXED,
            kind UNINDEXED
        )
        """
    )
    return connection


def _drop_lexical(data_dir: Path, filename: str) -> None:
    if not _lexical_path(data_dir).exists():
        return
    connection = _lexical(data_dir)
    try:
        connection.execute("DELETE FROM passages WHERE filename = ?", (filename,))
        connection.commit()
    finally:
        connection.close()


def _replace_lexical(data_dir: Path, filename: str, paragraphs: list[dict], title: str) -> None:
    connection = _lexical(data_dir)
    try:
        connection.execute("DELETE FROM passages WHERE filename = ?", (filename,))
        connection.executemany(
            "INSERT INTO passages(body, filename, title, page, kind) VALUES (?, ?, ?, ?, ?)",
            [
                (
                    item["text"],
                    filename,
                    title,
                    str(item["page"]),
                    item.get("kind") or "paragraph",
                )
                for item in paragraphs
            ],
        )
        connection.commit()
    finally:
        connection.close()


def _fts_query(text: str) -> str:
    tokens = re.findall(r"[A-Za-z][A-Za-z0-9_+-]{1,}|[\u4e00-\u9fff]{2,}", text)
    quoted = []
    seen = set()
    for token in tokens:
        key = token.lower()
        if key in seen:
            continue
        seen.add(key)
        quoted.append('"' + token.replace('"', "") + '"')
        if len(quoted) >= 32:
            break
    return " OR ".join(quoted)


def _lexical_hits(query: str, data_dir: Path, limit: int = 24) -> list[dict]:
    match = _fts_query(query)
    if not match or not _lexical_path(data_dir).exists():
        return []
    connection = _lexical(data_dir)
    try:
        rows = connection.execute(
            """
            SELECT body, filename, title, page, kind
            FROM passages
            WHERE passages MATCH ?
            ORDER BY bm25(passages)
            LIMIT ?
            """,
            (match, limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()
    hits = []
    for body, filename, title, page, kind in rows:
        hits.append(
            {
                "text": body,
                "title": title,
                "page": int(page),
                "filename": filename,
                "kind": kind or "paragraph",
                "score": 0.0,
                "from_bm25": True,
            }
        )
    return hits


def fuse_hits(dense_hits: list[dict], lexical_hits: list[dict]) -> list[dict]:
    """Merge the two ranked lists. A keyword hit stays even when its vector score is low."""
    merged: dict[tuple, dict] = {}
    for source, hits in (("dense", dense_hits), ("bm25", lexical_hits)):
        for rank, hit in enumerate(hits):
            key = (hit["filename"], hit["page"], hit["text"])
            slot = merged.get(key)
            if slot is None:
                slot = dict(hit)
                slot["fused"] = 0.0
                slot["from_bm25"] = False
                merged[key] = slot
            slot["fused"] += 1.0 / (60 + rank)
            if source == "bm25":
                slot["from_bm25"] = True
            elif "score" in hit:
                slot["score"] = hit["score"]
    return sorted(merged.values(), key=lambda item: item["fused"], reverse=True)


def select_hits(
    hits: list[dict],
    min_similarity: float = MIN_SIMILARITY,
    max_hits: int = MAX_HITS,
    max_per_paper: int = MAX_PER_PAPER,
) -> list[dict]:
    chosen: list[dict] = []
    per_paper: dict[str, int] = {}

    def rank_of(hit: dict) -> float:
        return hit.get("fused", hit["score"])

    for hit in sorted(hits, key=rank_of, reverse=True):
        if hit["score"] < min_similarity and not hit.get("from_bm25"):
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
    if not query.strip():
        return []
    collection = _collection(data_dir)
    total = collection.count()
    dense_hits = []
    if total:
        vector = embed([query])[0]
        found = collection.query(
            query_embeddings=[vector],
            n_results=min(24, total),
            include=["documents", "metadatas", "distances"],
        )
        for text, meta, distance in zip(
            found["documents"][0],
            found["metadatas"][0],
            found["distances"][0],
        ):
            dense_hits.append(
                {
                    "text": text,
                    "title": meta["title"],
                    "page": int(meta["page"]),
                    "filename": meta["filename"],
                    "kind": meta.get("kind") or "paragraph",
                    "score": 1.0 - float(distance),
                    "from_bm25": False,
                }
            )
    return select_hits(fuse_hits(dense_hits, _lexical_hits(query, data_dir)))


def retrieval_query(previous: str | None, current: str) -> str:
    previous = (previous or "").strip()
    current = current.strip()
    if previous:
        return previous + "\n" + current
    return current
