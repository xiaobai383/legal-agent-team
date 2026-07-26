# 法律智能助手

本仓库正在按独立里程碑，将旧版法律 Agent 重构为隐私优先、可审计的法律工作流助手。当前生产入口已完成里程碑 2。

## 当前状态

已启用：

- FastAPI 版本化 API、PostgreSQL 16、SQLAlchemy 2 和 Alembic；
- Argon2id 密码哈希、JWT access/refresh HttpOnly Cookie、CSRF 校验和登录限流；
- tenant/user 事务级身份与强制 PostgreSQL RLS；
- Vue 3 + TypeScript + Pinia 登录页和会话工作台；
- 会话的新建、列表、重命名、删除，以及脱敏消息的只读列表；
- Docker Compose、Caddy 和可重复的真实 PostgreSQL/端到端 smoke 验证。

尚未启用：文件上传、自动脱敏、消息发送、RAG 检索、模型调用和多 Agent 编排。前端不会展示尚不存在的消息发送入口。

## 首次运行

从 [.env.example](.env.example) 创建本机未跟踪的 `.env`，至少设置以下必填值。不要提交 `.env`；各密码和密钥应独立、随机，其中 PostgreSQL 密码还应适合嵌入数据库 URL。

```text
LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD
LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD
LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD
LEGAL_ASSISTANT_JWT_SECRET
LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD
```

首次部署还应显式确认管理员信息：

```text
LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_EMAIL=admin@example.com
LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_DISPLAY_NAME=Administrator
LEGAL_ASSISTANT_BOOTSTRAP_TENANT_NAME=Default Tenant
```

管理员密码至少 12 个字符。`bootstrap` 服务仅在租户或管理员不存在时创建记录；后续重启不会用环境变量覆盖已有管理员密码、显示名或租户名。修改 `LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD` 不是改密操作。

本地 Cookie 通过 HTTP 运行时保持 `LEGAL_ASSISTANT_COOKIE_SECURE=false`。生产环境必须终止 TLS，并设置为 `true`。

容器化启动：

```powershell
.\scripts\dev.ps1
```

访问 `http://127.0.0.1:8080`；OpenAPI 文档位于 `http://127.0.0.1:8080/api/v1/docs`。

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

## 验证

```powershell
.\scripts\check.ps1
```

统一检查会执行后端普通测试、一次性真实 PostgreSQL 测试、前端测试/构建/依赖审计、旧 Agent 回归和 Caddy 端到端 smoke。smoke 会使用运行时随机凭据完成 Cookie 登录、CSRF、会话 CRUD 与 API 重启持久化验证，并清理独立 Compose 项目。

第二阶段的接口、安全边界、迁移回滚、密码轮换与故障恢复见 [里程碑 2 运维与验收文档](docs/milestones/02-database-foundation.md)。

## Legacy 边界

`legal_agent_team/` 和 `legal_corpus/` 是旧版 Streamlit/Agno 法律分析实现及语料，当前保持只读参考状态。新 API 不导入或启动其中代码；旧入口及环境变量仅用于迁移期回归验证。

旧版系统使用研究员、分析师、策略师和协调者，结合 Qdrant、BM25、RRF 与重排序执行法规检索和法律分析。该能力不会被删除，但也尚未接入新的生产入口。
