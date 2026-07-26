# Milestone 2：认证与持久化会话

## 范围与验收状态

里程碑 2 已启用 PostgreSQL 多租户数据层、Cookie 认证和持久化会话工作台。公共入口支持登录、刷新、退出、当前用户，以及会话的新建、列表、重命名、删除和脱敏消息只读列表。

本阶段不包含文件上传、自动脱敏、消息写入、RAG、模型调用或多 Agent 编排。`POST /sessions/{id}/messages` 不存在；`SessionService.append_message(...)` 和上下文组装是后续 Agent 流程使用的内部边界，不是当前公共写接口。

`legal_agent_team/` 与 `legal_corpus/` 未被新 API 导入或修改。

## 公共接口与数据流

公共接口均位于 `/api/v1`：

| 方法 | 路径 | 身份/CSRF | 用途 |
| --- | --- | --- | --- |
| `GET` | `/health`、`/version`、`/docs`、`/openapi.json` | 无 | 运行状态和接口描述 |
| `POST` | `/auth/login` | 无 | 校验凭据并设置三类 Cookie |
| `POST` | `/auth/refresh` | refresh Cookie + CSRF Cookie/Header | 轮换 access/refresh/CSRF |
| `POST` | `/auth/logout` | access Cookie + CSRF Cookie/Header | 吊销当前 refresh 并清除 Cookie |
| `GET` | `/auth/me` | access Cookie | 返回数据库中的当前用户 |
| `POST` | `/sessions` | access Cookie + CSRF Cookie/Header | 新建会话 |
| `GET` | `/sessions` | access Cookie | 列出当前 tenant/user 的会话 |
| `PATCH`、`DELETE` | `/sessions/{id}` | access Cookie + CSRF Cookie/Header | 重命名或删除自己的会话 |
| `GET` | `/sessions/{id}/messages` | access Cookie | 按序读取自己的脱敏消息 |

```mermaid
flowchart LR
    Browser["Vue 浏览器客户端"] -->|"Cookie + X-CSRF-Token"| Caddy
    Caddy --> API["FastAPI /api/v1"]
    API -->|"legal_app"| PostgreSQL
    API --> Tx["database_transaction"]
    Tx -->|"SET LOCAL tenant/user"| RLS["FORCE RLS"]
    RLS --> Data["users / sessions / messages / tokens / audit"]
    Roles["roles 协调服务"] -->|"每次 Compose 启动同步角色"| PostgreSQL
    Migrate["Alembic legal_owner"] --> PostgreSQL
    Bootstrap["幂等管理员引导"] --> PostgreSQL
```

前端请求只使用 `credentials: include`；应用状态、localStorage 和 sessionStorage 都不保存 access/refresh token。收到 `401` 时客户端最多调用一次 `/auth/refresh`，成功后重放原请求一次，不形成递归刷新。

## 认证安全模型

### 密码与登录

- 用户密码使用 `argon2-cffi` 的 Argon2id 哈希；数据库不保存明文密码。
- 邮箱在查询前校验、规范化并 `casefold`。
- 用户不存在、停用或密码错误统一返回认证失败，并使用固定 dummy hash 降低用户枚举信号。
- 登录限流键是 tenant、规范化邮箱和请求来源经 JWT secret 做 HMAC-SHA256 后的值；表中不保存邮箱或 IP 明文。
- 默认窗口为 15 分钟、最多 5 次失败、封禁 15 分钟。失败计数使用 PostgreSQL `INSERT ... ON CONFLICT DO UPDATE` 原子更新，并有并发真实数据库测试。

当前 Compose 经 Caddy 反向代理，应用读取的是直接连接方地址。若生产环境要按最终客户端 IP 限流，必须先建立可信代理链和严格的 forwarded-header 解析；不得直接信任任意客户端传入的 `X-Forwarded-For`。

### Access、refresh 与 CSRF

