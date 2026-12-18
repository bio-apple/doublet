"""Keep a paragraph index aligned with the pdf folder."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path

from doublet_rag.chunking import (
    attach_context,
    drop_context,
    drop_other_context,
    parent_rows,
    save_context,
)
from doublet_rag.embed import EMBEDDING_DIM, EMBEDDING_MODEL

ROOT = Path(__file__).resolve().parents[1]
PDF_DIR = ROOT / "pdf"
DATA_DIR = ROOT / "data"

MIN_CHARS = 80
MIN_SENTENCE = 20
MIN_SIMILARITY = 0.40
MAX_HITS = 6
MAX_PER_PAPER = 2
# Reciprocal rank fusion of the dense list and the keyword list: 1 / (RRF_K + rank).
RRF_K = 60
MAX_CHUNK_CHARS = 1200
MAX_TABLE_CHARS = 2000
TAIL_MERGE_CHARS = 80
PARSER_ID = "mineru-pdftext-hybrid-v2"
LEXICAL_SCHEMA_VERSION = 1
REF_HEADING = re.compile(
    r"^(references|bibliography|literature cited|参考文献)\b",
    re.IGNORECASE,
)
FIGURE_CAPTION = re.compile(r"^(figure|fig\.|图)\s*S?\s*\d", re.IGNORECASE)
TABLE_CAPTION = re.compile(r"^(table|表)\s*S?\s*\d", re.IGNORECASE)
SENTENCE_END = re.compile(r"[.?!。！？]$")
SKIP_BLOCK_TYPES = {"header", "footer", "page_number", "aside_text"}
REFERENCE_TYPES = {"ref_text", "reference"}
_SECTION_HEADING_RES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^(?:\d+\.?\s*)?abstract\s*:?\s*$", re.IGNORECASE), "abstract"),
    (re.compile(r"^(?:\d+\.?\s*)?introduction\s*:?\s*$", re.IGNORECASE), "introduction"),
    (
        re.compile(
            r"^(?:\d+\.?\s*)?(?:materials\s+and\s+methods|methods)\s*:?\s*$",
            re.IGNORECASE,
        ),
        "methods",
    ),
    (re.compile(r"^(?:\d+\.?\s*)?results\s*:?\s*$", re.IGNORECASE), "results"),
    (re.compile(r"^(?:\d+\.?\s*)?discussion\s*:?\s*$", re.IGNORECASE), "discussion"),
    (re.compile(r"^(?:\d+\.?\s*)?conclusions?\s*:?\s*$", re.IGNORECASE), "conclusion"),
]
TABLE_FRAGMENT_WORDS = frozenset(
    word.lower()
    for word in (
        "Method",
        "Methods",
        "Continued",
        "Value",
        "Values",
        "Note",
        "Notes",
        "NA",
        "N/A",
    )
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


def section_heading_label(text: str) -> str | None:
    stripped = text.strip()
    if len(stripped) > 100 or SENTENCE_END.search(stripped):
        return None
    for pattern, label in _SECTION_HEADING_RES:
        if pattern.match(stripped):
            return label
    return None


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


def is_table_cell_fragment(text: str) -> bool:
    stripped = text.strip()
    if not stripped or TABLE_CAPTION.match(stripped):
        return False
    if len(stripped) >= MIN_SENTENCE and SENTENCE_END.search(stripped):
        return False
    if len(stripped) >= MIN_CHARS:
        return False
    if stripped.lower() in TABLE_FRAGMENT_WORDS:
        return True
    if " " not in stripped and len(stripped) < MIN_SENTENCE:
        return True
    return False


def split_on_sentences(text: str, max_len: int) -> list[str]:
    if len(text) <= max_len:
        return [text]
    parts = re.split(r"(?<=[。！？])|(?<=[.?!])\s+", text)
    chunks: list[str] = []
    current = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        candidate = f"{current} {part}".strip() if current else part
        if current and len(candidate) > max_len:
            chunks.append(current)
            current = part
        else:
            current = candidate
    if current:
        chunks.append(current)
    if not chunks:
        chunks = [text[i : i + max_len] for i in range(0, len(text), max_len)]
    if len(chunks) >= 2 and len(chunks[-1]) < TAIL_MERGE_CHARS:
        chunks[-2] = f"{chunks[-2]} {chunks[-1]}".strip()
        chunks.pop()
    return chunks


def _append_citation(
    paragraphs: list[dict],
    text: str,
    page: int,
    kind: str,
    section: str,
    max_len: int,
) -> None:
    for piece in split_on_sentences(text, max_len):
        if kind == "paragraph" and not keep_text(piece):
            continue
        entry: dict = {"page": page, "text": piece, "kind": kind}
        if section and kind == "paragraph":
            entry["section"] = section
        paragraphs.append(entry)


class _BlockCollector:
    def __init__(self) -> None:
        self.paragraphs: list[dict] = []
        self.in_refs = False
        self.section = ""
        self._table_page: int | None = None
        self._table_parts: list[str] = []

    def _flush_table(self) -> None:
        if not self._table_parts:
            self._table_page = None
            return
        merged = " ".join(self._table_parts)
        page = self._table_page or 1
        _append_citation(self.paragraphs, merged, page, "table", "", MAX_TABLE_CHARS)
        self._table_parts = []
        self._table_page = None

    def _body_block(self, text: str, page: int) -> None:
        self._flush_table()
        kind = text_kind(text)
        _append_citation(
            self.paragraphs,
            text,
            page,
            kind,
            self.section if kind == "paragraph" else "",
            MAX_CHUNK_CHARS,
        )

    def _table_block(self, text: str, page: int) -> None:
        if self._table_page is not None and page != self._table_page:
            self._flush_table()
        if is_table_cell_fragment(text) and self._table_page == page:
            if self._table_parts:
                self._table_parts.append(text)
            return
        if self._table_page is None:
            self._table_page = page
        self._table_parts.append(text)

    def _continues_table(self, text: str, page: int) -> bool:
        if self._table_page is None or page != self._table_page:
            return False
        if section_heading_label(text) or is_reference_heading(text):
            return False
        if TABLE_CAPTION.match(text) or is_table_cell_fragment(text):
            return True
        if text_kind(text) == "table":
            return True
        if len(text) < MIN_CHARS and not SENTENCE_END.search(text):
            return True
        if keep_text(text) and text_kind(text) == "paragraph" and len(text) >= MIN_CHARS:
            return False
        return False

    def feed(self, text: str, page: int) -> None:
        if self.in_refs:
            return
        if is_reference_heading(text):
            self.in_refs = True
            self._flush_table()
            return
        label = section_heading_label(text)
        if label:
            self.section = label
            self._flush_table()
            return
        if TABLE_CAPTION.match(text):
            self._table_block(text, page)
            return
        if self._continues_table(text, page):
            self._table_block(text, page)
            return
        if is_table_cell_fragment(text):
            return
        if not keep_text(text):
            return
        self._body_block(text, page)

    def finish(self) -> list[dict]:
        self._flush_table()
        return self.paragraphs


def blocks_to_paragraphs(blocks: list[tuple[str, int]]) -> list[dict]:
    collector = _BlockCollector()
    for text, page in blocks:
        collector.feed(text, page)
    return collector.finish()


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
    blocks: list[tuple[str, int]] = []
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
        blocks.append((text, page_no))
    title = title or fallback_title
    paragraphs = blocks_to_paragraphs(blocks)
    if paragraphs:
        return title, "", paragraphs
    if raw_chars < 40:
        return title, "没有可选中文字，未纳入", []
    return title, "没有足够长的段落，未纳入", []


def _tag_extraction(paragraphs: list[dict], method: str) -> list[dict]:
    tagged = []
    for item in paragraphs:
        row = dict(item)
        row["extraction_method"] = method
        tagged.append(row)
    return tagged


def _read_pdf_blocks(path: Path) -> tuple[str, int, list[tuple[str, int]]]:
    import pypdfium2 as pdfium
    from mineru.utils.pdf_text_tool import get_page

    document = pdfium.PdfDocument(str(path))
    try:
        page_count = len(document)
        if page_count == 0:
            return path.stem, 0, []
        title = title_from_page_data(get_page(document[0])) or path.stem
        raw_chars = 0
        blocks: list[tuple[str, int]] = []
        in_refs = False
        for index in range(page_count):
            page_no = index + 1
            if in_refs:
                continue
            page_data = get_page(document[index])
            for block in page_data.get("blocks") or []:
                text = _block_text(block)
                if not text:
                    continue
                raw_chars += len(text)
                if is_reference_heading(text):
                    in_refs = True
                    break
                blocks.append((text, page_no))
        return title, raw_chars, blocks
    finally:
        document.close()


def extract_paper(path: Path, data_dir: Path | None = None) -> tuple[str, str, list[dict], str]:
    """Return title, exclusion reason, paragraphs, and extraction method.

    Native text-layer reading runs first. When the layer is too thin and OCR is
    enabled, OCRmyPDF builds a searchable copy under ``data/parsed/`` without
    modifying the file in ``pdf/``.
    """
    from doublet_rag.config import load_settings
    from doublet_rag.ocr import needs_ocr, run_ocr

    path = Path(path)
    try:
        title, raw_chars, blocks = _read_pdf_blocks(path)
    except Exception as exc:
        return path.stem, f"打不开：{exc}", [], "failed"
    paragraphs = blocks_to_paragraphs(blocks)
    if paragraphs:
        return title, "", _tag_extraction(paragraphs, "native"), "native"
    settings = load_settings()
    if data_dir and settings.get("ocr_enabled", True) and needs_ocr(path):
        ocr_path, error = run_ocr(path, data_dir)
        if ocr_path is not None:
            try:
                title, ocr_chars, ocr_blocks = _read_pdf_blocks(ocr_path)
            except Exception as exc:
                return path.stem, f"OCR 后仍打不开：{exc}", [], "failed"
            paragraphs = blocks_to_paragraphs(ocr_blocks)
            if paragraphs:
                return title, "", _tag_extraction(paragraphs, "ocr"), "ocr"
            raw_chars = ocr_chars
        elif error:
            return path.stem, error, [], "failed"
    if raw_chars < 40:
        return title, "没有可选中文字，未纳入", [], "native"
    return title, "没有足够长的段落，未纳入", [], "native"


def load_manifest(data_dir: Path) -> dict:
    path = Path(data_dir) / "manifest.json"
    if not path.exists():
        return {"files": {}}
    return json.loads(path.read_text())


def save_manifest(data_dir: Path, manifest: dict) -> None:
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    path = data_dir / "manifest.json"
    tmp = path.with_name("manifest.json.tmp")
    payload = json.dumps(manifest, ensure_ascii=False, indent=2)
    tmp.write_text(payload, encoding="utf-8")
    with tmp.open("rb") as handle:
        os.fsync(handle.fileno())
    os.replace(tmp, path)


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
                    "extraction_method": record.get("extraction_method") or "",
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


def _count_generation(collection, filename: str, generation: str) -> int:
    found = collection.get(
        where={"$and": [{"filename": filename}, {"generation": generation}]}
    )
    return len(found.get("ids") or [])


def _count_file(collection, filename: str) -> int:
    found = collection.get(where={"filename": filename})
    return len(found.get("ids") or [])


def _ids_for_file(collection, filename: str) -> list[str]:
    found = collection.get(where={"filename": filename})
    return list(found.get("ids") or [])


def _drop_file(collection, filename: str, data_dir: Path | None = None) -> None:
    if _count_file(collection, filename):
        collection.delete(where={"filename": filename})
    if data_dir is not None:
        drop_context(data_dir, filename)


def _delete_ids(collection, ids: list[str]) -> None:
    for start in range(0, len(ids), 128):
        collection.delete(ids=ids[start : start + 128])


def vectors_ready(vectors: list, count: int) -> bool:
    if len(vectors) != count or count == 0:
        return False
    return all(len(vector) == EMBEDDING_DIM for vector in vectors)


def _chunk_id(generation: str, index: int) -> str:
    return f"{generation}:{index}"


def _index_file(
    collection,
    name: str,
    digest: str,
    title: str,
    paragraphs: list[dict],
    vectors: list,
    data_dir: Path,
) -> str:
    """Write a new generation beside the old one. The caller switches after this returns."""
    generation = uuid.uuid4().hex
    new_ids = [_chunk_id(generation, index) for index in range(len(paragraphs))]
    metadatas = []
    for item, chunk_id in zip(paragraphs, new_ids):
        meta = {
            "filename": name,
            "title": title,
            "page": item["page"],
            "sha256": digest,
            "kind": item.get("kind") or "paragraph",
            "generation": generation,
        }
        if item.get("section"):
            meta["section"] = item["section"]
        metadatas.append(meta)
    context_rows = parent_rows(name, generation, new_ids, paragraphs)
    for meta, row in zip(metadatas, context_rows):
        meta["parent_id"] = row["parent_id"]
        meta["chunk_type"] = row["chunk_type"]
    save_context(data_dir, context_rows)
    documents = [item["text"] for item in paragraphs]
    try:
        for start in range(0, len(new_ids), 128):
            end = start + 128
            collection.add(
                ids=new_ids[start:end],
                embeddings=vectors[start:end],
                documents=documents[start:end],
                metadatas=metadatas[start:end],
            )
        _insert_lexical(data_dir, name, paragraphs, title, generation, new_ids)
        _verify_generation(collection, data_dir, name, generation, paragraphs, new_ids)
    except Exception:
        _delete_ids(collection, new_ids)
        _drop_generation(data_dir, name, generation)
        raise
    return generation


@contextmanager
def _exclusive_sync(data_dir: Path):
    """One sync at a time, including across Streamlit sessions in this process."""
    data_dir.mkdir(parents=True, exist_ok=True)
    handle = (data_dir / ".sync.lock").open("a+")
    try:
        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def sync(pdf_dir: Path, data_dir: Path, embed, on_progress=None) -> list[dict]:
    """Index new and changed PDFs, drop deleted ones, skip unchanged files.

    A second call waits until this one finishes, so two questions cannot
    delete each other's index generation.
    """
    pdf_dir = Path(pdf_dir)
    data_dir = Path(data_dir)
    with _exclusive_sync(data_dir):
        return _sync(pdf_dir, data_dir, embed, on_progress)


def _sync(pdf_dir: Path, data_dir: Path, embed, on_progress=None) -> list[dict]:
    on_progress = on_progress or (lambda _message: None)
    manifest = load_manifest(data_dir)
    files = manifest.setdefault("files", {})
    collection = _collection(data_dir)
    on_disk = list_pdfs(pdf_dir)
    names = {path.name for path in on_disk}
    changed = False

    on_progress("正在检查 pdf 文件夹里的论文…")

    for name in list(files):
        if name not in names:
            on_progress(f"正在移除：{name}")
            _drop_file(collection, name, data_dir)
            _drop_lexical(data_dir, name)
            del files[name]
            save_manifest(data_dir, manifest)
            changed = True

    digests = {path.name: sha256_file(path) for path in on_disk}
    first_for_digest: dict[str, str] = {}
    for path in on_disk:
        first_for_digest.setdefault(digests[path.name], path.name)

    for path in on_disk:
        name = path.name
        digest = digests[name]
        winner = first_for_digest[digest]
        record = files.get(name)
        if winner != name:
            if (
                record
                and record.get("status") == "duplicate"
                and record.get("sha256") == digest
                and record.get("same_as") == winner
                and record.get("parser") == PARSER_ID
            ):
                continue
            on_progress(f"与 {winner} 是同一份文件：{name}")
            changed = True
            _drop_file(collection, name, data_dir)
            _drop_lexical(data_dir, name)
            files[name] = {
                "filename": name,
                "title": path.stem,
                "status": "duplicate",
                "reason": f"与 {winner} 是同一份文件",
                "same_as": winner,
                "chunks": 0,
                "sha256": digest,
                "parser": PARSER_ID,
            }
            save_manifest(data_dir, manifest)
            continue
        record = files.get(name)
        retry_ocr = (
            record
            and record.get("status") == "excluded"
            and (
                "没有可选中文字" in (record.get("reason") or "")
                or "未安装 ocrmypdf" in (record.get("reason") or "")
            )
        )
        if (
            record
            and record.get("sha256") == digest
            and record.get("parser") == PARSER_ID
            and not retry_ocr
        ):
            if record.get("status") == "excluded":
                continue
            generation = record.get("generation") or ""
            if (
                record.get("status") == "included"
                and record.get("embedding_model") == EMBEDDING_MODEL
                and generation
                and _count_generation(collection, name, generation) == record.get("chunks")
            ):
                _drop_other_generations(collection, data_dir, name, generation)
                continue

        from doublet_rag.ocr import needs_ocr as pdf_needs_ocr

        if pdf_needs_ocr(path):
            on_progress(f"正在 OCR《{name}》…")
        else:
            on_progress(f"正在读取《{name}》的文字层…")
        changed = True
        title, reason, paragraphs, extraction_method = extract_paper(path, data_dir)
        if reason or not paragraphs:
            _drop_file(collection, name, data_dir)
            _drop_lexical(data_dir, name)
            files[name] = {
                "filename": name,
                "title": title,
                "status": "excluded",
                "reason": reason or "没有可引用的段落，未纳入",
                "chunks": 0,
                "sha256": digest,
                "parser": PARSER_ID,
                "extraction_method": extraction_method,
            }
            save_manifest(data_dir, manifest)
            on_progress(f"未纳入：{name}（{files[name]['reason']}）")
            continue
        if extraction_method == "ocr":
            on_progress(f"已通过 OCR 读取《{name}》")

        on_progress(f"正在把段落变成向量：{title}")
        try:
            vectors = embed([item["text"] for item in paragraphs])
        except Exception:
            on_progress(f"向量化失败，保留旧索引：{name}")
            continue
        if not vectors_ready(vectors, len(paragraphs)):
            on_progress(f"向量条数或长度不符，保留旧索引：{name}")
            continue

        on_progress(f"正在写入检索索引：{title}")
        try:
            generation = _index_file(
                collection, name, digest, title, paragraphs, vectors, data_dir
            )
        except Exception:
            on_progress(f"写入索引失败，保留旧索引：{name}")
            continue

        files[name] = {
            "filename": name,
            "title": title,
            "status": "included",
            "reason": "",
            "chunks": len(paragraphs),
            "sha256": digest,
            "parser": PARSER_ID,
            "embedding_model": EMBEDDING_MODEL,
            "generation": generation,
            "extraction_method": extraction_method,
        }
        save_manifest(data_dir, manifest)
        _drop_other_generations(collection, data_dir, name, generation)

    if not changed:
        on_progress("文献没有变化")
    return sidebar_rows(pdf_dir, manifest)


def _lexical_path(data_dir: Path) -> Path:
    return Path(data_dir) / "lexical.sqlite"


def _lexical(data_dir: Path) -> sqlite3.Connection:
    path = _lexical_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    _ensure_lexical_schema(connection)
    return connection


def _ensure_lexical_schema(connection: sqlite3.Connection) -> None:
    schema = """
        CREATE VIRTUAL TABLE passages USING fts5(
            body,
            filename UNINDEXED,
            title UNINDEXED,
            page UNINDEXED,
            kind UNINDEXED,
            generation UNINDEXED,
            doc_id UNINDEXED
        )
    """
    connection.execute(
        "CREATE TABLE IF NOT EXISTS schema_meta (version INTEGER NOT NULL)"
    )
    names = {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    row = connection.execute("SELECT version FROM schema_meta").fetchone()
    version = None if row is None else int(row[0])
    columns = (
        [info[1] for info in connection.execute("PRAGMA table_info(passages)")]
        if "passages" in names
        else []
    )
    current = "generation" in columns and "doc_id" in columns
    if current and version == LEXICAL_SCHEMA_VERSION:
        return
    if current and version is None:
        _write_schema_version(connection)
        connection.commit()
        return
    if "passages" in names:
        connection.execute("ALTER TABLE passages RENAME TO passages_old")
        connection.execute(schema)
        connection.execute(
            """
            INSERT INTO passages(body, filename, title, page, kind, generation, doc_id)
            SELECT body, filename, COALESCE(title, ''), COALESCE(page, ''), COALESCE(kind, ''), '', ''
            FROM passages_old
            """
        )
        connection.execute("DROP TABLE passages_old")
    else:
        connection.execute(schema)
    _write_schema_version(connection)
    connection.commit()


def _write_schema_version(connection: sqlite3.Connection) -> None:
    connection.execute("DELETE FROM schema_meta")
    connection.execute(
        "INSERT INTO schema_meta(version) VALUES (?)",
        (LEXICAL_SCHEMA_VERSION,),
    )


def _drop_lexical(data_dir: Path, filename: str) -> None:
    if not _lexical_path(data_dir).exists():
        return
    connection = _lexical(data_dir)
    try:
        connection.execute("DELETE FROM passages WHERE filename = ?", (filename,))
        connection.commit()
    finally:
        connection.close()


def _insert_lexical(
    data_dir: Path,
    filename: str,
    paragraphs: list[dict],
    title: str,
    generation: str,
    doc_ids: list[str],
) -> None:
    connection = _lexical(data_dir)
    try:
        connection.executemany(
            """
            INSERT INTO passages(body, filename, title, page, kind, generation, doc_id)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    item["text"],
                    filename,
                    title,
                    str(item["page"]),
                    item.get("kind") or "paragraph",
                    generation,
                    doc_id,
                )
                for item, doc_id in zip(paragraphs, doc_ids)
            ],
        )
        connection.commit()
    finally:
        connection.close()


