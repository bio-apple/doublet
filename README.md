# 单细胞双胞检测文献智能助手

本机文献助手：在 `pdf/` 里的单细胞双胞检测论文中检索段落并作答，用原文和页码核对方法、双胞率与 benchmark，而不在表达矩阵上运行识别算法。

## 快速开始

macOS、Apple Silicon，建议 16GB 内存。Python 3.10–3.13（`mineru==3.4.5` 不能装在 3.14）。PATH 上需要 `ocrmypdf`（`brew install ocrmypdf`）。8501 被占用则退出。

```bash
python3.12 -m pip install -r requirements.txt
./start.sh
```

`./start.sh` 不执行 `pip`。它选用第一个可用的 Python 3.10–3.13，并检查 `ocrmypdf`。启动后打开 `http://127.0.0.1:8501`。首次提问下载嵌入与生成模型（各约 2.3GB），之后可离线。

## 使用

PDF 放进 `pdf/` 后提问，原文不改。文字层不足则做 OCR，仍无文字则该篇未纳入。依据来自正文、表题或图注；没有命中时回答「库里没有依据。」术语见 [CONTEXT.md](./CONTEXT.md)。

## 技术栈

| 层 | 选用 |
| --- | --- |
| 界面 | Streamlit |
| 语言 | Python 3.10–3.13 |
| 文字层 | MinerU，`pypdfium2` |
| OCR | `ocrmypdf` |
| 向量 | Chroma，`BAAI/bge-m3` |
| 关键词 | SQLite FTS5 |
| 生成 | MLX，`Qwen3-4B-Instruct-2507-4bit` |
| 重排序 | `sentence-transformers`，`bge-reranker-v2-m3` |
| 系统 | macOS，Apple Silicon |

## 配置

无环境变量文件。指定解释器时设置 `PYTHON`。侧栏高级设置只改当前页面。

| 文件 | 当前值 |
| --- | --- |
| `config/models.yaml` | `bge-m3`；Qwen3-4B；重排序关闭 |
| `config/language.yaml` | 默认中文；翻译辅助开启 |
| `config/retrieval.yaml` | 各取 24 条；最多 6 条；每篇 2 条；相似度低于 0.40 去掉 |
| `config/chunking.yaml` | 正文 1200；表 2000；上下文 4000 |
| `config/ocr.yaml` | OCR 开启；超时 600 秒 |
| `.streamlit/config.toml` | `127.0.0.1:8501` |