- access token 是 HS256 JWT，默认 15 分钟，包含 `sub`、`tid`、`csrf`、`jti`、`iat`、`exp`、`iss`、`aud`；放入 `legal_access` HttpOnly Cookie，路径 `/`。
- refresh token 是高熵不透明值，默认 7 天，放入 `legal_refresh` HttpOnly Cookie，路径 `/api/v1/auth`。数据库只存其 SHA-256 哈希、family ID、到期/吊销时间和 CSRF 哈希。
- `legal_csrf` 是可由浏览器客户端读取的 SameSite=Lax Cookie。所有写接口要求同值 `X-CSRF-Token` Header；服务端还把它与 access JWT claim 或 refresh 记录中的哈希绑定。
- 每次 refresh 都先锁定记录、吊销旧 token，再在同一 family 中签发新的 access/refresh/CSRF。再次使用已吊销 refresh 会触发 family 复用检测，并吊销该 family 内仍有效的 token。
- logout 吊销当前 refresh、写审计并清 Cookie。被窃取的 access JWT 没有服务端黑名单，可能在其短到期时间内继续有效；JWT secret 轮换会使现有 access JWT 失效。
- Cookie 在生产必须设置 `Secure=true` 并只经 TLS 传输；本地 HTTP 才允许 `false`。

## 数据隔离与消息边界

`legal_owner` 拥有数据库、`public` schema 和迁移表，但为 `NOSUPERUSER NOBYPASSRLS NOCREATEROLE`。API 只收到 `legal_app` 凭据。所有 tenant 数据表强制 RLS：

- `tenants` 绑定 `app.tenant_id`；
- `users` 绑定 tenant；
- `sessions`、`messages`、`refresh_tokens` 和已认证审计绑定 tenant + user；
- 匿名登录失败审计仅允许按限定事件插入，不可直接读取。

`database_transaction(...)` 在每个事务中用 `set_config(..., true)` 设置 tenant/user，事务结束后自动失效。应用不得绕过该入口；`legal_app` 凭据也不得发给浏览器、分析脚本或第三方组件。该 GUC 是应用信任边界，不是对持有数据库凭据的恶意客户端的身份认证机制。

`audit_events` 对运行角色只有 `SELECT`、`INSERT`，没有 `UPDATE`、`DELETE`。会话与消息通过 tenant/user 复合外键约束所有权。

`messages` 只有 `redacted_content`，不存在 `raw_content` 或 `original_content`。当前接口仅能读取这些已脱敏记录。上下文组装使用已批准摘要，加上摘要游标之后最近 12 条 user/assistant 消息，即最多最近 6 轮；工具和系统消息不进入这 12 条对话窗口。

## 首次启动与幂等引导

Compose 启动顺序为：

```text
db -> roles -> migrate -> bootstrap -> api -> web
```

首次启动前在未跟踪 `.env` 中设置：

```text
LEGAL_ASSISTANT_POSTGRES_BOOTSTRAP_PASSWORD
LEGAL_ASSISTANT_POSTGRES_OWNER_PASSWORD
LEGAL_ASSISTANT_POSTGRES_APP_PASSWORD
LEGAL_ASSISTANT_JWT_SECRET
LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD
```

同时确认管理员邮箱、显示名、tenant 名和默认 tenant UUID。管理员密码至少 12 字符；数据库密码需 URL-safe。

`bootstrap` 会按默认 tenant UUID 和规范化邮箱查询，只创建缺失的 tenant/user。重复启动不会覆盖已有密码哈希、显示名或 tenant 名。因此：

- 重启是幂等的；
- 改动 `LEGAL_ASSISTANT_BOOTSTRAP_ADMIN_PASSWORD` 不会轮换已有管理员密码；
- 管理员改密/用户管理尚无公共接口，必须通过经审计的独立运维流程实现，不能依赖 bootstrap。

## 角色密码同步与持久卷

`roles` 是每次 Compose 启动都会运行的一次性协调服务，而不是 `docker-entrypoint-initdb.d` 首次初始化脚本。它用 bootstrap `postgres` 凭据幂等创建或 `ALTER`：

- `legal_owner` 的密码和受限角色属性；
- `legal_app` 的密码和受限角色属性；
- 数据库和 `public` schema 的 owner。

因此，在保留 PostgreSQL volume 时更新 owner/app 密码的标准流程是：

1. 同时更新密钥存储中的 owner/app 环境值；
2. 重新运行 Compose，使 `roles` 成功完成；
3. `migrate`、`bootstrap` 和 `api` 使用新值重新创建；
4. 运行登录和会话 smoke，不输出密码。

bootstrap `postgres` 密码不同：官方镜像只在 volume 初始化时使用 `POSTGRES_PASSWORD`。对已有 volume 仅修改环境变量不会修改数据库中的 `postgres` 密码。该密码必须用旧凭据执行受控 `ALTER ROLE postgres PASSWORD ...`，再原子更新密钥存储；否则 `roles` 会认证失败。

## 迁移、升级与逐步回滚

迁移链：

```text
base -> 0001_database_foundation -> 0002_authentication_security (head)
```

