# Doublet Literature Assistant

### A Local RAG-powered Literature Assistant for Single-cell RNA-seq Doublet Detection

**Doublet Literature Assistant** is a locally deployable, Retrieval-Augmented Generation (RAG) system designed to help researchers explore scientific literature on doublet detection in single-cell RNA sequencing (scRNA-seq).

It integrates local large language models, hybrid retrieval, scientific terminology processing, and evidence-based question answering to make doublet detection literature easier to search, understand, compare, and verify.

The project focuses on literature intelligence rather than directly performing doublet detection on gene expression matrices.

---

## Overview

Doublets are a common source of technical artifacts in single-cell RNA sequencing experiments. Numerous computational methods have been developed to identify and remove doublets, including Scrublet, DoubletFinder, scDblFinder, and Solo.

However, understanding the differences between these methods often requires reading multiple research papers, comparing experimental settings, and tracing methodological details across publications.

Doublet Literature Assistant addresses this challenge by providing a local AI-powered literature assistant.

Researchers can ask questions in natural language and receive answers grounded in indexed scientific publications, with references to supporting passages and PDF page numbers.

### Key Principles

- **Local-first:** Run language models and retrieval components locally.
- **Literature-grounded:** Generate answers using indexed scientific publications.
- **Evidence-traceable:** Associate generated claims with retrieved literature passages.
- **Domain-oriented:** Support scientific terminology related to single-cell doublet detection.
- **Reproducible:** Maintain a locally managed literature collection and searchable index.

## Key Features

### 1. Local LLM Inference

- Run local language models using Apple MLX.
- Support Chinese-language scientific question answering.
- Reduce dependence on external LLM APIs.

### 2. Hybrid Retrieval

Combine semantic and keyword-based retrieval:

- Dense retrieval using BGE-M3 embeddings.
- Sparse retrieval using SQLite FTS5.
- Reciprocal Rank Fusion (RRF) for result integration.

This combination helps retrieve both semantically relevant passages and documents containing specific scientific terminology.

### 3. Literature-grounded Question Answering

Use retrieved scientific passages as contextual evidence for answer generation.

Typical questions include:

- What is the underlying principle of Scrublet?
- What are the limitations of DoubletFinder?
- How do Scrublet and scDblFinder differ?
- How is the expected doublet rate estimated?
- What benchmarking strategies are used to evaluate doublet detection methods?

### 4. Evidence Traceability

- Associate answers with retrieved literature passages.
- Preserve source document information.
- Provide PDF page references where available.
- Support verification against original publications.

### 5. Scientific Terminology Support

Support Chinese-English terminology related to single-cell analysis and doublet detection.

Examples:

| English | Chinese |
|---|---|
| Doublet | 双胞 |
| Homotypic Doublet | 同型双胞 |
| Heterotypic Doublet | 异型双胞 |
| Doublet Detection | 双胞检测 |
| Single-cell RNA-seq | 单细胞 RNA 测序 |
| False Positive | 假阳性 |
| False Negative | 假阴性 |

### 6. Local PDF Knowledge Base

- Import scientific papers in PDF format.
- Extract and organize document content.
- Build searchable vector and keyword indexes.
- Update the local literature collection.

---

## RAG Architecture

The system follows a hybrid retrieval and evidence-grounded generation architecture.

```mermaid
flowchart TD
    A["Scientific PDF Collection"] --> B["PDF Text Extraction"]
    B --> C["Document Chunking"]
    C --> D["Metadata and Terminology Processing"]

    D --> E["BGE-M3 Embeddings"]
    D --> F["SQLite FTS5 Index"]

    E --> G["Dense Retrieval"]
    F --> H["Sparse Retrieval"]

    I["User Question"] --> J["Query Processing"]
    J --> G
    J --> H

    G --> K["RRF Fusion"]
    H --> K

    K --> L["Context Selection"]
    L --> M["Local LLM: Qwen3"]
    M --> N["Evidence-grounded Answer"]
    N --> O["Source Passages and PDF References"]
```

### Retrieval Pipeline

