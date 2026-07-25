# 法律智能助手

本仓库正在按独立里程碑，将旧版法律 Agent 与隐私优先工作流助手重构为企业就绪的法律助手。

## 当前状态

当前仅启用里程碑 1：

- FastAPI 版本化系统接口
- Vue 3 + TypeScript + Pinia 应用壳
- 可复用 SSE 客户端
- Docker Compose + Caddy 本地运行基线

登录、数据库、文件上传、脱敏、RAG 和多 Agent 尚未接入生产入口。

## 本地开发

后端：

```powershell
py -3.12 -m venv backend\.venv
uv pip install --python backend\.venv\Scripts\python.exe --require-hashes -r backend\requirements-dev.lock
backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload
```

前端：

```powershell
Set-Location frontend
npm ci
npm run dev
```

容器化启动：

```powershell
.\scripts\dev.ps1
```

访问 `http://127.0.0.1:8080`；OpenAPI 文档位于 `http://127.0.0.1:8080/api/v1/docs`。

## 验证

```powershell
.\scripts\check.ps1
```

统一检查会执行后端与前端测试、TypeScript 生产构建、依赖审计、旧 Agent 回归测试，以及使用独立 Compose 项目和临时端口的 Caddy 端到端 smoke；测试容器会自动清理。

## Legacy 边界

`legal_agent_team/` 是旧版 Streamlit/Agno 实现，当前保持只读参考状态。新 API 不导入或启动该目录中的代码。

旧版系统面向中文法律分析，使用 Agno 组织研究员、分析师、策略师和协调者，结合 Qdrant、BM25、RRF 与重排序完成法律知识检索，并支持 DeepSeek、OpenAI 和 Ollama 后端。旧入口及其环境变量继续保留，仅用于迁移期间回归验证；新功能只进入 `backend/` 和 `frontend/`。

```mermaid
flowchart LR
    User["用户输入或文档"] --> UI["旧版 Streamlit UI"]
    UI --> Coordinator["协调 Agent"]
    Coordinator --> Researcher["研究 Agent"]
    Coordinator --> Analyst["分析 Agent"]
    Coordinator --> Strategist["策略 Agent"]
    Researcher --> Retriever["Qdrant + BM25 + RRF"]
    Retriever --> Agents["旧版共享工作区"]
    Agents --> LLM["DeepSeek / OpenAI / Ollama"]
```

旧版典型能力包括法规检索、案情与争议焦点分析、风险提示、策略建议和本地模型离线问答。它不会被删除，但不会接入新的生产入口。
