# 法律智能助手 — 项目规则与并行开发地图(共享上下文)

本文件是并行里程碑开发的**唯一共享上下文**,所有窗口/Agent 开工前必须读完本文件。
仓库: `D:\法律智能agent`(唯一主仓库),远程 `https://github.com/xiaobai383/legal-agent-team.git`。

## 当前状态(2026-08-03)

| 里程碑 | 状态 | 所在分支 |
|---|---|---|
| M1 基线(FastAPI+Vue3+Docker+健康检查) | ✅ 已合并 | `main` |
| M2 认证工作区(JWT+Cookie+RLS+会话) | ✅ 已合并 | `main` |
| M3 安全文档处理(上传→脱敏→加密→确认) | ✅ 已合并 | `main`(merge of `claude/vigilant-kepler-de41d5`) |
| M4 法律知识检索(向量+法规库 RAG) | 🔄 窗口 A | `feat/m4-legal-corpus-rag` |
| M5 黑板与状态机(Celery/Redis/LangGraph) | 🔄 窗口 B | `feat/m5-blackboard-orchestration` |
| M6 主 Agent 与子 Agent | ⏳ 等 M4+M5 | 未创建 |
| M7 评判与最终回答 | ⏳ 等 M6 | 未创建 |
| M8 生产加固与验收 | 🔄 基建部分窗口 C | `feat/m8-observability-infra` |

## 硬性规则(违反即返工)

1. **只提交到自己的分支**,不碰 `main` 与别人分支;commit 用中文 Conventional Commits(`feat:`/`fix:`/`docs:` 等)。
2. **TDD**:先写失败测试(红)→ 实现(绿)→ 重构;以 pytest 结果作为完成证据。
3. **数据库**:
   - 新表必须在 `backend/app/db/models/` 下**自己的模型文件**中定义(已按域拆分:identity/chat/documents;M4 加 corpus 类、M5 加 orchestration 类,M6 加 agent 类——不要在别人文件里加)。
   - 迁移编号**预分配,不可占用他人编号**:0001-0003 已用;`0004`=M4(窗口 A)、`0005`=M5(窗口 B)、`0006`=M6(预留)、`0007`=M7(预留)、`0008`=M8(如有)。
   - 迁移必须验证可升级(`alembic upgrade head`)且可回滚(`alembic downgrade -1`)。
   - 所有业务表必须带 `tenant_id` + `user_id` + 强制 RLS(参考 M2 模式与 `backend/app/db/session.py`)。
4. **日志禁止记录原始敏感内容**(明文 PII、密码、密钥);只记 ID/哈希/脱敏文本。M3 的 `DocumentPlaceholder.encrypted_value` 已演示"加密落库"模式。
5. **Feature Flag 默认关闭**:OCR 默认 mock、MinIO 默认 filesystem、NLP 默认 off、LLM 调用 M6 之前一律禁止(M5 用 Fake 组件)。BGE-M3 embedding/reranker 是本地模型,可以直接接入。
6. **接口规范**:版本前缀 `/api/v1`;读=AccessCookie,写=AccessCookie+CSRF;新接口必须有 OpenAPI(自动生成即可,但要有 docstring);查询必须带 `tenant_id/user_id/session_id` 过滤。
7. **docker-compose.yml 服务块归属**(见文件头注释):M4 加 `qdrant`、M5 加 `redis`+`worker`、M8 加 `minio`/`prometheus`/`loki`/`grafana`/`caddy`;只新增自己的块,不修改其他块。
8. **后端新增依赖**:修改 `backend/pyproject.toml` 后运行 `uv pip install --python backend\.venv\Scripts\python.exe --require-hashes -r backend\requirements-dev.lock` 更新 lock;`agno` 只允许在 dev 依赖。
9. **前端**:M4/M5 不需要前端改动(无用户界面);如需改动,只碰自己的组件/文件。

## 验证命令(所有窗口通用)

```powershell
# 单元测试(全量)
backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# 真实 PostgreSQL 集成测试(需要 Docker Desktop 运行中)
.\scripts\test-db.ps1

# 全量回归:单测+集成+前端构建+smoke
.\scripts\check.ps1
```

集成测试在 `scripts/test-db.ps1` 中按 `backend\tests\test_*_api_integration.py` 文件列出;窗口新增集成测试文件时记得在 test-db.ps1 的 pytest 调用中追加。

## 完成输出

完成后:全部测试绿 → 提交推送自己分支 → 自建 `docs/reports/mX-report.md`(概览/接口清单/迁移/测试结果/门禁对照/遗留问题/复现命令)→ 告知主脑审查验收。主脑验收通过后合并进 `main`。

## 关键参考

- 计划书原文: `docs/milestones/01-baseline.md`、`02-database-foundation.md`(03 里程碑文档在 `docs/superpowers/plans/2026-07-28-milestone-3-secure-documents.md`)
- M3 文档处理实现: `backend/app/documents/`(加密、存储抽象、状态机、RLS 先例)
- 旧版 Agno/Qdrant 检索参考(只读,勿改): `legal_agent_team/`
