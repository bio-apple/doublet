"""Browser UI for doublet literature questions."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

import streamlit as st

from doublet_rag.answer import generate_answer
from doublet_rag.ask import answer_question
from doublet_rag.corpus import DATA_DIR, PDF_DIR, load_manifest, sidebar_rows
from doublet_rag.embed import embed_texts

st.set_page_config(page_title="双胞文献问答", layout="wide")


def page_png(filename: str, page: int) -> bytes:
    path = (PDF_DIR / filename).resolve()
    if path.parent != PDF_DIR.resolve() or not path.is_file():
        raise FileNotFoundError(filename)
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(path)
    try:
        pdf_page = document[page - 1]
        bitmap = pdf_page.render(scale=1.7)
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
            st.sidebar.caption(f"{row['chunks']} 段 · {row['filename']}")
        elif row["status"] == "excluded":
            st.sidebar.markdown(row["filename"])
            st.sidebar.caption(f"未纳入：{row['reason']}")
        else:
            st.sidebar.markdown(row["filename"])
            st.sidebar.caption(row["reason"])


def draw_citations(citations: list[dict]) -> None:
    for citation in citations:
        label = f"{citation['title']} · 第{citation['page']}页"
        with st.expander(label):
            if citation.get("gloss"):
                st.markdown(citation["gloss"])
            st.text(citation["text"])
            try:
                st.image(
                    page_png(citation["filename"], citation["page"]),
                    caption=f"第 {citation['page']} 页",
                    use_container_width=True,
                )
            except Exception as exc:
                st.caption(f"这一页暂时打不开：{exc}")


def ask(question: str, previous: str | None) -> None:
    with st.status("正在对齐文献…", expanded=True) as status:
        def on_progress(message: str) -> None:
            status.write(message)

        result = answer_question(
            PDF_DIR,
            DATA_DIR,
            question,
            previous,
            embed_texts,
            generate_answer,
            on_progress,
        )
        status.update(label="文献已对齐", state="complete", expanded=False)

    st.session_state.messages.append(
        {
            "role": "assistant",
            "content": result["conclusion"],
            "citations": result["citations"],
        }
    )


def main() -> None:
    st.title("双胞文献问答")
    st.caption("只根据 pdf 文件夹里的论文回答。点开一条依据，可以看到那一页。")
    if "messages" not in st.session_state:
        st.session_state.messages = []

    rows = sidebar_rows(PDF_DIR, load_manifest(DATA_DIR))
    draw_sidebar(rows)

    if not st.session_state.messages:
        st.info("提问时会先对齐 pdf 文件夹，再给出中文结论和原文段落。")

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
            if message["role"] == "assistant":
                draw_citations(message.get("citations") or [])

    question = st.chat_input("问双胞、双胞率，或单胞和双胞怎么判定")
    if not question:
        return
    question = question.strip()
    previous = last_user_question(st.session_state.messages)
    st.session_state.messages.append({"role": "user", "content": question})
    ask(question, previous)
    st.rerun()


main()