def _drop_generation(data_dir: Path, filename: str, generation: str) -> None:
    if not generation or not _lexical_path(data_dir).exists():
        return
    connection = _lexical(data_dir)
    try:
        connection.execute(
            "DELETE FROM passages WHERE filename = ? AND generation = ?",
            (filename, generation),
        )
        connection.commit()
    finally:
        connection.close()
    drop_context(data_dir, filename, generation)


def _drop_other_generations(collection, data_dir: Path, filename: str, generation: str) -> None:
    found = collection.get(where={"filename": filename}, include=["metadatas"])
    stale = [
        chunk_id
        for chunk_id, meta in zip(found.get("ids") or [], found.get("metadatas") or [])
        if (meta or {}).get("generation") != generation
    ]
    if stale:
        _delete_ids(collection, stale)
    if not _lexical_path(data_dir).exists():
        return
    connection = _lexical(data_dir)
    try:
        connection.execute(
            """
            DELETE FROM passages
            WHERE filename = ? AND (generation IS NULL OR generation != ?)
            """,
            (filename, generation),
        )
        connection.commit()
    finally:
        connection.close()
    drop_other_context(data_dir, filename, generation)


def _verify_generation(
    collection,
    data_dir: Path,
    filename: str,
    generation: str,
    paragraphs: list[dict],
    doc_ids: list[str],
) -> None:
    found = collection.get(
        where={"$and": [{"filename": filename}, {"generation": generation}]},
        include=["documents", "metadatas"],
    )
    chroma_rows = sorted(
        (int(meta["page"]), document, chunk_id)
        for chunk_id, document, meta in zip(
            found.get("ids") or [],
            found.get("documents") or [],
            found.get("metadatas") or [],
        )
    )
    expected = sorted(
        (item["page"], item["text"], doc_id)
        for item, doc_id in zip(paragraphs, doc_ids)
    )
    if chroma_rows != expected:
        raise RuntimeError("chroma generation does not match the paragraphs")
    connection = _lexical(data_dir)
    try:
        rows = connection.execute(
            """
            SELECT body, page, doc_id FROM passages
            WHERE filename = ? AND generation = ?
            """,
            (filename, generation),
        ).fetchall()
    finally:
        connection.close()
    lexical_rows = sorted((int(page), body, doc_id) for body, page, doc_id in rows)
    if lexical_rows != expected:
        raise RuntimeError("lexical generation does not match the paragraphs")


