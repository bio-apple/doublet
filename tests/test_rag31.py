"""Doublet RAG 3.1: reranker, translation, OCR."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from doublet_rag.config import load_settings
from doublet_rag.ocr import needs_ocr, ocrmypdf_available, run_ocr
from doublet_rag.reranker import RerankerBackend
from doublet_rag.translation import protected_terms, translate


class Rag31Tests(unittest.TestCase):
    def test_reranker_preserves_metadata_and_fallback(self):
        hits = [
            {
                "filename": "a.pdf",
                "page": 1,
                "text": "homotypic doublets are rare",
                "score": 0.42,
                "from_bm25": True,
            },
            {
                "filename": "b.pdf",
                "page": 2,
                "text": "heterotypic doublets appear often",
                "score": 0.33,
                "from_bm25": False,
            },
        ]
        ranked, mode = RerankerBackend().rerank(
            "homotypic",
            hits,
            top_k=1,
            settings={**load_settings(), "reranker_enabled": False},
        )
        self.assertEqual(mode, "fused")
        self.assertEqual(ranked[0]["score"], 0.42)
        self.assertNotIn("rerank_score", ranked[0])

        def scorer(query, text):
            return 1.0 if "heterotypic" in text else 0.0

        ranked2, mode2 = RerankerBackend().rerank(
            "heterotypic",
            hits,
            top_k=2,
            settings={**load_settings(), "reranker_enabled": True},
            scorer=scorer,
        )
        self.assertEqual(mode2, "reranker")
        self.assertEqual(ranked2[0]["text"], hits[1]["text"])
        self.assertEqual(ranked2[0]["score"], 0.33)
        self.assertIn("rerank_score", ranked2[0])

    def test_translation_protects_terms_and_caches(self):
        self.assertIn("homotypic doublet", protected_terms())
        with patch("doublet_rag.translation._qwen_translate", side_effect=RuntimeError("no mlx")):
            with tempfile.TemporaryDirectory() as tmp:
                data = Path(tmp)
                result = translate(
                    "Scrublet finds homotypic doublet cells.",
                    "en",
                    "zh",
                    data_dir=data,
                )
                self.assertIn("Scrublet", result["translated_text"])
                self.assertEqual(result["translation_backend"], "terminology-fallback")
                again = translate(
                    "Scrublet finds homotypic doublet cells.",
                    "en",
                    "zh",
                    data_dir=data,
                )
                self.assertEqual(again["translation_backend"], "terminology-fallback")

    def test_ocr_missing_engine(self):
        self.assertFalse(ocrmypdf_available())
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            pdf = Path(tmp) / "scan.pdf"
            pdf.write_bytes(b"%PDF-1.4\n")
            path, error = run_ocr(pdf, data)
            self.assertIsNone(path)
            self.assertIn("ocrmypdf", error)

    @patch("doublet_rag.ocr.inspect_text_layer", return_value={"pages": 2, "chars": 5, "low_pages": 2, "printable_ratio": 0.1, "sampled": 2})
    def test_needs_ocr_on_thin_text(self, _mock):
        self.assertTrue(needs_ocr(Path("fake.pdf")))

    @patch("doublet_rag.ocr.inspect_text_layer", return_value={"pages": 10, "chars": 5000, "low_pages": 0, "printable_ratio": 0.9, "sampled": 5})
    def test_needs_ocr_false_on_text_pdf(self, _mock):
        self.assertFalse(needs_ocr(Path("paper.pdf")))

    @patch("doublet_rag.ocr.shutil.which", return_value="/usr/bin/ocrmypdf")
    @patch("doublet_rag.ocr.subprocess.run")
    def test_ocr_success_mock(self, mock_run, _which):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            source = Path(tmp) / "scan.pdf"
            source.write_bytes(b"%PDF-1.4\n")
            captured = {}

            def fake_run(cmd, check, capture_output, text, timeout):
                captured["cmd"] = cmd
                out = Path(cmd[-1])
                out.write_bytes(b"%PDF-1.4 OCR\n")

            mock_run.side_effect = fake_run
            path, error = run_ocr(source, data)
            self.assertEqual(error, "")
            self.assertIsNotNone(path)
            self.assertTrue(path.is_file())


if __name__ == "__main__":
    unittest.main()