# 单细胞双胞检测文献智能助手

_A literature-grounded AI assistant for single-cell doublet detection._

## 入库

`pdf/` 里的原文件不改。

```mermaid
flowchart TD
  pdf["pdf/ 中的 PDF"] --> layer["MinerU 读取文字层"]
  layer --> enough{"文字层够用?"}
  enough -->|是| kind["分成正文、表、图注"]
  enough -->|否| copy["ocrmypdf 在 data/parsed/ 生成副本"]
  copy --> again{"副本有文字?"}
  again -->|是| kind
  again -->|否| skip["侧栏标为未纳入"]
  kind --> store["写入 Chroma 与 FTS5"]
```

| 文件夹状态 | 下次提问时 |
| --- | --- |
| 新文件，或文件内容变了 | 重建该篇索引 |
| 未改动 | 跳过 |
| 已从 `pdf/` 删除 | 从索引移除 |
| 与另一份内容相同 | 标为重复，不重复索引 |
| 先前因缺少 ocrmypdf 未纳入 | 下次提问重新读取 |

## 正文、表、图注

图像像素不进入依据。表和图各自成条。

```mermaid
flowchart TD
  block["文字层中的一块"] --> ref{"References、Bibliography 或参考文献?"}
  ref -->|是| drop["该标题之后不再收录"]
  ref -->|否| chrome{"章节标题、页眉、页脚或页码?"}
  chrome -->|是| no["不收录"]
  chrome -->|否| head{"块的开头"}
  head -->|"Table 或 表 + 编号"| table["表"]
  head -->|"Figure、Fig. 或 图 + 编号"| fig["图注"]
  head -->|其他| sentence{"至少 80 字，或不少于 20 字且以句号结尾?"}
  sentence -->|是| body["正文"]
  sentence -->|否| no
```

| 类型 | 切分 | 上下文 | 依据 |
| --- | --- | --- | --- |
| 正文 | 超过 1200 字按句切开 | 同一章节相邻段合成一段，最长 4000 字 | 这一段和所在页 |
| 表 | 同页单元格并入表题，最长 2000 字 | 不并进前后正文 | 标为「表格」 |
| 图 | 只保留图注 | 不并进前后正文 | 标为「图注」 |

## 作答

浏览器地址是 `http://127.0.0.1:8501`。

```mermaid
flowchart TD
  q["当前页上的问题"] --> terms["术语表补上英文检索词"]
  terms --> tr{"翻译辅助开着?"}
  tr -->|是，默认| both["原句与整句英译各检索一次"]
  tr -->|否| one["只检索原句"]
  both --> fuse["向量与关键词按名次融合"]
  one --> fuse
  fuse --> rr{"重排序开着?"}
  rr -->|否，默认| keep["保持融合顺序"]
  rr -->|是| model["bge-reranker；失败则保持融合顺序"]
  keep --> write["Qwen3 作答，附原文与页码"]
  model --> write
```

| 项 | 当前行为 |
| --- | --- |
| 检索量 | 向量 24 条，关键词 24 条；融合后最多 6 条，每篇最多 2 条；相似度低于 0.40 的去掉 |
| 回答语言 | 侧栏可选自动、中文、英文；默认中文 |
| 「它」 | 检索时换成当前页上一问里的方法名；交给模型的仍是原问 |
| 译文 | 只进入检索和模型提示，不替换被引用的原文；整句翻译失败时改为术语表替换 |
| 依据 | 可展开检索过程，并可打开对应 PDF 页 |
| 页面对话 | 关掉即消失 |
| `data/conversation.sqlite` | 只留记录；打开页面时不恢复；记录不是依据 |

## 运行

```bash
python3.12 -m pip install -r requirements.txt
./start.sh
```

| 项 | 要求 |
| --- | --- |
| 系统 | macOS，Apple Silicon；内存建议 16GB 以上；推理只用 MLX |
| Python | 3.10–3.13。`mineru==3.4.5` 不能装在 3.14 上 |
| `./start.sh` | 不执行 `pip`。在 `PYTHON`、`python3`、`python3.13` 到 `python3.10` 里用第一个能导入 `streamlit`、`chromadb`、`sentence_transformers`、`mineru`、`pypdfium2` 的解释器 |
| 端口 | 8501。被占用则退出，不改端口 |
| 生成 | `mlx-community/Qwen3-4B-Instruct-2507-4bit`，约 2.3GB |
| 嵌入 | `BAAI/bge-m3`，约 2.3GB |
| 重排序 | `BAAI/bge-reranker-v2-m3`，只在打开时下载 |
| `ocrmypdf` | 启动前必须在 PATH 上。安装：`brew install ocrmypdf`。不写入 `requirements.txt` |
| 依赖范围 | [`requirements.txt`](./requirements.txt) |
| 离线 | 模型与索引都在本机之后可以离线提问 |

| 文件 | 当前值 |
| --- | --- |
| `config/models.yaml` | `reranker_enabled: false` |
| `config/language.yaml` | `translation_enabled: true` |
| `config/retrieval.yaml` | 见上表「检索量」 |
| `config/chunking.yaml` | 见上表「切分」「上下文」 |
| `config/ocr.yaml` | OCR 开启，后端 OCRmyPDF，超时 600 秒 |

侧栏「高级设置」只改当前页面的重排序和翻译辅助。

| 事项 | 结果 |
| --- | --- |
| `pdf/` 中的论文 | 检索后作答 |
| 表达矩阵上的双胞识别 | 不运行 |
| 文献里没有的数字或结论 | 不写入回答 |
| 评测 | `doublet_rag/evaluation.py` 计算召回、精确率、MRR、nDCG。`evaluation/multilingual_dataset.json` 只有类别名额，`questions` 为空 |
| 术语 | [CONTEXT.md](./CONTEXT.md) |
