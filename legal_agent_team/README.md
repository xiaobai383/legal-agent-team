# ⚖️ AI Legal Agent Team — 法律智能体团队

> 多智能体协作分析法律文档，提供专业法律意见
> 基于 Agno 框架，支持 DeepSeek / OpenAI / 本地 Ollama 等多种后端

---

## 📋 功能

| 功能 | 说明 |
|------|------|
| **上传法律文档** | 上传 PDF 文件，自动向量化存入知识库 |
| **合同审查** | 识别关键条款、义务和潜在风险 |
| **法律研究** | 检索相关法律案例和判例 |
| **风险评估** | 分析法律风险和 liability |
| **合规检查** | 检查法规合规性 |
| **自定义查询** | 自由提问，3 个 Agent 协作回答 |

## 🤖 架构

```
用户上传 PDF 法律文档
        │
        ▼
   ┌─────────────────────┐
   │  Qdrant 向量数据库   │  ← RAG: 文档→Embedding→存储
   │  (Ollama Embedding)  │
   └────────┬────────────┘
            │ 检索
            ▼
   ┌─────────────────────┐
   │   Team Lead          │  ← 团队协调
   │   (LLM)              │
   └────────┬────────────┘
            │ 分配任务
     ┌──────┼──────┬──────┐
     ▼      ▼      ▼      ▼
  Legal   Contract  Legal  DuckDuckGo
Researcher Analyst Strategist 搜索工具
(案例检索) (合同审查) (策略建议)  (外部知识)
```

---

## 🚀 快速开始

### 方案一：DeepSeek API（推荐 🌟）

**最适合国内用户，速度快、价格低、中文能力强**

#### 1️⃣ 安装依赖

```bash
cd D:\法律智能agent\legal_agent_team
pip install -r requirements.txt
```

#### 2️⃣ 启动服务

**启动 Qdrant（向量数据库）：**
```bash
docker run -p 6333:6333 qdrant/qdrant
```

**启动 Ollama（本地 Embedding）：**
```bash
# 安装 Ollama: https://ollama.com/download
ollama pull nomic-embed-text
ollama serve
```

#### 3️⃣ 配置环境

复制 `.env.example` 为 `.env`，填入你的 DeepSeek API Key：

```bash
copy .env.example .env
```

```
DEEPSEEK_API_KEY=sk-你的deepseek密钥
DEEPSEEK_API_BASE=https://api.deepseek.com/v1
LLM_MODEL=deepseek-chat
```

> 💡 **DeepSeek 注册地址**：https://platform.deepseek.com
> 💰 价格：输入 $0.27/M tokens，输出 $1.10/M tokens（约为 GPT-4o 的 1/10）

#### 4️⃣ 运行

```bash
streamlit run legal_agent_team.py
```

浏览器打开 http://localhost:8501

---

### 方案二：全本地运行（无需任何 API Key）

**完全离线，不依赖任何外部 API**

#### 前置条件

```bash
# 1. 安装 Ollama
#    下载: https://ollama.com/download

# 2. 拉取模型
ollama pull llama3.1:8b      # LLM 模型（约 4.7GB）
ollama pull nomic-embed-text  # Embedding 模型（约 274MB）

# 3. 启动 Qdrant（用 Docker）
docker run -p 6333:6333 qdrant/qdrant
```

#### 运行

```bash
pip install -r requirements.txt
streamlit run local_legal_agent.py
```

> ⚠️ 本地模型运行较慢，建议有 NVIDIA GPU（至少 8GB 显存）

---

### 方案三：OpenAI API

```bash
# 在 Streamlit 侧边栏选择 OpenAI
# 输入你的 OpenAI API Key
# 模型选择 gpt-4o 或 gpt-4o-mini
```

---

## 📁 项目结构

```
D:\法律智能agent\legal_agent_team\
├── legal_agent_team.py      # 主程序（DeepSeek / OpenAI 版）
├── local_legal_agent.py     # 全本地版（Ollama 离线）
├── requirements.txt         # Python 依赖
├── .env.example             # 环境变量模板
└── README.md                # 本文件
```

---

## 🔧 技术栈

| 组件 | 选型 | 说明 |
|------|------|------|
| **Agent 框架** | [Agno](https://github.com/agno-agi/agno) | 轻量级多 Agent 编排 |
| **LLM** | DeepSeek V3 / GPT-4o / Ollama | 多后端支持 |
| **向量数据库** | Qdrant | 高性能向量检索 |
| **Embedding** | Ollama + nomic-embed-text | 免费本地向量化 |
| **前端** | Streamlit | 快速交互式 UI |
| **搜索工具** | DuckDuckGo | 免费网络搜索 |

---

## 📝 使用流程

1. **侧边栏配置**：
   - 选择 LLM 提供商（DeepSeek / OpenAI）
   - 输入 API Key
   - 连接 Qdrant 数据库

2. **上传文档**：
   - 点击上传 PDF 法律文件
   - 等待向量化完成

3. **选择分析类型**：
   - 合同审查 / 法律研究 / 风险评估 / 合规检查 / 自定义

4. **查看结果**：
   - 📊 详细分析 — 完整的法律意见
   - 📌 关键点 — 要点归纳
   - 💡 建议 — 可操作的行动方案

---

## ⚠️ 免责声明

本工具仅供**学习和参考**使用，不构成正式法律意见。
所有分析结果应由**合格的法律专业人士**复核。

---

## 📚 扩展建议

- **换模型**：在代码中修改 `LLM_MODEL` 即可切换不同模型
- **加 Agent**：在 `create_legal_team()` 中添加更多专业 Agent
- **改语言**：修改 `instructions` 中的语言设置
- **增加文档类型**：修改代码支持 .docx / .txt 等格式