升级前备份数据库并确认 owner URL：

```powershell
Set-Location backend
$env:LEGAL_ASSISTANT_MIGRATION_DATABASE_URL = '<owner-url>'
alembic current
alembic upgrade head
alembic check
```

从 `0002` 回到 `0001`：

```powershell
alembic downgrade 0001_database_foundation
```

这会删除 `login_rate_limits`、移除 refresh 的 CSRF 哈希、恢复旧审计策略，并删除匿名登录失败审计。认证/API 代码与 `0001` 不兼容，必须先停止流量，并部署与 `0001` 匹配的应用版本。

从 `0001` 回到 `base`：

```powershell
alembic downgrade base
```

这会撤销运行角色的直接 ACL，并删除 tenant、用户、会话、消息、refresh 和审计表，是破坏性操作，只能在验证备份和恢复演练后执行。当前 Compose 的 `migrate` 总会升级到 `head`；若要保持回滚状态，必须同时部署匹配的旧应用/迁移命令，不能直接重新启动当前栈。

## 故障恢复

- `roles` 失败：核对现有 volume 的 bootstrap 密码，不要删除 volume 规避认证问题；修复密钥后重新运行 `roles`。
- `migrate` 失败：保留数据库和迁移日志，检查 `alembic current`，从备份恢复或修复迁移；不要让 API 绕过失败的 migration dependency。
- `bootstrap` 失败：确认邮箱格式、管理员密码长度、默认 tenant UUID 和 owner 连接；修正后可安全重跑，已有账户不会被覆盖。
- `api` 失败：先看健康检查和无敏感值日志；数据库恢复后连接池的 `pool_pre_ping` 会丢弃失效连接。
- refresh 复用告警：视为凭据泄露，family 已自动吊销；要求重新登录，并按事件响应流程检查客户端与日志。
- 数据/volume 损坏：停止写流量，从已验证备份恢复到新 volume，先执行迁移/真实 PG 验证，再切换服务；不要对唯一 volume 直接试错。

## 日志与敏感数据

应用、Caddy、Compose 和运维脚本不得记录：

- 邮箱明文或密码；
- access、refresh、CSRF token 或完整 Cookie/Header；
- JWT secret、数据库密码或完整数据库 URL；
- 上传原文、未脱敏消息或其他原始敏感内容。

Caddy 当前关闭站点请求访问日志；全局运行时日志会删除 `Cookie`、`Authorization` 和 `X-CSRF-Token` 请求头，避免反向代理错误日志泄露认证材料。请求方法、路径和状态由 Uvicorn API access log 记录，且不包含请求 Header 或请求体；具体写操作的可追溯性由 API 审计事件、`run_id`（后续阶段）和数据库时间线承担。第八阶段接入支持字段级脱敏的结构化网关日志后，再恢复网关访问日志。

认证失败审计只记录事件类型、固定原因和截断的哈希限流键。允许记录请求方法、路由模板、状态码、持续时间、匿名关联 ID 和不含用户输入的错误类别。smoke 使用随机凭据，并检查 API/Caddy 运行日志没有出现管理员邮箱、密码或实际的 access、refresh、CSRF token 值。

## 当前安全边界

- 当前是单默认 tenant 的管理员引导，不是完整注册、邀请、改密、找回密码或权限管理系统。
- RLS 隔离依赖所有运行访问都经过受控事务 helper；数据库凭据泄露超出该保证。
- Cookie `Secure=false` 仅用于 loopback HTTP，本配置不能直接暴露到公网。
- logout 不提供 access JWT 服务端即时吊销；最大残余窗口由 access token 有效期决定。
- 尚无上传/脱敏管线，因此公共 API 禁止写消息；数据库中“只存 `redacted_content`”不代表系统已经能安全处理原始文件。
- 尚未接入 RAG、模型或 Agent，不应把当前空会话工作台描述为法律分析能力已上线。

## 验收命令

```powershell
# 普通后端合同/单元测试
backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# 一次性真实 PostgreSQL：迁移、RLS、认证、并发限流、会话和回滚
.\scripts\test-db.ps1

# 前端、legacy 和实际 Caddy Cookie 工作流在内的完整验收
.\scripts\check.ps1
```

端到端 smoke 必须证明：随机管理员可登录和读取 `/auth/me`；无 CSRF 写请求返回 `403`；带 CSRF 可新建、列出、重命名、读取空消息；重启 API 后会话仍存在；删除后不再出现；全过程不把 access/refresh token放入脚本变量或日志。
