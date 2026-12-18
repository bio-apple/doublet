"""Index updates and answer parsing, without loading the language model."""

import re
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from doublet_rag.answer import parse_answer
from doublet_rag.embed import EMBEDDING_DIM, EMBEDDING_MODEL
from doublet_rag.terminology import keyword_terms
from doublet_rag.ask import answer_question, failure_line
from doublet_rag.corpus import (
    LEXICAL_SCHEMA_VERSION,
    RRF_K,
    blocks_to_paragraphs,
    clean_block,
    fuse_hits,
    is_reference_heading,
    keep_text,
    load_manifest,
    paragraphs_from_document,
    split_on_sentences,
    text_kind,
    title_from_page_data,
    vectors_ready,
    retrieve,
    retrieval_query,
    select_hits,
    sync,
)


def fake_embed(texts):
    vectors = []
    for text in texts:
        values = [0.0] * EMBEDDING_DIM
        for token in re.findall(r"[a-z0-9]+", text.lower()):
            values[hash(token) % EMBEDDING_DIM] += 1.0
        norm = sum(value * value for value in values) ** 0.5 or 1.0
        vectors.append([value / norm for value in values])
    return vectors


def write_pdf(folder: Path, name: str, body: str, bodies: dict) -> Path:
    path = folder / name
    path.write_bytes(body.encode())
    bodies[name] = body
    return path


@contextmanager
def stored_text(bodies: dict):
    def read(path: Path, data_dir=None):
        body = bodies.get(path.name, "")
        if len(body.strip()) < 40:
            return path.stem, "没有可选中文字，未纳入", [], "native"
        return "Doublet Rate in Droplets", "", [{"page": 1, "text": body}], "native"

    with patch("doublet_rag.corpus.extract_paper", side_effect=read):
        yield


