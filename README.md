# 单细胞双胞检测文献智能助手

_A literature-grounded AI assistant for single-cell doublet detection._

在本机浏览器里，就 `pdf/` 文件夹中的论文提问。系统检索相关段落，用本地大语言模型作答，并附上原文与 PDF 页码。适合查方法比较、双胞率表述和 benchmark 结论。

一次提问沿下图进行。端口固定为 `http://127.0.0.1:8501`。

```mermaid
flowchart LR
  pdf["pdf/ 原文"] --> layer["MinerU 文字层"]
  layer --> thin{"文字够用?"}
  thin -->|是| units["文字、表、图注"]
  thin -->|否| ocr["data/parsed/ OCR 副本"]
  ocr --> units
  units --> index["Chroma 与 FTS5"]
  question["问题"] --> index
  index --> fuse["按名次融合"]
  fuse --> rank["可选重排序"]
  rank --> answer["Qwen3 作答，附页码"]
```

## 范围

| | 当前行为 |
| --- | --- |
| 做 | 索引 `pdf/` 里的论文，检索后作答，依据可展开到对应页 |
| 不做 | 不在表达矩阵上运行 Scrublet、DoubletFinder 等双胞识别算法 |
| 不做 | 不编造文献里没有的数字或结论 |
| 不做 | 页面上的对话关掉即消失。`data/conversation.sqlite` 只留记录，打开页面时不恢复，记录也不是依据 |

## 图、表、文字

正文、表格和图注都来自文字层，不把图像像素做成依据。表和图各自成条，不并进前后正文的上下文。参考文献标题（References、Bibliography、参考文献）之后的文字不再收录。页眉、页脚和页码不收录。

| 类型 | 认定 | 收录 | 引用 |
| --- | --- | --- | --- |
| 文字 | 不以 `Table` / `表` 或 `Figure` / `Fig.` / `图` 加编号开头 | 至少 80 字，或不少于 20 字且以句号结尾。同一章节的相邻段落合成上下文，最长 4000 字。单段超过 1200 字按句切开 | 这一段和它所在页。章节只作标签 |
| 表 | 以 `Table` 或 `表` 加编号开头，可含补充表 `S` | 同页后续单元格碎片并入这一条，最长 2000 字。格子没有恢复成行列 | 标为「表格」，页码是表题所在页 |
| 图 | 以 `Figure`、`Fig.` 或 `图` 加编号开头 | 只收图注文字 | 标为「图注」，页码是图注所在页 |

## 系统要求

需要 macOS 和 Apple Silicon。生成模型只走 MLX。内存建议 16GB 以上。

| 项 | 要求 |
| --- | --- |
| Python | 3.10–3.13。`mineru==3.4.5` 不能装在 3.14 上 |
| 依赖 | [`requirements.txt`](./requirements.txt) 中的版本范围 |
| 生成 | `mlx-community/Qwen3-4B-Instruct-2507-4bit` |
| 嵌入 | `BAAI/bge-m3` |
| 重排序 | `BAAI/bge-reranker-v2-m3`，默认不加载 |
| OCR | 本机 `ocrmypdf` 命令。未安装时扫描版标为未纳入 |

## 使用

```bash
python3.12 -m pip install -r requirements.txt
./start.sh
```

`./start.sh` 不执行 `pip`。它依次尝试 `PYTHON`（若已设置）、`python3`、`python3.13`、`python3.12`、`python3.11`、`python3.10`，用第一个能导入 `streamlit`、`chromadb`、`sentence_transformers`、`mineru`、`pypdfium2` 的解释器启动。都不可用时退出。

8501 被占用时程序退出，不改端口。先结束占用该端口的进程，再运行 `./start.sh`。

把 PDF 放进 `pdf/`。每次提问都对齐文件夹：新文件和内容有变化的文件重建索引，已删除的文件从索引去掉，未改动的文件跳过。内容相同的另一份文件标为重复。`pdf/` 里的原文件不改；OCR 副本写在 `data/parsed/`。

首次提问通常需要联网下载嵌入模型和生成模型，各约 2.3GB。启用重排序时再下载重排序模型。模型与索引都在本机之后可以离线使用。

侧栏可选回答语言：自动、中文、英文。中文问题按 `doublet_rag/terms/` 补英文检索词。当前页上一问里的方法名，会在检索时替换本问的「它」；交给模型的仍是原问。每条依据可展开「检索过程」。

| 配置 | 当前值 |
| --- | --- |
| `config/models.yaml` | 嵌入、生成、重排序模型。`reranker_enabled: false` |
| `config/language.yaml` | 默认中文回答。`translation_enabled: true` |
| `config/retrieval.yaml` | 向量与关键词各取 24 条，融合后最多 6 条，每篇最多 2 条 |
| `config/chunking.yaml` | 正文单段 1200 字，表 2000 字，父级上下文 4000 字 |
| `config/ocr.yaml` | OCR 开启，后端 OCRmyPDF，超时 600 秒 |

侧栏「高级设置」可以临时开关重排序和翻译辅助，不改这些文件。重排序失败时沿用融合顺序。整句翻译走本机 Qwen3，失败时改为术语表替换；译文只进入检索和模型提示，不替换被引用的原文。

`doublet_rag/evaluation.py` 按给定段落编号计算召回、精确率、MRR 和 nDCG。`evaluation/multilingual_dataset.json` 只列出各类别的题目名额，`questions` 为空。

术语见 [CONTEXT.md](./CONTEXT.md)。
