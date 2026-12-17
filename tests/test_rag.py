"""Index updates and answer parsing, without loading the language model."""

import re
import tempfile
import unittest
from pathlib import Path

import fitz

from doublet_rag.answer import parse_answer
from doublet_rag.ask import answer_question
from doublet_rag.corpus import (
    clean_block,
    extract_paper,
    is_reference_heading,
    retrieve,
    retrieval_query,
    select_hits,
    sync,
)


def fake_embed(texts):
    vectors = []
    for text in texts:
        values = [0.0] * 256
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            values[hash(token) % 32] += 1.0
        norm = sum(value * value for value in values) ** 0.5 or 1.0
        vectors.append([value / norm for value in values])
    return vectors


def write_pdf(folder: Path, name: str, body: str, title: str = "Doublet Rate in Droplets") -> Path:
    path = folder / name
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 48), title, fontsize=22)
    page.insert_textbox(
        fitz.Rect(72, 96, 520, 740),
        body,
        fontsize=11,
    )
    doc.save(path)
    doc.close()
    return path


class ParseTests(unittest.TestCase):
    def test_clean_block_joins_a_wrapped_word(self):
        self.assertEqual(clean_block("dou-\nblet rate"), "doublet rate")

    def test_reference_heading(self):
        self.assertTrue(is_reference_heading("References"))
        self.assertFalse(is_reference_heading("See the references in the methods."))

    def test_select_hits_caps_papers_and_drops_weak_scores(self):
        hits = []
        for paper in ("a.pdf", "b.pdf", "c.pdf", "d.pdf"):
            for score in (0.9, 0.8, 0.7):
                hits.append({"filename": paper, "score": score, "text": paper})
        hits.append({"filename": "a.pdf", "score": 0.2, "text": "weak"})
        chosen = select_hits(hits)
        self.assertEqual(len(chosen), 6)
        self.assertEqual(sum(1 for hit in chosen if hit["filename"] == "a.pdf"), 2)
        self.assertNotIn("weak", [hit["text"] for hit in chosen])

    def test_parse_answer_keeps_glosses_with_passages(self):
        conclusion, glosses = parse_answer("结论：双胞率随细胞数上升。\n释义：\n1. 第一段。\n2. 第二段。", 2)
        self.assertEqual(conclusion, "双胞率随细胞数上升。")
        self.assertEqual(glosses, ["第一段。", "第二段。"])

    def test_retrieval_query_uses_the_previous_question_only(self):
        self.assertEqual(retrieval_query("双胞率呢", "那篇的阈值"), "双胞率呢\n那篇的阈值")
        self.assertEqual(retrieval_query(None, "双胞率"), "双胞率")


class SyncTests(unittest.TestCase):
    def test_add_change_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            data_dir = root / "data"
            pdf_dir.mkdir()
            body = (
                "Quartz velvet calibration occupy callers in a doublet paragraph "
                "that is long enough to be stored."
            )
            write_pdf(pdf_dir, "note.pdf", body)
            calls = {"n": 0}

            def embed(texts):
                calls["n"] += 1
                return fake_embed(texts)

            rows = sync(pdf_dir, data_dir, embed)
            self.assertEqual(rows[0]["status"], "included")
            self.assertGreater(rows[0]["chunks"], 0)
            self.assertEqual(calls["n"], 1)

            sync(pdf_dir, data_dir, embed)
            self.assertEqual(calls["n"], 1)

            revised = (
                "Triplets counted as multiplets inside amber captures after the revision "
                "and this replacement paragraph is also long enough for the index."
            )
            write_pdf(pdf_dir, "note.pdf", revised)
            sync(pdf_dir, data_dir, embed)
            self.assertEqual(calls["n"], 2)
            hits = retrieve("triplets multiplets amber captures", data_dir, fake_embed)
            self.assertTrue(hits)
            self.assertTrue(all("triplet" in hit["text"].lower() for hit in hits))
            self.assertEqual(
                retrieve("quartz velvet calibration occupy", data_dir, fake_embed),
                [],
            )

            (pdf_dir / "note.pdf").unlink()
            rows = sync(pdf_dir, data_dir, embed)
            self.assertEqual(rows, [])
            self.assertEqual(retrieve("doublet", data_dir, fake_embed), [])

    def test_blank_pdf_is_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            pdf_dir.mkdir()
            doc = fitz.open()
            doc.new_page()
            doc.save(pdf_dir / "scan.pdf")
            doc.close()
            rows = sync(pdf_dir, root / "data", fake_embed)
            self.assertEqual(rows[0]["status"], "excluded")
            self.assertIn("没有可选中文字", rows[0]["reason"])

    def test_reference_list_is_not_indexed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            path = write_pdf(
                folder,
                "paper.pdf",
                "Methods describe how doublet callers were compared on the same droplets using eight benchmark pipelines today.",
            )
            doc = fitz.open(path)
            page = doc[0]
            page.insert_text((72, 400), "References", fontsize=16)
            page.insert_text(
                (72, 430),
                "Smith A. A paper that should stay out of the index because it is only a citation.",
                fontsize=11,
            )
            doc.saveIncr()
            doc.close()
            _title, reason, paragraphs = extract_paper(path)
            self.assertEqual(reason, "")
            blob = " ".join(item["text"] for item in paragraphs)
            self.assertIn("doublet callers", blob)
            self.assertNotIn("Smith A", blob)


class AskTests(unittest.TestCase):
    def test_no_passage_skips_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            pdf_dir.mkdir()
            seen = []

            def generate(question, passages, previous=None):
                seen.append(question)
                return "不应出现", []

            result = answer_question(
                pdf_dir,
                root / "data",
                "双胞率",
                None,
                fake_embed,
                generate,
            )
            self.assertEqual(result["conclusion"], "库里没有依据。")
            self.assertEqual(result["citations"], [])
            self.assertEqual(seen, [])

    def test_previous_question_retrieves_and_gloss_stays_with_the_passage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            pdf_dir.mkdir()
            write_pdf(
                pdf_dir,
                "note.pdf",
                "Quartz velvet calibration occupy callers doublet threshold "
                "forty two percent today and the paragraph is long enough.",
            )

            def generate(question, passages, previous=None):
                self.assertEqual(previous, "quartz velvet calibration")
                self.assertEqual(question, "它是多少")
                self.assertIn("quartz", passages[0]["text"].lower())
                return "阈值写在段落里。", ["这段给出了阈值。"]

            result = answer_question(
                pdf_dir,
                root / "data",
                "它是多少",
                "quartz velvet calibration",
                fake_embed,
                generate,
            )
            self.assertEqual(result["conclusion"], "阈值写在段落里。")
            citation = result["citations"][0]
            self.assertEqual(citation["gloss"], "这段给出了阈值。")
            self.assertEqual(citation["page"], 1)
            self.assertNotIn("score", citation)
            self.assertIn("quartz", citation["text"].lower())


if __name__ == "__main__":
    unittest.main()
