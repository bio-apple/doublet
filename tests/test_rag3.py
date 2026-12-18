"""Doublet RAG 3.0 behavior that does not load embedding or language models."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from doublet_rag.chunking import parent_rows
from doublet_rag.config import load_settings
from doublet_rag.conversation import recent_user_questions, save_turn
from doublet_rag.evaluation import mrr, ndcg_at_k, precision_at_k, recall_at_k
from doublet_rag.evidence import assess_evidence, find_conflicts
from doublet_rag.figure_parser import parse_figures
from doublet_rag.fusion import fuse_branches
from doublet_rag.language import detect_language, resolve_response_language
from doublet_rag.metadata import paper_record
from doublet_rag.query_expansion import expand_query
from doublet_rag.query_rewriter import rewrite_query
from doublet_rag.reranker import rerank
from doublet_rag.table_parser import parse_tables
from doublet_rag.terminology import normalize_terminology
from doublet_rag.translation import translate_passage, translate_query
from doublet_rag.verification import verify_numbers


class Rag3Tests(unittest.TestCase):
    def test_language_and_follow_up(self):
        self.assertEqual(detect_language("双胞率"), "zh")
        self.assertEqual(detect_language("Scrublet"), "en")
        self.assertEqual(resolve_response_language("What is Scrublet?"), "en")
        self.assertEqual(resolve_response_language("双胞率", "en"), "en")
        rewritten = rewrite_query(
            "它有什么缺点？",
            [{"role": "user", "content": "Scrublet 的原理是什么？"}],
        )
        self.assertIn("Scrublet", rewritten)
        self.assertIn("缺点", rewritten)

    def test_terminology_keeps_distinct_terms(self):
        donor = " ".join(normalize_terminology("供体分配"))
        self.assertIn("donor assignment", donor)
        self.assertNotIn("doublet detection", donor)
        self.assertIn("sensitivity", " ".join(normalize_terminology("灵敏度")))
        self.assertNotIn("recall", normalize_terminology("灵敏度"))
        expanded = expand_query("双胞检测的灵敏度", "zh")
        self.assertIn("doublet detection", expanded["keyword_queries"])
        self.assertIn("sensitivity", expanded["keyword_queries"])

    def test_fusion_rerank_and_evidence(self):
        left = [{"filename": "a.pdf", "page": 1, "text": "Scrublet precision 0.90", "score": 0.8}]
        right = [{"filename": "b.pdf", "page": 2, "text": "Scrublet precision 0.40", "score": 0.7}]
        fused = fuse_branches([("en", left, 1), ("zh", right, 1)], k=60)
        self.assertEqual(len(fused), 2)
        self.assertGreater(fused[0]["fused"], 0)
        ranked, status = rerank(
            "precision",
            fused,
            top_k=2,
            scorer=lambda _query, text: 1 if "0.40" in text else 0,
        )
        self.assertEqual(status, "reranker")
        self.assertIn("0.40", ranked[0]["text"])
        untouched, fallback = rerank("precision", fused, top_k=2)
        self.assertEqual(fallback, "fused")
        self.assertEqual(untouched[0]["text"], fused[0]["text"])
        conflicts = find_conflicts(fused)
        self.assertEqual(conflicts[0]["metric"], "precision")
        weak = assess_evidence("测序深度下的 AUROC", [{"text": "Scrublet is a method.", "filename": "a.pdf"}])
        self.assertEqual(weak["status"], "insufficient")
        strong = assess_evidence("Scrublet precision", left)
        self.assertEqual(strong["status"], "sufficient")

    def test_numbers_tables_and_parents(self):
        passages = [
            {"text": "The precision is 0.91 on this dataset.", "page": 3, "kind": "paragraph"},
            {"text": "Recall is reported separately.", "page": 4, "kind": "paragraph"},
        ]
        self.assertEqual(
            verify_numbers("精确率是 0.91。[1] 另一项是 0.10。[1]", passages),
            "精确率是 0.91。[1] 另一项是 。[1]",
        )
        self.assertEqual(verify_numbers("精确率是 0.91。[2]", passages), "精确率是 。[2]")
        tables = parse_tables([{"kind": "table", "text": "Table 2. Performance", "page": 4}])
        self.assertEqual(tables[0]["table_id"], "Table 2")
        self.assertEqual(tables[0]["rows"], [])
        figures = parse_figures([{"kind": "figure", "text": "Figure 1. Overview", "page": 2}])
        self.assertEqual(figures[0]["figure_id"], "Figure 1")
        rows = parent_rows(
            "note.pdf",
            "gen",
            ["gen:0", "gen:1"],
            [
                {"text": "First result sentence.", "page": 1, "kind": "paragraph", "section": "results"},
                {"text": "Second result sentence.", "page": 1, "kind": "paragraph", "section": "results"},
            ],
        )
        self.assertEqual(rows[0]["parent_id"], rows[1]["parent_id"])
        self.assertIn("Second result sentence.", rows[0]["parent_text"])
        record = paper_record("note.pdf", "Note", "note.pdf")
        self.assertEqual(record["doi"], "")
        self.assertIsNone(record["year"])

    def test_translation_cache_and_metrics(self):
        self.assertIn("doublet", translate_query("双胞率", "en"))
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp)
            with patch("doublet_rag.translation._qwen_translate", side_effect=RuntimeError("no mlx")):
                first = translate_passage(data, "chunk", "Scrublet finds a doublet.", "zh")
                second = translate_passage(data, "chunk", "Scrublet finds a doublet.", "zh")
            self.assertEqual(first, second)
            self.assertIn("Scrublet", first)
            save_turn(data, "user", "双胞率是多少")
            self.assertEqual(recent_user_questions(data)[0]["content"], "双胞率是多少")
        relevant = {"a"}
        retrieved = ["b", "a", "c"]
        self.assertEqual(recall_at_k(retrieved, relevant, 2), 1)
        self.assertAlmostEqual(precision_at_k(retrieved, relevant, 2), 0.5)
        self.assertAlmostEqual(mrr(retrieved, relevant), 0.5)
        self.assertGreater(ndcg_at_k(retrieved, relevant, 2), 0)
        settings = load_settings()
        self.assertFalse(settings["reranker_enabled"])
        self.assertEqual(settings["translation_backend"], "qwen_local")
        self.assertEqual(settings["max_hits"], 6)


if __name__ == "__main__":
    unittest.main()
