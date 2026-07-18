# Legal Agent Team

面向中文法律分析场景的多智能体 RAG 系统。项目通过多个 Agent 分工协作，结合中国法律条文知识库、混合检索和多模型后端，支持法规检索、案情分析、策略生成与结构化结果输出。

## Highlights

- 多智能体协作：基于 Agno 构建研究员、分析师、策略师、协调者 4 类角色。
- RAG 检索增强：支持 Qdrant 向量检索、BM25 关键词检索、RRF 融合与重排序。
- 法律知识库：预加载约 180 部中国法律条文，用于提升法律问答和分析的专业性。
- 多模型后端：支持 DeepSeek、OpenAI、Ollama 切换，兼容云端 API 与本地离线模型。
- 可视化交互：基于 Streamlit 提供文档上传、分析模式选择与结构化结果展示。

## What It Solves

通用大模型在法律场景中容易出现依据不清、上下文不足和输出结构不稳定的问题。本项目通过“检索增强 + 多 Agent 分工 + 结构化输出”降低幻觉风险，并让法律分析过程更可追踪。

典型使用场景：

- 输入案情描述，检索相关法律条文。
- 对合同、纠纷、咨询材料进行初步法律分析。
- 生成争议焦点、适用法条、风险提示和策略建议。
- 在本地模型环境下完成离线法律知识问答。

## Architecture

```mermaid
flowchart LR
    User[User Input / Document] --> UI[Streamlit UI]
    UI --> Coordinator[Coordinator Agent]
    Coordinator --> Researcher[Researcher Agent]
    Coordinator --> Analyst[Analyst Agent]
    Coordinator --> Strategist[Strategist Agent]
    Researcher --> Retriever[RAG Retriever]
    Retriever --> Qdrant[Qdrant Vector Search]
    Retriever --> BM25[BM25 Keyword Search]
    Qdrant --> Fusion[RRF Fusion + Rerank]
    BM25 --> Fusion
    Fusion --> Agents[Agent Workspace]
    Agents --> LLM[DeepSeek / OpenAI / Ollama]
    LLM --> Result[Structured Legal Analysis]
```

## Tech Stack

| Layer | Tools |
| --- | --- |
| Agent Framework | Agno |
| Backend / Pipeline | Python |
| Retrieval | Qdrant, BM25, RRF, reranking |
| LLM Backend | DeepSeek, OpenAI, Ollama |
| UI | Streamlit |
| Knowledge Base | Chinese legal statutes |

## Quick Start

> 根据你的真实入口文件调整最后一行命令。如果项目入口不是 `app.py`，请替换成实际文件名。

```bash
git clone https://github.com/xiaobai383/legal-agent-team.git
cd legal-agent-team

python -m venv .venv
.venv\Scripts\activate

pip install -r requirements.txt
cp .env.example .env

streamlit run app.py
```

## Environment Variables

```env
DEEPSEEK_API_KEY=your_deepseek_api_key
OPENAI_API_KEY=your_openai_api_key
OLLAMA_BASE_URL=http://localhost:11434
QDRANT_URL=http://localhost:6333
```

## Core Features

### 1. Multi-Agent Collaboration

系统将法律分析拆分为多个职责明确的 Agent：

- Researcher：检索相关法律条文和背景资料。
- Analyst：分析案情事实、争议焦点和法律适用。
- Strategist：生成处理策略、风险提示和建议路径。
- Coordinator：协调 Agent 任务、同步上下文并整合最终输出。

### 2. Hybrid RAG Retrieval

检索管线结合语义检索和关键词检索：

- 使用递归切分构建法律条文知识片段。
- 使用 Qdrant 完成向量相似度检索。
- 使用 BM25 补足法律关键词、条文编号等精确匹配能力。
- 使用 RRF 融合多路召回结果，并通过重排序提升上下文质量。

### 3. Multi-Backend LLM Support

项目支持不同模型后端：

- DeepSeek：适合中文法律分析和在线推理。
- OpenAI：适合通用复杂推理和稳定输出。
- Ollama：适合本地离线部署和隐私敏感场景。

## Project Structure

```text
legal-agent-team/
├── app.py                  # Streamlit entrypoint
├── requirements.txt
├── .env.example
├── legal_agent_team/       # Agent, retrieval, model backend modules
├── data/                   # Legal statute corpus
└── README.md
```

## Roadmap

- 增加案例库检索，支持“法条 + 类案”联合分析。
- 增加引用来源展示，让每条结论对应可追踪依据。
- 增加 Docker Compose 一键启动。
- 增加评测集，用于比较不同模型和检索策略的回答质量。

## Why This Project Matters

这个项目重点展示了我在 LLM 应用开发中的工程能力：能将 Agent 编排、RAG 检索、模型后端适配和可交互界面组合成一个可运行的 AI 应用，而不只是调用单个大模型 API。
