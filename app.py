"""Streamlit UI for the literature-grounded doublet-detection assistant."""

from __future__ import annotations

import logging
from io import BytesIO
from pathlib import Path

import streamlit as st

from doublet_rag.answer import generate_answer
from doublet_rag.ask import answer_question, failure_line
from doublet_rag.config import load_settings
from doublet_rag.corpus import DATA_DIR, PDF_DIR, load_manifest, sidebar_rows
from doublet_rag.embed import embed_texts
from doublet_rag.ocr import ocrmypdf_available

st.set_page_config(page_title="单细胞双胞检测文献智能助手", layout="wide")


def page_png(filename: str, page: int) -> bytes:
    path = (PDF_DIR / filename).resolve()
    if path.parent != PDF_DIR.resolve() or not path.is_file():
        raise FileNotFoundError(filename)
    return _render_page_png(str(path), page, path.stat().st_mtime_ns)


@st.cache_data(show_spinner=False)
def _render_page_png(path: str, page: int, _mtime_ns: int) -> bytes:
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(path)
    try:
        pdf_page = document[page - 1]
        bitmap = pdf_page.render(scale=2)
        image = bitmap.to_pil()
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return buffer.getvalue()
    finally:
        document.close()


def last_user_question(messages: list[dict]) -> str | None:
    for message in reversed(messages):
        if message["role"] == "user":
            return message["content"]
    return None


def draw_sidebar(rows: list[dict]) -> None:
    st.sidebar.header("文献")
    if not rows:
        st.sidebar.caption("pdf 文件夹里还没有 PDF。")
        return
    for row in rows:
        if row["status"] == "included":
            st.sidebar.markdown(f"**{row['title']}**")
            method = row.get("extraction_method") or "native"
            st.sidebar.caption(f"{row['chunks']} 段 · {method} · {row['filename']}")
        elif row["status"] == "duplicate":
            st.sidebar.markdown(row["filename"])
            st.sidebar.caption(row["reason"])
        elif row["status"] == "excluded":
            st.sidebar.markdown(row["filename"])
            st.sidebar.caption(f"未纳入：{row['reason']}")
        else:
            st.sidebar.markdown(row["filename"])
            st.sidebar.caption(row["reason"])


def draw_citations(citations: list[dict], message_index: int) -> None:
    kind_labels = {"table": "表格", "figure": "图注"}
    section_labels = {
        "abstract": "摘要",
        "introduction": "引言",
        "methods": "方法",
        "results": "结果",
        "discussion": "讨论",
        "conclusion": "结论",
    }
    for index, citation in enumerate(citations, start=1):
        bits: list[str] = []
        section = citation.get("section") or ""
        if section:
            bits.append(section_labels.get(section, section))
        kind = kind_labels.get(citation.get("kind") or "", "")
        if kind:
            bits.append(kind)
        prefix = " · ".join(bits)
        role_labels = {
            "direct": "直接依据",
            "supporting": "相关段落",
            "conflicting": "不一致的结果",
            "insufficient": "未写出所问数值",
        }
        role = role_labels.get(citation.get("evidence_role") or "", "")
        label = f"[{index}] {role + ' · ' if role else ''}{prefix + ' · ' if prefix else ''}{citation['title']} · 第{citation['page']}页"
        if citation.get("doi"):
            label += f" · {citation['doi']}"
        with st.expander(label):
            if citation.get("gloss"):
                st.markdown(citation["gloss"])
            st.text(citation["text"])
            token = f"{message_index}:{index}:{citation['filename']}:{citation['page']}"
            open_pages = st.session_state.setdefault("open_pages", set())
            if token not in open_pages:
                if st.button(
                    "查看这一页",
                    key=f"open-page-{message_index}-{index}",
                ):
                    open_pages.add(token)
            else:
                if st.button(
                    "收起",
                    key=f"close-page-{message_index}-{index}",
                ):
                    open_pages.discard(token)
                else:
                    try:
                        st.image(
                            page_png(citation["filename"], citation["page"]),
                            caption=f"第 {citation['page']} 页",
                            width="stretch",
                        )
                    except Exception as exc:
                        st.caption(f"这一页暂时打不开：{exc}")


