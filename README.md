# 单细胞双胞检测文献智能助手

_A literature-grounded AI assistant for single-cell doublet detection._

## 提问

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

页面地址是 `http://127.0.0.1:8501`。

## 图、表、文字

```mermaid
flowchart TD
  block["文字层中的一块"] --> ref{"References、Bibliography 或参考文献?"}
  ref -->|是| drop["该标题之后不再收录"]
  ref -->|否| chrome{"章节标题、页眉、页脚或页码?"}
  chrome -->|是| skip["不收录"]
  chrome -->|否| kind{"开头"}
  kind -->|"Table 或 表，加编号"| table["表：同页单元格并成一条"]
  kind -->|"Figure、Fig. 或 图，加编号"| fig["图注单独成条"]
  kind -->|其他| text{"至少 80 字，或不少于 20 字且以句号结尾?"}
  text -->|是| para["正文"]
  text -->|否| skip
```

图像像素不进入依据。表和图不并进前后正文。

| 类型 | 长度 | 上下文 | 界面标签 | 页码 |
| --- | --- | --- | --- | --- |
| 文字 | 单段超过 1200 字按句切开 | 同一章节相邻段落合成一段，最长 4000 字 | 章节名 | 该段所在页 |
| 表 | 合并后最长 2000 字；格子不恢复成行列 | 自成一条 | 表格 | 表题所在页 |
| 图 | 只收图注 | 自成一条 | 图注 | 图注所在页 |

## 索引

```mermaid
flowchart TD
  ask["每次提问"] --> scan["对照 pdf/"]
  scan --> changed["新文件或内容变化：重建索引"]
  scan --> same["未改动：跳过"]
  scan --> gone["已删除：移出索引"]
  scan --> dup["内容与另一份相同：标为重复"]
```

`pdf/` 里的原文件保持不动。OCR 副本写在 `data/parsed/`。

## 范围

| 事项 | 结果 |
| --- | --- |
| `pdf/` 中的论文 | 检索后作答，依据可展开到对应页 |
| 表达矩阵上的双胞识别 | 不运行 Scrublet、DoubletFinder 等算法 |
| 文献中没有的数字或结论 | 不写入回答 |
| 页面上的对话 | 关掉即消失 |
| `data/conversation.sqlite` | 只留记录；打开页面时不恢复；记录不是依据 |

## 启动

```mermaid
flowchart TD
  sh["./start.sh"] --> pick{"PYTHON、python3、3.13、3.12、3.11、3.10 中谁能导入依赖?"}
  pick -->|有| port{"8501 空闲?"}
  pick -->|无| fail["退出"]
  port -->|是| open["打开浏览器"]
  port -->|否| busy["退出，不改端口"]
```

```bash
python3.12 -m pip install -r requirements.txt
./start.sh
```

`./start.sh` 不执行 `pip`。依赖能导入是指 `streamlit`、`chromadb`、`sentence_transformers`、`mineru`、`pypdfium2`。

| 项 | 要求 |
| --- | --- |
| 系统 | macOS，Apple Silicon，内存建议 16GB 以上 |
| 推理 | 只使用 MLX |
| Python | 3.10–3.13。`mineru==3.4.5` 不能装在 3.14 上 |
| 依赖范围 | [`requirements.txt`](./requirements.txt) |
| 生成模型 | `mlx-community/Qwen3-4B-Instruct-2507-4bit`，约 2.3GB |
| 嵌入模型 | `BAAI/bge-m3`，约 2.3GB |
| 重排序模型 | `BAAI/bge-reranker-v2-m3`，仅在打开重排序时下载 |
| OCR | 本机 `ocrmypdf`。未安装时扫描版标为未纳入 |
| 离线 | 模型与索引都在本机之后可以离线使用 |

## 检索与作答

| 项 | 当前行为 |
| --- | --- |
| 回答语言 | 侧栏：自动、中文、英文。默认中文 |
| 中文问题 | 用 `doublet_rag/terms/` 补英文检索词 |
| 「它」 | 检索时换成当前页上一问里的方法名；交给模型的仍是原问 |
| 检索过程 | 每条依据可展开 |
| 重排序 | 默认关闭。侧栏可临时打开。失败时沿用融合顺序 |
| 翻译辅助 | 默认开启。整句翻译走本机 Qwen3，失败时改为术语表替换 |
| 译文 | 只进入检索和模型提示，不替换被引用的原文 |
| 高级设置 | 只改当前页面，不改配置文件 |
| 评测 | `doublet_rag/evaluation.py` 计算召回、精确率、MRR、nDCG。`evaluation/multilingual_dataset.json` 只有类别名额，`questions` 为空 |
| 术语 | [CONTEXT.md](./CONTEXT.md) |

| 配置 | 当前值 |
| --- | --- |
| `config/models.yaml` | 嵌入、生成、重排序模型。`reranker_enabled: false` |
| `config/language.yaml` | `translation_enabled: true` |
| `config/retrieval.yaml` | 向量与关键词各取 24 条；融合后最多 6 条；每篇最多 2 条 |
| `config/chunking.yaml` | 正文 1200 字；表 2000 字；父级上下文 4000 字 |
| `config/ocr.yaml` | OCR 开启；后端 OCRmyPDF；超时 600 秒 |
