# 单细胞双胞检测文献智能助手

_A literature-grounded AI assistant for single-cell doublet detection._

在本机浏览器里，就 `pdf/` 文件夹中的论文提问：系统会检索相关段落，用本地大语言模型写中文结论，并附上原文段落与 PDF 页码。适合查方法比较、双胞率表述、benchmark 结论等。

## 本项目做什么

- 读取并索引 `pdf/` 里的 PDF（文字层；扫描版无文字则标为未纳入）
- 用 BGE-M3 向量检索 + ChromaDB
- 用本机 MLX 上的 Qwen3-4B-Instruct 生成中文回答
- PDF 只读文字层（MinerU 的文字层读取，不是版面分析流水线）
- 每条依据可点开对应 PDF 页

## 本项目不做什么

- **不在表达矩阵或单细胞对象上运行双胞识别算法**（不是 Scrublet、DoubletFinder 等 caller 的替代品）
- 不编造文献里没有的数字或结论
- 对话不持久保存（关掉页面即消失）

## 系统要求

需要 **macOS** 和 **Apple Silicon**（M 系列）。生成模型通过 MLX 在本机 GPU 上运行，不提供 CPU、CUDA 或其他推理后端。内存建议 16GB 以上；这台机器是 24GB。Python **3.12**。依赖以 [`requirements.txt`](./requirements.txt) 里的版本范围为准。

## 使用

官方安装与启动顺序如下：

```bash
python3 -m pip install -r requirements.txt
./start.sh
```

`./start.sh` **不会**执行 `pip` 安装，只会检查依赖是否已能导入；若缺包会直接退出，并提示你执行 `python3 -m pip install -r requirements.txt`。

浏览器会打开 `http://127.0.0.1:8501`。这个地址是固定的：8501 已被占用时，程序会退出，不会改到别的端口。先结束占用 8501 的进程（常见是另一个还开着的本程序），再运行 `./start.sh`。把论文 PDF 放进 `pdf/`；增删改后，**下一次提问**会自动重建索引。

首次提问通常需要联网下载 **BAAI/bge-m3** 与 **mlx-community/Qwen3-4B-Instruct-2507-4bit**（各约 2.3GB），之后可离线使用（模型与索引已在本地时）。

侧栏可以选择回答语言：自动、中文或英文。中文问题会按 `doublet_rag/terms/` 里的术语表补上英文检索词。跟随上一问的「它」会在检索时替换成上一问里的方法名。生成仍使用原来的问题。

每条依据旁可以展开「检索过程」，查看改写后的问句、英文检索词和证据检查结果。同一章节的相邻段落会作为上下文交给模型，引用仍指向原来的那一段和页码。

`config/models.yaml` 里重排序和整句翻译默认关闭。打开重排序需要把 `reranker_enabled` 设为 `true` 并填入已经下载到本机的模型名；加载失败时问答仍使用融合排序。没有单独的翻译模型，译文只替换术语表里的词。扫描版 PDF 没有文字层时仍不纳入，不另跑 OCR。

已有的 `data/` 索引不会在启动时删除。父级上下文在某篇论文下次重建索引时写入。评测函数在 `doublet_rag/evaluation.py`。`evaluation/multilingual_dataset.json` 只列出类别名额，没有填入人工复核题。

术语见 [CONTEXT.md](./CONTEXT.md)。