def ask(
    question: str,
    previous: str | None,
    response_language: str | None = None,
    reranker_enabled: bool | None = None,
    translation_enabled: bool | None = None,
) -> None:
    with st.status("正在更新文献索引…", expanded=True) as status:
        def on_progress(message: str) -> None:
            status.write(message)
            if message == "正在检索相关段落…":
                status.update(label="正在检索相关段落…")
            elif message == "正在根据段落写结论…":
                status.update(label="正在写结论…")

        try:
            result = answer_question(
                PDF_DIR,
                DATA_DIR,
                question,
                previous,
                embed_texts,
                generate_answer,
                on_progress,
                response_language,
                reranker_enabled,
                translation_enabled,
            )
        except Exception as exc:
            detail = failure_line(exc)
            logging.getLogger("doublet").warning("question failed: %s", detail)
            status.update(label="这次没有写成", state="error", expanded=True)
            status.write(detail)
            st.session_state.messages.append(
                {
                    "role": "assistant",
                    "content": "这次没有写成。请再问一次。",
                    "detail": detail,
                    "citations": [],
                }
            )
            return
        status.update(label="回答好了", state="complete", expanded=False)

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": result["conclusion"],
            "citations": result["citations"],
            "diagnostics": result.get("diagnostics") or {},
            "evidence": result.get("evidence") or {},
        }
    )


def main() -> None:
    st.title("单细胞双胞检测文献智能助手")
    st.caption(
        "根据 pdf 文件夹里的论文作答，并给出段落与页码依据。"
        "不在表达矩阵上运行双胞识别算法。"
    )
    if "messages" not in st.session_state:
        st.session_state.messages = []

    rows = sidebar_rows(PDF_DIR, load_manifest(DATA_DIR))
    draw_sidebar(rows)
    language_label = st.sidebar.selectbox("回答语言", ["自动", "中文", "英文"])
    response_language = {"自动": None, "中文": "zh", "英文": "en"}[language_label]
    settings = load_settings()
    with st.sidebar.expander("高级设置"):
        use_reranker = st.checkbox(
            "启用重排序",
            value=bool(st.session_state.get("use_reranker", settings["reranker_enabled"])),
        )
        use_translation = st.checkbox(
            "翻译辅助",
            value=bool(st.session_state.get("use_translation", settings["translation_enabled"])),
        )
        st.session_state["use_reranker"] = use_reranker
        st.session_state["use_translation"] = use_translation
        st.caption(
            f"重排序模型：{'已配置' if settings.get('reranker_model') else '未配置'} · "
            f"加载可用：{'是' if use_reranker and settings.get('reranker_model') else '否'}"
        )
        st.caption(
            f"翻译：{settings.get('translation_backend')} · "
            f"OCR：{'已安装 ocrmypdf' if ocrmypdf_available() else '未安装 ocrmypdf'}"
        )

    if not st.session_state.messages:
        st.info(
            "提问时会先对齐 pdf 文件夹，再用本地检索与模型写出中文结论；"
            "依据来自论文原文，不是对你自己的测序数据做判定。"
        )

    for message_index, message in enumerate(st.session_state.messages):
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message.get("detail"):
                st.caption(message["detail"])
            if message["role"] == "assistant":
                diagnostics = message.get("diagnostics") or {}
                if diagnostics:
                    with st.expander("检索过程"):
                        st.write("改写后的问句：", diagnostics.get("rewritten_query") or "")
                        st.write("英文检索词：", diagnostics.get("english_query") or "")
                        st.write("重排序：", diagnostics.get("rerank_mode") or "")
                        timings = diagnostics.get("timings_ms") or {}
                        if timings:
                            st.write("耗时（毫秒）：", timings)
                        evidence = message.get("evidence") or {}
                        if evidence:
                            st.write("证据检查：", evidence.get("status"), evidence.get("reason"))
                draw_citations(message.get("citations") or [], message_index)

    question = st.chat_input("问文献里对双胞、双胞率或检测方法的表述")
    if not question:
        return
    question = question.strip()
    previous = last_user_question(st.session_state.messages)
    st.session_state.messages.append({"role": "user", "content": question})
    ask(
        question,
        previous,
        response_language,
        st.session_state.get("use_reranker"),
        st.session_state.get("use_translation"),
    )
    st.rerun()


main()
