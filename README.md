<div align="center">

<a href="https://vectify.ai/pageindex" target="_blank">
  <img src="https://github.com/user-attachments/assets/46201e72-675b-43bc-bfbd-081cc6b65a1d" alt="PageIndex Banner" />
</a>

<br/>
<br/>

<p align="center">
  <a href="https://trendshift.io/repositories/14736" target="_blank"><img src="https://trendshift.io/api/badge/repositories/14736" alt="VectifyAI%2FPageIndex | Trendshift" style="width: 250px; height: 55px;" width="250" height="55"/></a>
</p>

<p align="center"><b>基于推理的 RAG&nbsp; ◦ &nbsp;无需向量数据库&nbsp; ◦ &nbsp;无需分块&nbsp; ◦ &nbsp;类人检索</b></p>

<h4 align="center">
  <a href="https://vectify.ai">🏠 主页</a>&nbsp; • &nbsp;
  <a href="https://chat.pageindex.ai">🖥️ 平台</a>&nbsp; • &nbsp;
  <a href="https://pageindex.ai/mcp">🔌 MCP</a>&nbsp; • &nbsp;
  <a href="https://docs.pageindex.ai/quickstart">📚 API</a>&nbsp; • &nbsp;
  <a href="https://discord.com/invite/VuXuf29EUj">💬 Discord</a>&nbsp; • &nbsp;
  <a href="https://ii2abc2jejf.typeform.com/to/tK3AXl8T">✉️ 联系我们</a>&nbsp;
</h4>

</div>

---

<details open>
<summary><h2>📢 最新动态</h2></summary>

 **🚀 新版本发布：**
