"""OCRmyPDF backend for scanned PDFs. Original files stay untouched."""

from __future__ import annotations

import logging
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from doublet_rag.config import load_settings

logger = logging.getLogger("doublet")

_MIN_PAGE_CHARS = 40
_MIN_DOC_CHARS = 80
_MIN_PRINTABLE = 0.55


def ocrmypdf_available() -> bool:
    return shutil.which("ocrmypdf") is not None


def _page_plain_text(page) -> str:
    from mineru.utils.pdf_text_tool import get_page

    parts: list[str] = []
    for block in get_page(page).get("blocks") or []:
        for line in block.get("lines") or []:
            for span in line.get("spans") or []:
                piece = span.get("text") or ""
                if piece:
                    parts.append(piece)
    return re.sub(r"\s+", " ", " ".join(parts)).strip()


def inspect_text_layer(path: Path, sample_pages: int = 5) -> dict:
    import pypdfium2 as pdfium

    empty = {"pages": 0, "chars": 0, "low_pages": 0, "printable_ratio": 0.0, "sampled": 0}
    try:
        document = pdfium.PdfDocument(str(path))
    except Exception:
        logger.debug("cannot inspect text layer for %s", path, exc_info=True)
        return empty
    try:
        count = len(document)
        if count == 0:
            return {"pages": 0, "chars": 0, "low_pages": 0, "printable_ratio": 0.0}
        indexes = list(range(count))
        if count > sample_pages:
            step = max(1, count // sample_pages)
            indexes = list(range(0, count, step))[:sample_pages]
        total_chars = 0
        low_pages = 0
        printable = 0
        for index in indexes:
            text = _page_plain_text(document[index])
            total_chars += len(text)
            if len(text) < _MIN_PAGE_CHARS:
                low_pages += 1
            if text:
                printable += sum(1 for char in text if char.isprintable() and not char.isspace())
        all_chars = total_chars or 1
        ratio = printable / all_chars if total_chars else 0.0
        return {
            "pages": count,
            "chars": total_chars,
            "low_pages": low_pages,
            "printable_ratio": ratio,
            "sampled": len(indexes),
        }
    finally:
        document.close()


def needs_ocr(path: Path) -> bool:
    settings = load_settings()
    if not settings.get("ocr_enabled", True):
        return False
    if not settings.get("ocr_auto_detect", True):
        return False
    stats = inspect_text_layer(path)
    if stats["pages"] == 0:
        return False
    if stats["chars"] < _MIN_DOC_CHARS:
        return True
    if stats["low_pages"] >= stats["sampled"]:
        return True
    if stats["chars"] < 200 and stats["printable_ratio"] < _MIN_PRINTABLE:
        return True
    return False


def run_ocr(path: Path, data_dir: Path) -> tuple[Path | None, str]:
    """Return an OCR PDF path in data/parsed/ or an error message."""
    settings = load_settings()
    if not settings.get("ocr_enabled", True):
        return None, "OCR 已关闭"
    if not ocrmypdf_available():
        return None, "未安装 ocrmypdf，扫描版 PDF 暂不能纳入"
    parsed = Path(data_dir) / "parsed"
    parsed.mkdir(parents=True, exist_ok=True)
    digest = path.stat().st_mtime_ns
    target = parsed / f"{path.stem}.{digest}.ocr.pdf"
    if target.is_file() and target.stat().st_size > 0:
        return target, ""
    timeout = int(settings.get("ocr_timeout_seconds") or 600)
    with tempfile.TemporaryDirectory(dir=parsed) as tmp:
        temp_out = Path(tmp) / "ocr.pdf"
        cmd = [
            "ocrmypdf",
            "--skip-text",
            "--optimize",
            "0",
            str(path),
            str(temp_out),
        ]
        try:
            subprocess.run(
                cmd,
                check=True,
                capture_output=True,
                text=True,
                timeout=timeout,
            )
        except FileNotFoundError:
            return None, "未安装 ocrmypdf，扫描版 PDF 暂不能纳入"
        except subprocess.TimeoutExpired:
            return None, f"OCR 超时（{timeout} 秒）"
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or exc.stdout or str(exc)).strip().splitlines()
            return None, detail[0] if detail else "OCR 失败"
        if not temp_out.is_file() or temp_out.stat().st_size == 0:
            return None, "OCR 没有生成可用文字层"
        shutil.copy2(temp_out, target)
    return target, ""