class ParseTests(unittest.TestCase):
    def test_clean_block_joins_a_wrapped_word(self):
        self.assertEqual(clean_block("dou-\nblet rate"), "doublet rate")

    def test_reference_heading(self):
        self.assertTrue(is_reference_heading("References"))
        self.assertFalse(is_reference_heading("See the references in the methods."))

    def test_fuse_uses_the_named_rank_constant(self):
        dense = [{"filename": "a.pdf", "page": 1, "text": "alpha", "score": 0.9}]
        fused = fuse_hits(dense, [])
        self.assertAlmostEqual(fused[0]["fused"], 1.0 / RRF_K)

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
        conclusion, glosses = parse_answer("结论：双胞率随细胞数上升。[1]\n释义：\n1. 第一段。\n2. 第二段。", 2)
        self.assertEqual(conclusion, "双胞率随细胞数上升。[1]")
        self.assertEqual(glosses, ["第一段。", "第二段。"])

    def test_unknown_passage_number_is_removed(self):
        conclusion, _glosses = parse_answer("结论：上升。[1] 下降。[9]\n释义：\n1. 一段。", 1)
        self.assertIn("[1]", conclusion)
        self.assertNotIn("[9]", conclusion)

    def test_mid_sentence_bracket_is_left_alone(self):
        conclusion, _glosses = parse_answer(
            "结论：原文写过 [12]，双胞率上升。[1]\n释义：\n1. 一段。",
            1,
        )
        self.assertIn("[12]", conclusion)
        self.assertIn("[1]", conclusion)

    def test_unknown_passage_before_punctuation_is_removed(self):
        conclusion, _glosses = parse_answer(
            "结论：上升[9]。双胞率上升。[1]\n释义：\n1. 一段。",
            1,
        )
        self.assertEqual(conclusion, "上升。双胞率上升。[1]")

    def test_sections_parse_in_either_order(self):
        conclusion, glosses = parse_answer("释义：\n1. 先写释义。\n结论：双胞率上升。[1]", 1)
        self.assertEqual(conclusion, "双胞率上升。[1]")
        self.assertEqual(glosses, ["先写释义。"])

    def test_missing_conclusion_does_not_reuse_the_gloss(self):
        conclusion, glosses = parse_answer("释义：\n1. 只有释义。", 1)
        self.assertEqual(conclusion, "库里没有依据。")
        self.assertEqual(glosses, ["只有释义。"])

    def test_title_joins_front_page_lines(self):
        page = {
            "blocks": [
                {"lines": [{"spans": [{"text": "Article"}]}]},
                {"lines": [{"spans": [{"text": "Benchmarking Computational Doublet-Detection"}]}]},
                {"lines": [{"spans": [{"text": "Methods for Single-Cell RNA Sequencing Data"}]}]},
                {"lines": [{"spans": [{"text": "Highlights"}]}]},
            ]
        }
        self.assertEqual(
            title_from_page_data(page),
            "Benchmarking Computational Doublet-Detection Methods for Single-Cell RNA Sequencing Data",
        )

    def test_short_sentence_and_captions_are_kept(self):
        self.assertTrue(keep_text("Doublet rate rises with cell loading."))
        self.assertFalse(keep_text("Methods"))
        self.assertTrue(keep_text("Figure 1. Doublet rate by caller."))
        self.assertTrue(keep_text("Table 1. Benchmark datasets and rates."))

    def test_supplementary_caption_labels(self):
        self.assertEqual(text_kind("Table S1. Supplementary rates."), "table")
        self.assertEqual(text_kind("Figure S2. Extra plots."), "figure")
        self.assertEqual(text_kind("表 S1. 补充表格。"), "table")
        self.assertEqual(text_kind("图 S2. 补充图。"), "figure")

    def test_keyword_hit_survives_a_weak_vector_score(self):
        lexical = [
            {
                "filename": "a.pdf",
                "page": 1,
                "text": "Scrublet",
                "score": 0.0,
                "from_bm25": True,
            }
        ]
        dense = [
            {
                "filename": "b.pdf",
                "page": 1,
                "text": "other",
                "score": 0.2,
                "from_bm25": False,
            }
        ]
        chosen = select_hits(fuse_hits(dense, lexical))
        self.assertEqual([hit["text"] for hit in chosen], ["Scrublet"])

    def test_failure_line_keeps_the_type_and_first_line(self):
        self.assertEqual(
            failure_line(RuntimeError("模型加载失败\n更多细节")),
            "RuntimeError: 模型加载失败",
        )
        self.assertEqual(failure_line(RuntimeError("   ")), "RuntimeError")

    def test_retrieval_query_omits_the_previous_question(self):
        self.assertEqual(retrieval_query("双胞率呢", "那篇的阈值"), "那篇的阈值")
        self.assertEqual(retrieval_query(None, "双胞率"), "双胞率")

    def test_keyword_terms_use_the_glossary(self):
        expanded = keyword_terms("异型双胞和同型双胞")
        self.assertIn("heterotypic", expanded)
        self.assertIn("homotypic", expanded)
        self.assertIn("doublet", expanded)
        self.assertIn("multiplet", keyword_terms("多胞"))
        donor = keyword_terms("供体分配")
        self.assertIn("donor assignment", donor)
        self.assertNotIn("demultiplexing", donor)
        self.assertNotIn("doublet detection", donor)
        self.assertIn("sensitivity", keyword_terms("灵敏度"))
        false_pos = keyword_terms("假阳性")
        self.assertIn("false positive", false_pos)
        detection = keyword_terms("双胞检测")
        self.assertIn("doublet detection", detection)
        self.assertIn("doublet", detection)
        self.assertNotIn("heterotypic", keyword_terms("双胞率"))
        self.assertEqual(keyword_terms("ambient RNA"), "ambient RNA")