- [🔥 **PageIndex Chat**](https://chat.pageindex.ai)：首个专为专业长文档打造的类人文档分析智能体平台——同时提供 [API](https://docs.pageindex.ai/quickstart)（测试版）。
<!-- - [**PageIndex Chat API**](https://docs.pageindex.ai/quickstart): An API that brings PageIndex's advanced long-document intelligence directly into your applications and workflows. -->
- [**PageIndex MCP**](https://pageindex.ai/mcp)：将 PageIndex 集成到 Claude、Cursor 或任何支持 MCP 的智能体中，以基于推理的类人方式与长 PDF 对话。

 **🧪 实践教程：**
* [**无向量 RAG 笔记本**](https://github.com/VectifyAI/PageIndex/blob/main/cookbook/pageindex_RAG_simple.ipynb)：使用 **PageIndex** 实现基于推理的 RAG 的最小化实践示例——无需向量、无需分块、类人检索。
* [基于视觉的无向量 RAG 笔记本](https://github.com/VectifyAI/PageIndex/blob/main/cookbook/vision_RAG_pageindex.ipynb)：体验无需 OCR 的文档理解，通过 PageIndex 的视觉检索工作流直接对 PDF 页面图像进行检索和推理。

 **📜 技术文章：**
* ⭐ [**PageIndex 概述**](https://pageindex.ai/blog/pageindex-intro)：介绍 PageIndex 框架——一种*智能体式、上下文内*的**树索引**，使 LLM 能够对长文档执行**基于推理的类人检索**，无需向量数据库或分块。
* [我们还需要 OCR 吗？](https://pageindex.ai/blog/do-we-need-ocr)：探讨基于视觉的推理原生 RAG 如何挑战传统 OCR 流程，以及为什么文档 AI 的未来可能是*无向量*和*基于视觉*的。
</details>


# 📑 PageIndex 简介

你是否对向量数据库在长专业文档上的检索准确率感到沮丧？传统的基于向量的 RAG 依赖语义*相似性*而非真正的*相关性*。但**相似性 ≠ 相关性**——我们在检索中真正需要的是**相关性**，而这需要**推理**。当处理需要领域专业知识和多步推理的专业文档时，相似性搜索往往力不从心。

受 AlphaGo 启发，我们提出了 **[PageIndex](https://vectify.ai/pageindex)**——一个**_无向量_**、**基于推理的 RAG** 系统，它为长文档构建*层次化树索引*，并通过对该索引进行*推理*来实现*检索*。它模拟**人类专家**通过**树搜索**浏览和提取复杂文档知识的方式，使 LLM 能够*思考*和*推理*以找到最相关的文档章节。检索分两步进行：

1. 生成文档的"目录式"**树结构索引**
2. 通过**树搜索**执行基于推理的检索

<div align="center">
    <img src="https://docs.pageindex.ai/images/cookbook/vectorless-rag.png" width="70%">
</div>

### 🧩 特性

与传统*基于向量的 RAG* 相比，**PageIndex** 具有以下特点：
- **无需向量数据库**：使用文档结构和 LLM 推理进行检索，而非向量搜索。
- **无需分块**：文档按自然章节组织，而非人为切块。
- **类人检索**：模拟人类专家浏览和提取复杂文档知识的方式。
- **透明的检索过程**：基于推理的检索——可追溯、可解释。告别近似向量搜索（"氛围检索"）。

PageIndex 驱动的基于推理的 RAG 系统在 FinanceBench 上达到了 [98.7% 的准确率](https://github.com/VectifyAI/Mafin2.5-FinanceBench)，展示了专业文档分析领域的**最先进**性能（详见我们的[博客文章](https://vectify.ai/blog/Mafin2.5)）。

### ⚙️ 部署选项
- 🛠️ 自托管——使用本开源仓库在本地运行。
- ☁️ **云服务**——通过我们的 🖥️ [平台](https://chat.pageindex.ai/)、🔌 [MCP](https://pageindex.ai/mcp) 或 📚 [API](https://docs.pageindex.ai/quickstart) 即时体验。

### 🧪 快速上手

- 试试 [_**无向量 RAG 笔记本**_](https://github.com/VectifyAI/PageIndex/blob/main/cookbook/pageindex_RAG_simple.ipynb)——使用 **PageIndex** 实现基于推理的 RAG 的*最小化*实践示例。
- 体验 [*基于视觉的无向量 RAG*](https://github.com/VectifyAI/PageIndex/blob/main/cookbook/vision_RAG_pageindex.ipynb)——无需 OCR；一个直接处理页面图像的最小化推理原生 RAG 流程。

<div align="center">
  <a href="https://colab.research.google.com/github/VectifyAI/PageIndex/blob/main/cookbook/pageindex_RAG_simple.ipynb" target="_blank" rel="noopener">
    <img src="https://img.shields.io/badge/Open_In_Colab-Vectorless_RAG-orange?style=for-the-badge&logo=googlecolab" alt="Open in Colab: Vectorless RAG" />
  </a>
  &nbsp;&nbsp;
  <a href="https://colab.research.google.com/github/VectifyAI/PageIndex/blob/main/cookbook/vision_RAG_pageindex.ipynb" target="_blank" rel="noopener">
    <img src="https://img.shields.io/badge/Open_In_Colab-Vision_RAG-orange?style=for-the-badge&logo=googlecolab" alt="Open in Colab: Vision RAG" />
  </a>
</div>

---

# 🌲 PageIndex 树结构
PageIndex 可以将长篇 PDF 文档转换为语义化的**树结构**，类似于_"目录"_，但专为大语言模型（LLM）优化。适用于：财务报告、监管文件、学术教材、法律或技术手册，以及任何超出 LLM 上下文限制的文档。

以下是示例输出。查看更多[示例文档](https://github.com/VectifyAI/PageIndex/tree/main/tests/pdfs)和[生成的树结构](https://github.com/VectifyAI/PageIndex/tree/main/tests/results)。

```jsonc
...
{
  "title": "Financial Stability",
  "node_id": "0006",
  "start_index": 21,
  "end_index": 22,
  "summary": "The Federal Reserve ...",
  "nodes": [
    {
      "title": "Monitoring Financial Vulnerabilities",
      "node_id": "0007",
      "start_index": 22,
      "end_index": 28,
      "summary": "The Federal Reserve's monitoring ..."
    },
    {
      "title": "Domestic and International Cooperation and Coordination",
      "node_id": "0008",
      "start_index": 28,
      "end_index": 31,
      "summary": "In 2023, the Federal Reserve collaborated ..."
    }
  ]
}
...
```

你可以使用本开源仓库生成 PageIndex 树结构，或试用我们的 [API](https://docs.pageindex.ai/quickstart) 服务。

---

# 📦 使用方法

按照以下步骤从 PDF 文档生成 PageIndex 树。

### 1. 安装依赖

```bash
pip3 install --upgrade -r requirements.txt
```

### 2. 设置 OpenAI API 密钥

在根目录创建 `.env` 文件并添加你的 API 密钥：

```bash
CHATGPT_API_KEY=your_openai_key_here
```

### 2a. 配置 OpenAI 兼容端点（可选）

默认使用官方 OpenAI 端点；如需接入自建 vLLM/OneAPI 或其他 OpenAI 兼容服务，可通过环境变量或 `pageindex/config.yaml` 配置：

**环境变量（优先）**
```bash
# API Key：默认读取 CHATGPT_API_KEY 或 OPENAI_API_KEY，可在配置中覆盖
CHATGPT_API_KEY=your_openai_key_here
# 兼容端点 base_url（示例）
OPENAI_BASE_URL=https://your-openai-compatible-endpoint/v1
# 供应商标识，当前仅支持 openai 兼容协议
LLM_PROVIDER=openai
```

**配置文件（覆盖环境变量）**
```yaml
# pageindex/config.yaml 片段
llm_provider: "openai"
openai_base_url: "https://your-openai-compatible-endpoint/v1"  # 留空则走官方
openai_api_key: "sk-xxxx"  # 留空则读取环境变量
```

### 3. 对 PDF 运行 PageIndex

```bash
python3 run_pageindex.py --pdf_path /path/to/your/document.pdf
```

<details>
<summary><strong>可选参数</strong></summary>
<br>
你可以使用以下可选参数自定义处理过程：

```
--model                 使用的 OpenAI 模型（默认：gpt-4o-2024-11-20）
--toc-check-pages       检查目录的页数（默认：20）
--max-pages-per-node    每个节点的最大页数（默认：10）
--max-tokens-per-node   每个节点的最大 token 数（默认：20000）
--if-add-node-id        添加节点 ID（yes/no，默认：yes）
--if-add-node-summary   添加节点摘要（yes/no，默认：yes）
--if-add-doc-description 添加文档描述（yes/no，默认：yes）
```
</details>

<details>
<summary><strong>Markdown 支持</strong></summary>
<br>
我们还为 PageIndex 提供了 Markdown 支持。你可以使用 `-md_path` 参数为 Markdown 文件生成树结构。

```bash
python3 run_pageindex.py --md_path /path/to/your/document.md
```

> 注意：此功能使用 "#" 来确定节点标题及其层级。例如，"##" 是第 2 级，"###" 是第 3 级，以此类推。请确保你的 Markdown 文件格式正确。如果你的 Markdown 文件是从 PDF 或 HTML 转换而来，我们不建议使用此功能，因为大多数现有转换工具无法保留原始层级结构。建议使用我们的 [PageIndex OCR](https://pageindex.ai/blog/ocr)（专为保留原始层级结构设计）将 PDF 转换为 Markdown 文件，然后再使用此功能。
</details>

### 🖥️ Web Demo（上传 + 预览 + 对话）

- 额外安装演示依赖（默认已安装 PageIndex 依赖）：`pip install -r demo_web/requirements.txt`
- 文档处理沿用现有配置：在根目录 `.env` 配置 `CHATGPT_API_KEY` 或编辑 `pageindex/config.yaml` 中的 `openai_api_key`
- 对话依赖本地/远程 Ollama 兼容端点（必填）：在 `.env` 或 `pageindex/config.yaml` 配置  
  `OLLAMA_BASE_URL=http://localhost:11434/v1`，`OLLAMA_MODEL=llama3`（如需鉴权可额外设置 `OLLAMA_API_KEY`）
- 启动服务：`uvicorn demo_web.app:app --reload --port 8000`，打开 `http://localhost:8000/` 拖拽 PDF/Markdown 体验上传→列表→预览→对话闭环
- 最小验证（无需额外文件）：`echo "# Demo\n\n## 小节\n内容示例" > demo_data/uploads/demo.md` 后执行  
  `curl -F "file=@demo_data/uploads/demo.md" http://localhost:8000/api/upload`，返回 `id` 后访问 `/api/results/<id>` 与 `/api/chat`

---

<!-- # ☁️ 使用 PageIndex OCR 改进树生成

本仓库专为简单 PDF 生成 PageIndex 树结构而设计，但许多实际场景涉及经典 Python 工具难以解析的复杂 PDF。然而，从 PDF 文档中提取高质量文本仍然是一个非平凡的挑战。大多数 OCR 工具只能提取页面级内容，丢失了更广泛的文档上下文和层级结构。

为此，我们推出了 PageIndex OCR——首个专为保留文档全局结构而设计的长上下文 OCR 模型。PageIndex OCR 在识别真实层级和跨页面语义关系方面显著优于其他领先的 OCR 工具，如 Mistral 和 Contextual AI 的工具。

- 在我们的 [Dashboard](https://dash.pageindex.ai/) 体验下一代 OCR 质量。
- 通过我们的 [API](https://docs.pageindex.ai/quickstart) 将 PageIndex OCR 无缝集成到你的技术栈中。

<p align="center">
  <img src="https://github.com/user-attachments/assets/eb35d8ae-865c-4e60-a33b-ebbd00c41732" width="80%">
</p>

--- -->

# 📈 案例研究：领先的金融问答基准测试

[Mafin 2.5](https://vectify.ai/mafin) 是一个由 **PageIndex** 驱动的基于推理的金融文档分析 RAG 系统。它在 [FinanceBench](https://arxiv.org/abs/2311.11944) 基准测试中达到了最先进的 [**98.7% 准确率**](https://vectify.ai/blog/Mafin2.5)——显著优于传统的基于向量的 RAG 系统。

PageIndex 的层次化索引使得从复杂的金融报告（如 SEC 文件和收益披露）中精确导航和提取相关内容成为可能。

👉 查看完整的[基准测试结果](https://github.com/VectifyAI/Mafin2.5-FinanceBench)和我们的[博客文章](https://vectify.ai/blog/Mafin2.5)，了解详细的对比和性能指标。

<div align="center">
  <a href="https://github.com/VectifyAI/Mafin2.5-FinanceBench">
    <img src="https://github.com/user-attachments/assets/571aa074-d803-43c7-80c4-a04254b782a3" width="70%">
  </a>
</div>

---

# 🧭 资源

* 📖 [教程](https://docs.pageindex.ai/doc-search)：实用指南和策略，包括*文档搜索*和*树搜索*。
* 🧪 [实践教程](https://docs.pageindex.ai/cookbook/vectorless-rag-pageindex)：可运行的实践示例和高级用例。
* 📝 [博客](https://pageindex.ai/blog)：技术文章、研究洞察和产品更新。
* ⚙️ [MCP 设置](https://pageindex.ai/mcp#quick-setup) & [API 文档](https://docs.pageindex.ai/quickstart)：集成详情和配置选项。

---

### ⭐ 支持我们

如果你喜欢我们的项目，请给我们一个 star。谢谢！

<p>
  <img src="https://github.com/user-attachments/assets/eae4ff38-48ae-4a7c-b19f-eab81201d794" width="80%">
</p>

### 联系我们

[![Twitter](https://img.shields.io/badge/Twitter-000000?style=for-the-badge&logo=x&logoColor=white)](https://x.com/VectifyAI)&nbsp;
[![LinkedIn](https://img.shields.io/badge/LinkedIn-0077B5?style=for-the-badge&logo=linkedin&logoColor=white)](https://www.linkedin.com/company/vectify-ai/)&nbsp;
[![Discord](https://img.shields.io/badge/Discord-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discord.com/invite/VuXuf29EUj)&nbsp;
[![Contact Us](https://img.shields.io/badge/Contact_Us-3B82F6?style=for-the-badge&logo=envelope&logoColor=white)](https://ii2abc2jejf.typeform.com/to/tK3AXl8T)

---

© 2025 [Vectify AI](https://vectify.ai)