| Component | Technology | Purpose |
|---|---|---|
| Embedding | BGE-M3 | Semantic representation |
| Vector Database | ChromaDB | Dense vector retrieval |
| Keyword Search | SQLite FTS5 | Full-text retrieval |
| Ranking Fusion | RRF | Combine retrieval results |
| Generation | Qwen3 | Answer generation |
| Inference | Apple MLX | Local model execution |
| Interface | Streamlit | Interactive web interface |

Reranking is configurable and disabled by default.

---

## System Requirements

### Supported Environment

- Operating System: macOS
- Hardware: Apple Silicon (M-series)
- Python: 3.12
- Recommended RAM: 16 GB or more
- Internet connection: Required for initial model downloads

The actual memory and storage requirements depend on the selected models, document collection, and workload.

### Models

The project uses local models for embedding and answer generation.

| Task | Model |
|---|---|
| Text Embedding | BGE-M3 |
| Answer Generation | Qwen3-4B-Instruct |
| Optional Reranking | Configurable local reranker |

Model files are downloaded and stored locally before inference.

---

## Installation

### 1. Clone the Repository

```bash
git clone https://github.com/bio-apple/doublet.git

cd doublet
```

### 2. Install Dependencies

```bash
python3 -m pip install -r requirements.txt
```

Ensure that the Python environment is compatible with the project's Apple MLX dependencies.

### 3. Download Required Models

Download the embedding and generation models according to the project configuration.

The model configuration is maintained in:

```text
config/models.yaml
```

Ensure that the configured model paths point to valid local model directories.

---

## Quick Start

### 1. Start the Application

```bash
./start.sh
```

### 2. Open the Web Interface

Open your browser and navigate to:

```text
http://127.0.0.1:8501
```

### 3. Build the Literature Index

Place scientific PDF files in the designated literature directory and use the project's indexing workflow to build or update the searchable knowledge base.

### 4. Ask Scientific Questions

Enter questions in the Streamlit interface.

For example:

```text
What are the major differences between
Scrublet and DoubletFinder?

What are the limitations of homotypic
doublet detection?

How do different studies evaluate
doublet detection performance?
```

The assistant retrieves relevant literature passages and generates answers based on the available evidence.

---

## How It Works

### 1. Document Processing

Scientific PDFs are processed to extract text and relevant document information.

The extracted content is divided into searchable passages with associated metadata.

### 2. Index Construction

Two complementary indexes are maintained:

- A vector index for semantic retrieval.
- A full-text index for keyword-based retrieval.

### 3. Hybrid Retrieval

When a question is submitted, the system searches both indexes.

RRF combines the ranked retrieval results to produce a unified candidate list.

### 4. Context Assembly

Relevant passages are selected and organized into the context supplied to the language model.

### 5. Answer Generation

The local LLM generates a response using the retrieved literature as supporting context.

### 6. Evidence Presentation

The system associates answer references with retrieved passages and source documents to facilitate verification.

---

## Configuration

Model and retrieval settings are maintained in:

```text
config/models.yaml
```

Configuration may include:

- Embedding model paths.
- Generation model paths.
- Reranker configuration.
- Reranker enable/disable settings.
- Translation-related settings.

Review the configuration file before running the application.

### Reranking

Reranking is optional and disabled by default.

When a compatible reranker is configured and enabled, retrieved candidates can undergo an additional relevance-ranking step.

---

## Knowledge Base Management

The literature knowledge base is maintained locally.

Recommended workflow:

1. Collect relevant scientific publications.
2. Place PDF files in the designated literature directory.
3. Run the indexing process.
4. Verify that the documents have been successfully indexed.
5. Start querying the literature collection.

For better retrieval quality, prioritize:

- Original research articles.
- Methodological publications.
- Benchmarking studies.
- Peer-reviewed scientific literature.

The quality of generated answers depends on the coverage, accuracy, and extraction quality of the indexed documents.

---

## Limitations

Doublet Literature Assistant is a literature assistant, not a doublet detection algorithm.

The following limitations should be considered:

