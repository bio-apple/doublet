# 单细胞双胞检测文献智能助手

_A literature-grounded AI assistant for single-cell doublet detection._

在本机浏览器里，就 `pdf/` 文件夹中的论文提问：系统检索相关段落，用本地大语言模型作答，并附上原文段落与 PDF 页码。适合查方法比较、双胞率表述、benchmark 结论等。

## 本项目做什么

- 读取并索引 `pdf/` 里的 PDF。先用 MinerU 读取文字层；文字层过薄且本机有 `ocrmypdf` 时，在 `data/parsed/` 生成可检索副本后再纳入。`pdf/` 里的原文件不改。没有可用文字的文件标为未纳入。
- 用 BGE-M3 向量检索（Chroma）和 SQLite FTS5 关键词检索，按名次融合。
- 用本机 MLX 上的 Qwen3-4B-Instruct 生成回答。
- 每条依据可展开对应 PDF 页。

## 本项目不做什么

- **不在表达矩阵或单细胞对象上运行双胞识别算法**（不是 Scrublet、DoubletFinder 等 caller 的替代品）
- 不编造文献里没有的数字或结论
- 页面上的对话关掉即消失。每轮问答会写入 `data/conversation.sqlite`，打开页面时不恢复，这些记录也不是依据。

## 系统要求

需要 **macOS** 和 **Apple Silicon**（M 系列）。生成模型通过 MLX 在本机 GPU 上运行，不提供 CPU、CUDA 或其他推理后端。内存建议 16GB 以上。

Python **3.10–3.13**。`mineru==3.4.5` 不能装在 Python 3.14 上。依赖以 [`requirements.txt`](./requirements.txt) 里的版本范围为准。

## 使用

```bash
python3.12 -m pip install -r requirements.txt
./start.sh
```

`./start.sh` 不执行 `pip`。它依次尝试 `PYTHON`（若已设置）、`python3`、`python3.13`、`python3.12`、`python3.11`、`python3.10`，用第一个能导入 `streamlit`、`chromadb`、`sentence_transformers`、`mineru`、`pypdfium2` 的解释器启动。都不可用时退出，并说明需要 Python 3.10–3.13。

浏览器打开 `http://127.0.0.1:8501`。端口写在 `.streamlit/config.toml`，被占用时程序退出，不改用其他端口。先结束占用 8501 的进程，再运行 `./start.sh`。

把论文 PDF 放进 `pdf/`。每次提问都会对齐文件夹：新文件和内容有变化的文件会重建索引，已删除的文件会从索引中去掉，未改动的文件跳过。内容相同的另一份文件标为重复，不重复索引。

首次提问通常需要联网下载 **BAAI/bge-m3** 与 **mlx-community/Qwen3-4B-Instruct-2507-4bit**（各约 2.3GB）。模型与索引都在本机之后可以离线使用。启用重排序时还会下载 **BAAI/bge-reranker-v2-m3**。

侧栏可以选择回答语言：自动、中文或英文。中文问题会按 `doublet_rag/terms/` 里的术语表补上英文检索词。当前页里上一问含有方法名时，本问里的「它」在检索时换成那个方法名；交给模型的仍是原来的问题。

每条依据旁可以展开「检索过程」，查看改写后的问句、英文检索词、重排序方式和证据检查结果。同一章节的相邻段落作为上下文交给模型，引用仍指向原来的那一段和页码。

配置在 `config/`：

| 文件 | 作用 |
| --- | --- |
| `models.yaml` | 嵌入、生成、重排序模型。重排序默认关闭（`reranker_enabled: false`）。 |
| `language.yaml` | 回答语言与翻译。翻译辅助默认开启（`translation_enabled: true`）。 |
| `retrieval.yaml` | 检索条数、融合参数、重排序候选规模。 |
| `chunking.yaml` | 段落长度与父级上下文长度。 |
| `ocr.yaml` | 扫描版 OCR。默认开启，后端是 OCRmyPDF，超时 600 秒。 |

侧栏「高级设置」可以临时开关重排序和翻译辅助，不改配置文件。

- **重排序**：打开后用 `sentence-transformers` 的 CrossEncoder 加载 `BAAI/bge-reranker-v2-m3`。加载或推理失败时沿用融合后的顺序。
- **翻译辅助**：中文问句多一条整句英译检索分支；中文作答时，命中段落的译文写进模型提示（依据仍是英文原文）。整句翻译走本机 Qwen3（与作答共用模型），结果缓存在 SQLite。失败时改为术语表替换。
- **扫描版 OCR**：需要本机有 `ocrmypdf` 命令（`brew install ocrmypdf` 或 `pip install ocrmypdf`）。未安装时，扫描版在侧栏标为未纳入，不建空索引。

`doublet_rag/evaluation.py` 按给定的段落编号计算召回、精确率、MRR 和 nDCG。`evaluation/multilingual_dataset.json` 只列出各类别的题目名额，`questions` 为空。

术语见 [CONTEXT.md](./CONTEXT.md)。