def _active_generations(data_dir: Path) -> dict[str, str]:
    files = load_manifest(data_dir).get("files") or {}
    return {
        name: record.get("generation") or ""
        for name, record in files.items()
        if record.get("generation")
    }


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
    fetch_limit = max(64, limit * 4)
    connection = _lexical(data_dir)
    try:
        rows = connection.execute(
            """
            SELECT body, filename, title, page, kind, generation
            FROM passages
            WHERE passages MATCH ?
            ORDER BY bm25(passages)
            LIMIT ?
            """,
            (match, fetch_limit),
        ).fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        connection.close()
    active = _active_generations(data_dir)
    hits = []
    for body, filename, title, page, kind, generation in rows:
        wanted = active.get(filename)
        if wanted and generation != wanted:
            continue
        hits.append(
            {
                "text": body,
                "title": title,
                "page": int(page),
                "filename": filename,
                "kind": kind or "paragraph",
                "score": 0.0,
                "from_bm25": True,
                "generation": generation or "",
            }
        )
        if len(hits) >= limit:
            break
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
            slot["fused"] += 1.0 / (RRF_K + rank)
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


def retrieve_fused(
    query: str,
    data_dir: Path,
    embed,
    dense_k: int | None = None,
    sparse_k: int | None = None,
) -> list[dict]:
    from doublet_rag.config import load_settings

    if not query.strip():
        return []
    settings = load_settings()
    dense_k = int(dense_k if dense_k is not None else settings["dense_k"])
    sparse_k = int(sparse_k if sparse_k is not None else settings["sparse_k"])
    collection = _collection(data_dir)
    total = collection.count()
    active = _active_generations(data_dir)
    dense_hits = []
    if total:
        vector = embed([query])[0]
        found = collection.query(
            query_embeddings=[vector],
            n_results=min(dense_k, total),
            include=["documents", "metadatas", "distances"],
        )
        for text, meta, distance in zip(
            found["documents"][0],
            found["metadatas"][0],
            found["distances"][0],
        ):
            hit = {
                "text": text,
                "title": meta["title"],
                "page": int(meta["page"]),
                "filename": meta["filename"],
                "kind": meta.get("kind") or "paragraph",
                "score": 1.0 - float(distance),
                "from_bm25": False,
                "generation": meta.get("generation") or "",
                "parent_id": meta.get("parent_id") or "",
                "chunk_type": meta.get("chunk_type") or meta.get("kind") or "paragraph",
            }
            wanted = active.get(meta["filename"])
            if wanted and (meta.get("generation") or "") != wanted:
                continue
            if meta.get("section"):
                hit["section"] = meta["section"]
            dense_hits.append(hit)
    lexical = _lexical_hits(keyword_terms(query), data_dir, limit=sparse_k)
    keyed = {(h["filename"], h["page"], h["text"]): h for h in dense_hits}
    for hit in lexical:
        key = (hit["filename"], hit["page"], hit["text"])
        if key in keyed and keyed[key].get("section"):
            hit["section"] = keyed[key]["section"]
    return attach_context(data_dir, fuse_hits(dense_hits, lexical))


def retrieve(query: str, data_dir: Path, embed) -> list[dict]:
    from doublet_rag.config import load_settings

    settings = load_settings()
    fused = retrieve_fused(query, data_dir, embed)
    return select_hits(
        fused,
        min_similarity=float(settings["min_similarity"]),
        max_hits=int(settings["max_hits"]),
        max_per_paper=int(settings["max_per_paper"]),
    )


TERM_ENGLISH = (
    ("异型双胞", "heterotypic"),
    ("同型双胞", "homotypic"),
    ("双胞检测", "doublet detection"),
    ("供体分配", "demultiplexing"),
    ("多胞", "multiplet"),
    ("灵敏度", "sensitivity"),
    ("假阳性", "false positive"),
    ("双胞", "doublet"),
)


def keyword_terms(text: str) -> str:
    """Add the glossary's English names for keyword search. The vector query stays as written."""
    found = [english for chinese, english in TERM_ENGLISH if chinese in text]
    if not found:
        return text
    return text + "\n" + " ".join(found)


def retrieval_query(previous: str | None, current: str) -> str:
    previous = (previous or "").strip()
    current = current.strip()
    if previous:
        return previous + "\n" + current
    return current
