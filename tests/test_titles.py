"""First-page titles from the papers in pdf/."""

import unittest
from pathlib import Path

from doublet_rag.corpus import title_from_page_data

ROOT = Path(__file__).resolve().parents[1]
PDF_DIR = ROOT / "pdf"

# A distinctive prefix of each paper's real title. Filename stems must not win.
EXPECTED = {
    "2020-": "Benchmarking Computational Doublet-Detection",
    "2021-": "Protocol for executing and benchmarking",
    "Demuxafy": "Demuxafy",
    "Synthetic": "Synthetic DNA barcodes",
    "2025-": "Improving doublet cell removal",
}


class RealPdfTitleTests(unittest.TestCase):
    def test_front_page_titles_are_paper_titles(self):
        import pypdfium2 as pdfium
        from mineru.utils.pdf_text_tool import get_page

        pdfs = sorted(PDF_DIR.glob("*.pdf"))
        self.assertGreaterEqual(len(pdfs), len(EXPECTED))
        seen = set()
        for path in pdfs:
            document = pdfium.PdfDocument(str(path))
            try:
                title = title_from_page_data(get_page(document[0])) or ""
            finally:
                document.close()
            self.assertGreaterEqual(len(title), 12, path.name)
            self.assertNotIn("@", title, path.name)
            self.assertNotEqual(title, path.stem, path.name)
            matched = [prefix for prefix in EXPECTED if prefix in path.name]
            self.assertEqual(len(matched), 1, path.name)
            self.assertIn(EXPECTED[matched[0]], title, path.name)
            seen.add(matched[0])
        self.assertEqual(seen, set(EXPECTED))


if __name__ == "__main__":
    unittest.main()