class SyncTests(unittest.TestCase):
    def test_add_change_and_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            data_dir = root / "data"
            pdf_dir.mkdir()
            bodies: dict[str, str] = {}
            body = (
                "Quartz velvet calibration occupy callers in a doublet paragraph "
                "that is long enough to be stored."
            )
            write_pdf(pdf_dir, "note.pdf", body, bodies)
            calls = {"n": 0}

            def embed(texts):
                calls["n"] += 1
                return fake_embed(texts)

            with stored_text(bodies):
                messages: list[str] = []

                def track(message: str) -> None:
                    messages.append(message)

                rows = sync(pdf_dir, data_dir, embed, track)
                self.assertEqual(rows[0]["status"], "included")
                self.assertGreater(rows[0]["chunks"], 0)
                self.assertEqual(calls["n"], 1)
                self.assertEqual(messages[0], "正在检查 pdf 文件夹里的论文…")
                self.assertIn("正在读取《note.pdf》的文字层…", messages)
                self.assertTrue(
                    any(msg.startswith("正在把段落变成向量：") for msg in messages)
                )
                self.assertTrue(
                    any(msg.startswith("正在写入检索索引：") for msg in messages)
                )

                messages.clear()
                sync(pdf_dir, data_dir, embed, track)
                self.assertEqual(calls["n"], 1)
                self.assertEqual(messages[-1], "文献没有变化")

                revised = (
                    "Triplets counted as multiplets inside amber captures after the revision "
                    "and this replacement paragraph is also long enough for the index."
                )
                write_pdf(pdf_dir, "note.pdf", revised, bodies)
                sync(pdf_dir, data_dir, embed)
                self.assertEqual(calls["n"], 2)
                hits = retrieve(revised, data_dir, fake_embed)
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

    def test_second_sync_waits_for_the_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            data_dir = root / "data"
            pdf_dir.mkdir()
            bodies: dict[str, str] = {}
            body = (
                "Quartz velvet calibration occupy callers in a doublet paragraph "
                "that is long enough to be stored."
            )
            write_pdf(pdf_dir, "note.pdf", body, bodies)
            phase: list[str] = []
            release = threading.Event()

            def embed(texts):
                phase.append("embed-start")
                self.assertTrue(release.wait(timeout=2))
                phase.append("embed-end")
                return fake_embed(texts)

            def first():
                sync(pdf_dir, data_dir, embed)

            def second():
                sync(pdf_dir, data_dir, embed)
                phase.append("second-done")

            with stored_text(bodies):
                first_thread = threading.Thread(target=first)
                second_thread = threading.Thread(target=second)
                first_thread.start()
                deadline = time.time() + 3
                while "embed-start" not in phase and time.time() < deadline:
                    time.sleep(0.01)
                self.assertIn("embed-start", phase)
                second_thread.start()
                time.sleep(0.2)
                self.assertNotIn("second-done", phase)
                release.set()
                first_thread.join(timeout=3)
                second_thread.join(timeout=3)

            self.assertFalse(first_thread.is_alive())
            self.assertFalse(second_thread.is_alive())
            self.assertLess(phase.index("embed-end"), phase.index("second-done"))

    def test_chinese_term_finds_the_english_paragraph(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            data_dir = root / "data"
            pdf_dir.mkdir()
            bodies: dict[str, str] = {}
            body = (
                "Heterotypic doublets contain two cells of different types "
                "inside one droplet in this benchmark."
            )
            write_pdf(pdf_dir, "note.pdf", body, bodies)
            with stored_text(bodies):
                sync(pdf_dir, data_dir, fake_embed)
                hits = retrieve("异型双胞是什么", data_dir, fake_embed)
            self.assertTrue(hits)
            self.assertIn("heterotypic", hits[0]["text"].lower())

    def test_identical_bytes_are_indexed_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            data_dir = root / "data"
            pdf_dir.mkdir()
            bodies: dict[str, str] = {}
            body = (
                "Quartz velvet calibration occupy callers in a doublet paragraph "
                "that is long enough to be stored."
            )
            write_pdf(pdf_dir, "a.pdf", body, bodies)
            write_pdf(pdf_dir, "b.pdf", body, bodies)
            calls = {"n": 0}

            def embed(texts):
                calls["n"] += 1
                return fake_embed(texts)

            with stored_text(bodies):
                rows = sync(pdf_dir, data_dir, embed)
                self.assertEqual(calls["n"], 1)
                by_name = {row["filename"]: row for row in rows}
                self.assertEqual(by_name["a.pdf"]["status"], "included")
                self.assertEqual(by_name["b.pdf"]["status"], "duplicate")
                self.assertIn("a.pdf", by_name["b.pdf"]["reason"])
                hits = retrieve("quartz velvet calibration occupy", data_dir, fake_embed)
                self.assertTrue(hits)
                self.assertTrue(all(hit["filename"] == "a.pdf" for hit in hits))

                (pdf_dir / "a.pdf").unlink()
                rows = sync(pdf_dir, data_dir, embed)
                self.assertEqual(rows[0]["filename"], "b.pdf")
                self.assertEqual(rows[0]["status"], "included")
                self.assertEqual(calls["n"], 2)

    def test_lexical_schema_version_is_one(self):
        import sqlite3

        from doublet_rag.corpus import _lexical

        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            connection = _lexical(data_dir)
            try:
                version = connection.execute("SELECT version FROM schema_meta").fetchone()[0]
            finally:
                connection.close()
            again = sqlite3.connect(data_dir / "lexical.sqlite")
            try:
                stored = again.execute("SELECT version FROM schema_meta").fetchone()[0]
            finally:
                again.close()
            self.assertEqual(version, LEXICAL_SCHEMA_VERSION)
            self.assertEqual(stored, 1)

    def test_blank_pdf_is_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            pdf_dir.mkdir()
            bodies = {"scan.pdf": ""}
            write_pdf(pdf_dir, "scan.pdf", "", bodies)
            with stored_text(bodies):
                rows = sync(pdf_dir, root / "data", fake_embed)
            self.assertEqual(rows[0]["status"], "excluded")
            self.assertIn("没有可选中文字", rows[0]["reason"])

    def test_reference_list_is_not_indexed(self):
        methods = (
            "Methods describe how doublet callers were compared on the same "
            "droplets using eight benchmark pipelines today."
        )
        _title, reason, paragraphs = paragraphs_from_document(
            [
                {"type": "text", "text": methods, "page_idx": 0, "text_level": 1},
                {
                    "type": "list",
                    "sub_type": "ref_text",
                    "list_items": [
                        "Smith A. A paper that should stay out of the index because it is only a citation."
                    ],
                    "page_idx": 0,
                },
            ],
            "paper",
        )
        self.assertEqual(reason, "")
        blob = " ".join(item["text"] for item in paragraphs)
        self.assertIn("doublet callers", blob)
        self.assertNotIn("Smith A", blob)
        self.assertEqual(paragraphs[0]["page"], 1)

    def test_table_caption_merges_with_following_rows(self):
        _title, reason, paragraphs = paragraphs_from_document(
            [
                {
                    "type": "text",
                    "text": "Table 1. Doublet rates across eight callers.",
                    "page_idx": 2,
                },
                {
                    "type": "text",
                    "text": "Scrublet 4.2% DoubletFinder 5.1%",
                    "page_idx": 2,
                },
            ],
            "paper",
        )
        self.assertEqual(reason, "")
        self.assertEqual(len(paragraphs), 1)
        self.assertEqual(paragraphs[0]["kind"], "table")
        self.assertEqual(paragraphs[0]["page"], 3)
        self.assertIn("Scrublet", paragraphs[0]["text"])
        self.assertIn("Table 1", paragraphs[0]["text"])

    def test_embed_failure_keeps_previous_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            data_dir = root / "data"
            pdf_dir.mkdir()
            bodies: dict[str, str] = {}
            body = (
                "Quartz velvet calibration occupy callers in a doublet paragraph "
                "that is long enough to be stored."
            )
            write_pdf(pdf_dir, "note.pdf", body, bodies)
            calls = {"n": 0}

            def embed(texts):
                calls["n"] += 1
                if calls["n"] > 1:
                    raise RuntimeError("embed failed")
                return fake_embed(texts)

            with stored_text(bodies):
                sync(pdf_dir, data_dir, embed)
                revised = (
                    "Brand new paragraph about triplets that is also long enough "
                    "for indexing but should not replace the old vectors yet."
                )
                write_pdf(pdf_dir, "note.pdf", revised, bodies)
                sync(pdf_dir, data_dir, embed)
                hits = retrieve("quartz velvet calibration occupy", data_dir, fake_embed)
                self.assertEqual(len(hits), 1)
                self.assertIn("quartz", hits[0]["text"].lower())
                self.assertNotIn("triplet", hits[0]["text"].lower())
                record = load_manifest(data_dir)["files"]["note.pdf"]
                self.assertEqual(record["embedding_model"], EMBEDDING_MODEL)

    def test_wrong_vector_width_keeps_the_previous_index(self):
        self.assertFalse(vectors_ready([[0.0] * 4], 1))
        self.assertFalse(vectors_ready([], 1))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            data_dir = root / "data"
            pdf_dir.mkdir()
            bodies: dict[str, str] = {}
            body = (
                "Quartz velvet calibration occupy callers in a doublet paragraph "
                "that is long enough to be stored."
            )
            write_pdf(pdf_dir, "note.pdf", body, bodies)
            calls = {"n": 0}

            def embed(texts):
                calls["n"] += 1
                if calls["n"] > 1:
                    return [[0.0, 1.0] for _ in texts]
                return fake_embed(texts)

            with stored_text(bodies):
                sync(pdf_dir, data_dir, embed)
                revised = (
                    "Brand new paragraph about triplets that is also long enough "
                    "for indexing but should not replace the old vectors yet."
                )
                write_pdf(pdf_dir, "note.pdf", revised, bodies)
                sync(pdf_dir, data_dir, embed)
                hits = retrieve("quartz velvet calibration occupy", data_dir, fake_embed)
                self.assertEqual(len(hits), 1)
                self.assertIn("quartz", hits[0]["text"].lower())

    def test_lexical_failure_keeps_the_previous_generation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            data_dir = root / "data"
            pdf_dir.mkdir()
            bodies: dict[str, str] = {}
            body = (
                "Quartz velvet calibration occupy callers in a doublet paragraph "
                "that is long enough to be stored."
            )
            write_pdf(pdf_dir, "note.pdf", body, bodies)
            with stored_text(bodies):
                sync(pdf_dir, data_dir, fake_embed)
                revised = (
                    "Brand new paragraph about triplets that is also long enough "
                    "for indexing but should not replace the old vectors yet."
                )
                write_pdf(pdf_dir, "note.pdf", revised, bodies)
                with patch(
                    "doublet_rag.corpus._insert_lexical",
                    side_effect=RuntimeError("lexical failed"),
                ):
                    sync(pdf_dir, data_dir, fake_embed)
                hits = retrieve("quartz velvet calibration occupy", data_dir, fake_embed)
                self.assertEqual(len(hits), 1)
                self.assertIn("quartz", hits[0]["text"].lower())
                self.assertNotIn("triplet", hits[0]["text"].lower())
                record = load_manifest(data_dir)["files"]["note.pdf"]
                self.assertTrue(record.get("generation"))


class ChunkingTests(unittest.TestCase):
    def test_long_block_splits_without_overlap(self):
        first = ("Alpha " * 120).strip() + "."
        second = ("Beta " * 120).strip() + "?"
        third = ("Gamma " * 10).strip() + "."
        text = f"{first} {second} {third}"
        paragraphs = blocks_to_paragraphs([(text, 1)])
        self.assertGreater(len(paragraphs), 1)
        joined = " ".join(item["text"] for item in paragraphs)
        self.assertEqual(joined.replace(" ", ""), text.replace(" ", ""))
        for left, right in zip(paragraphs, paragraphs[1:]):
            self.assertFalse(left["text"] in right["text"])

    def test_results_heading_not_indexed(self):
        body = (
            "Doublet rates rose when more cells were loaded into each droplet "
            "in the benchmark study described in this section."
        )
        paragraphs = blocks_to_paragraphs([("RESULTS", 2), (body, 2)])
        texts = [item["text"] for item in paragraphs]
        self.assertNotIn("RESULTS", texts)
        self.assertEqual(len(paragraphs), 1)
        self.assertEqual(paragraphs[0]["section"], "results")

    def test_table_does_not_absorb_following_short_sentence(self):
        sentence = "Doublet rates vary by caller."
        paragraphs = blocks_to_paragraphs(
            [
                ("RESULTS", 2),
                ("Table 1. Doublet rates across eight callers.", 2),
                (sentence, 2),
            ]
        )
        tables = [item for item in paragraphs if item["kind"] == "table"]
        bodies = [item for item in paragraphs if item["kind"] == "paragraph"]
        self.assertEqual(len(tables), 1)
        self.assertEqual(len(bodies), 1)
        self.assertNotIn("vary by caller", tables[0]["text"])
        self.assertEqual(bodies[0]["text"], sentence)
        self.assertEqual(bodies[0]["section"], "results")

    def test_chinese_splits_without_space_after_period(self):
        piece = "第一句说明双胞率。" + "第二句继续说明异型双胞和同型双胞的定义与区别。" * 12
        chunks = split_on_sentences(piece, 200)
        self.assertGreater(len(chunks), 1)

    def test_version_number_is_not_split_on_decimal_period(self):
        intro = "We used tool version 3.5 throughout the benchmark. "
        rest = ("The same droplets were analyzed with eight callers. " * 5).strip()
        text = intro + rest
        chunks = split_on_sentences(text, 200)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all("3.5" in chunk or "3.5" not in chunk for chunk in chunks))
        joined = " ".join(chunks)
        self.assertIn("3.5", joined)
        for chunk in chunks:
            if "3" in chunk and "version" in chunk:
                self.assertIn("3.5", chunk)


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

    def test_answer_question_reports_retrieve_before_hits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            pdf_dir.mkdir()
            messages: list[str] = []

            def generate(_question, _passages, previous=None):
                return "不应出现", []

            result = answer_question(
                pdf_dir,
                root / "data",
                "双胞率",
                None,
                fake_embed,
                generate,
                messages.append,
            )
            self.assertEqual(result["conclusion"], "库里没有依据。")
            self.assertIn("正在检索相关段落…", messages)
            self.assertNotIn("正在根据段落写结论…", messages)

    def test_answer_question_reports_generate_when_there_are_hits(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            pdf_dir.mkdir()
            bodies: dict[str, str] = {}
            write_pdf(
                pdf_dir,
                "note.pdf",
                "Quartz velvet calibration occupy callers doublet threshold "
                "forty two percent today and the paragraph is long enough.",
                bodies,
            )
            messages: list[str] = []

            def generate(_question, _passages, previous=None):
                return "有结论。", []

            with stored_text(bodies):
                answer_question(
                    pdf_dir,
                    root / "data",
                    "doublet threshold",
                    None,
                    fake_embed,
                    generate,
                    messages.append,
                )
            retrieve_at = messages.index("正在检索相关段落…")
            generate_at = messages.index("正在根据段落写结论…")
            self.assertLess(retrieve_at, generate_at)

    def test_previous_question_retrieves_and_gloss_stays_with_the_passage(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            pdf_dir = root / "pdf"
            pdf_dir.mkdir()

            def generate(question, passages, previous=None):
                self.assertEqual(previous, "quartz velvet calibration")
                self.assertEqual(question, "它是多少")
                self.assertIn("quartz", passages[0]["text"].lower())
                return "阈值写在段落里。", ["这段给出了阈值。"]

            bodies: dict[str, str] = {}
            write_pdf(
                pdf_dir,
                "note.pdf",
                "Quartz velvet calibration occupy callers doublet threshold "
                "forty two percent today and the paragraph is long enough.",
                bodies,
            )
            with stored_text(bodies):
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