- It does not directly process gene expression matrices.
- It does not perform doublet detection on AnnData objects.
- It does not replace Scrublet, DoubletFinder, scDblFinder, or other computational tools.
- Its answers are limited by the indexed literature collection.
- PDF extraction quality may affect retrieval accuracy.
- Scanned PDFs without an extractable text layer may require additional OCR processing.
- Generated answers may contain errors and should be verified against original publications.
- Local model inference requires compatible hardware and dependencies.

---

## Evaluation

The project includes an evaluation module:

```text
doublet_rag/evaluation.py
```

The evaluation framework is intended to assess retrieval and answer quality.

Planned evaluation dimensions include:

| Metric | Description |
|---|---|
| Recall@K | Relevant evidence retrieval coverage |
| MRR | Ranking quality of relevant passages |
| Answer Correctness | Factual accuracy of generated answers |
| Citation Accuracy | Correctness of source references |
| Evidence Faithfulness | Whether claims are supported by retrieved evidence |

A manually reviewed benchmark dataset is needed for systematic quantitative evaluation.

Evaluation capabilities should be considered under development until a validated benchmark and corresponding results are available.

---

## Project Structure

```text
doublet/
├── doublet_rag/
│   ├── corpus.py
│   ├── embed.py
│   ├── ask.py
│   ├── answer.py
│   ├── evaluation.py
│   └── terms/
│
├── config/
│   └── models.yaml
│
├── pdf/
├── data/
├── evaluation/
├── tests/
│
├── app.py
├── start.sh
├── requirements.txt
├── CONTEXT.md
└── README.md
```

---

## Troubleshooting

### Port 8501 Is Already in Use

Another process may be using the default Streamlit port.

Stop the existing process or configure an available port according to the application startup settings.

### Model Download Problems

Check network connectivity and verify that the configured model directories are accessible.

### PDF Not Indexed

Check that:

- The PDF file is valid.
- The file is located in the designated directory.
- Its text can be extracted.
- The indexing process completed successfully.

### Insufficient Memory

Reduce the workload or use smaller compatible models.

### Reranker Not Available

Verify that reranking is disabled or that the configured reranker model is installed locally.

---

## Development

Contributions and suggestions are welcome.

Potential areas for future development include:

- Improved query rewriting.
- Cross-encoder reranking.
- Parent-child document retrieval.
- Scientific knowledge graph integration.
- Evidence and citation validation.
- Expanded multilingual evaluation datasets.
- Multi-paper comparative analysis.

Contributions should prioritize scientific accuracy, reproducibility, and evidence traceability.

---

## Acknowledgements

This project builds upon open-source technologies and research models, including:

- [BGE-M3](https://huggingface.co/BAAI/bge-m3)
- [Qwen](https://github.com/QwenLM/Qwen3)
- [Apple MLX](https://github.com/ml-explore/mlx)
- [ChromaDB](https://github.com/chroma-core/chroma)
- [SQLite](https://www.sqlite.org/)
- [Streamlit](https://github.com/streamlit/streamlit)

We acknowledge the researchers and developers who have contributed to the open-source single-cell analysis ecosystem.

---

## License

See the repository's LICENSE file for licensing information.

---

## 中文简介

**Doublet Literature Assistant** 是一个面向单细胞 RNA 测序（scRNA-seq）Doublet Detection 领域的本地化文献智能助手。

项目采用 RAG（Retrieval-Augmented Generation）架构，结合 BGE-M3、ChromaDB、SQLite FTS5、RRF 和本地 Qwen3 模型，实现专业文献的混合检索与智能问答。

主要特点：

- 本地运行大语言模型，减少对外部 API 的依赖。
- 结合语义向量检索与关键词检索，提高专业文献召回能力。
- 支持单细胞 Doublet Detection 领域中英文术语。
- 基于检索到的论文内容生成回答。
- 支持文献来源、原文段落和 PDF 页码追溯。
- 支持本地 PDF 文献库的构建与更新。

本项目定位为科研文献辅助工具，不直接执行 Doublet 检测，也不替代 Scrublet、DoubletFinder、scDblFinder 等算法。

**项目目标：让单细胞研究人员更高效地检索、理解、比较和验证 Doublet Detection 相关科学文献。**
