# Doublet 文献智能助手

一个面向单细胞 RNA 测序（scRNA-seq）Doublet Detection 领域的本地化 RAG 文献问答系统。

基于本地大语言模型和混合检索技术，帮助研究人员快速检索、理解和比较 Doublet 检测相关文献，并提供原文证据和出处。

## 核心功能

- **本地模型推理**：基于 Apple MLX 运行本地大语言模型。
- **混合检索**：结合语义向量检索和关键词检索，提高专业文献召回能力。
- **智能文献问答**：支持 Doublet 检测原理、算法、参数及方法比较等问题。
- **证据溯源**：回答关联原始文献段落和 PDF 页码，便于核查。
- **专业术语支持**：支持单细胞领域中英文术语检索。
- **本地知识库**：支持 PDF 文献导入、索引构建和更新。

## 技术架构

| 模块 | 技术 |
|---|---|
| 文档处理 | PDF 文本提取与分块 |
| 向量模型 | BGE-M3 |
| 向量数据库 | ChromaDB |
| 关键词检索 | SQLite FTS5 |
| 混合排序 | RRF |
| 大语言模型 | Qwen3-4B-Instruct |
| 模型推理 | Apple MLX |
| 用户界面 | Streamlit |

### RAG 工作流程

```mermaid
flowchart TD
    A["PDF 文献"] --> B["文本提取与分块"]
    B --> C["知识库构建"]
    C --> D["向量索引"]
    C --> E["关键词索引"]

    F["用户问题"] --> G["问题处理"]
    G --> H["混合检索"]
    D --> H
    E --> H

    H --> I["RRF 排序"]
    I --> J["上下文组装"]
    J --> K["本地大语言模型"]
    K --> L["生成回答"]
    L --> M["文献引用与证据溯源"]
```

## 运行环境

- 操作系统：macOS
- 硬件：Apple Silicon（M 系列）
- Python：3.12
- 建议内存：16 GB 或以上

## 安装与运行

**1. 克隆项目**

```bash
git clone https://github.com/bio-apple/doublet.git
cd doublet
```

**2. 安装依赖**

```bash
python3 -m pip install -r requirements.txt
```

**3. 下载模型**

按照 `config/models.yaml` 中的配置下载所需模型，并确保模型路径正确。

**4. 启动应用**

```bash
./start.sh
```

浏览器访问：

```text
http://127.0.0.1:8501
```

## 添加文献

把 PDF 放进 `pdf/`。这些文件要等下一次提问才进入现有索引。没变的跳过，删掉的从索引移除，内容相同的第二份标成重复、不另建段落。向量写失败时保留这篇原来的索引。侧栏在这次提问之前仍显示旧清单。只认 `pdf/` 这一层、文件名不以点开头的 `.pdf`。

## 使用示例

可以通过自然语言查询：

- Scrublet 的核心原理是什么？
- DoubletFinder 有哪些局限性？
- Scrublet 和 scDblFinder 有什么区别？
- 如何估计实验中的 Doublet Rate？
- 不同 Doublet 检测方法的性能如何比较？

系统根据本地文献库检索相关内容，并生成带有文献出处的回答。

## 项目结构

```text
doublet/
├── doublet_rag/       # RAG 核心模块
├── config/            # 模型配置
├── pdf/               # PDF 文献
├── data/              # 本地知识库数据
├── evaluation/        # 评测数据
├── tests/             # 测试
├── app.py             # Streamlit 应用
├── start.sh           # 启动脚本
├── requirements.txt   # 依赖
├── CONTEXT.md         # 专业领域上下文
└── README.md
```

## 项目说明

本项目定位为 Doublet 检测领域的科研文献智能助手，不直接处理基因表达矩阵，也不执行 Doublet 检测算法。

回答质量取决于文献库的覆盖范围、文档解析质量和模型能力。AI 生成的结论应结合原始论文进行核实。

## 后续规划

- 优化问题改写与混合检索。
- 引入重排序模型，提高检索准确率。
- 优化文献分块与上下文检索。
- 增加引用和证据自动校验。
- 建立专业问答评测集。
- 支持多论文、多算法对比分析。

