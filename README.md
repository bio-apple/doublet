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

需要 **macOS** 和 **Apple Silicon**（M 系列）。生成模型通过 MLX 在本机 GPU 上运行，不提供 CPU、CUDA 或其他推理后端。内存建议 16GB 以上；这台机器按 24GB 来用。

## 使用

```bash
python3 -m pip install -r requirements.txt
./start.sh
```

浏览器会打开 `http://127.0.0.1:8501`。把论文 PDF 放进 `pdf/`；增删改后，**下一次提问**会自动重建索引。

首次提问通常需要联网下载 **BAAI/bge-m3** 与 **mlx-community/Qwen3-4B-Instruct-2507-4bit**（各约 2.3GB），之后可离线使用（模型与索引已在本地时）。

术语见 [CONTEXT.md](./CONTEXT.md)。