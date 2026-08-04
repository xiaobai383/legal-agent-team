# 轨道 A · M4 版本化法律知识库与资料 RAG 完成报告

## 概览

里程碑 4 落地了纯本地检索栈：Qdrant 双 Collection（法规库 `legal_corpus` + 用户资料 `legal_user_documents`）、BGE-M3 稠密+稀疏向量（RRF 融合 + BGE Reranker 重排）、按 `tenant_id/user_id/session_id` 强过滤的会话内资料检索、程序化溯源校验（sha256 内容哈希 + 条号/标题回查）。所有检索仅限当前会话已确认（`status='confirmed'`）的**脱敏**文档，明文不进入向量库；不调用任何云端 API。

Feature Flag：`LEGAL_ASSISTANT_EMBEDDING_BACKEND` 默认 `bge`（真实 BGE-M3 本地路径，权重首次使用可下载）；`deterministic` 为离线可复现的测试/开发后备（本次全部自动化验证使用该后备，真实 BGE 路径已在本机端到端跑通，见"测试"节）。`LEGAL_ASSISTANT_QDRANT_URL` 默认 `http://localhost:6333`（compose 内 qdrant 发布端口）。

## 接口清单

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| POST | `/api/v1/admin/legal-corpus/import` | is_admin + AccessCookie + CSRF | 导入一部法律文本，解析为按条号的版本化记录并索引（可显式传 `effective_date`/`expiry_date`） |
| GET | `/api/v1/admin/legal-corpus/versions` | is_admin + AccessCookie | 版本列表（标题、版本、生效/失效日期、条数） |
| POST | `/api/v1/sessions/{id}/search` | is_admin + AccessCookie + CSRF | 诊断检索：法规库 + 当前会话已确认资料，返回溯源字段（片段 ID、来源、条号/页码、相关度、内容哈希、verified、expired） |

三个接口均有 docstring，OpenAPI 自动生成并已由 `main.py` 的 auth 契约钩子补齐 security 声明；`users.is_admin` 由数据库读取（不信任可能过期的 JWT）。

## 迁移

- 编号与文件：`0004_legal_corpus_rag`（`backend/migrations/versions/0004_legal_corpus_rag.py`），`down_revision=0003_document_processing`。
- 内容：`users.is_admin` 列（默认 false）+ `legal_corpus_records` 表（标题/机关/适用地区/生效/失效日期/版本/条号/来源/内容/内容哈希 sha256，tenant+user 复合外键、唯一约束、RLS）。
- RLS：`legal_corpus_records` FORCE RLS，读策略 `USING (true)`（共享法规库，任意认证租户可读），写策略 `tenant_id/user_id = current_setting`（仅导入者身份可写）。
- 升级验证：`alembic upgrade head`（0001→0005 全链，含 B 窗口的 0005）成功；集成测试 `test_0004_migration_upgrades_and_downgrades` 断言升级后表+列+RLS 存在。
- 回滚验证：`alembic downgrade 0003_document_processing` 后表与列消失，再升级可重建（测试内断言 + 手工交互验证均通过）。
- 注：迁移链当前线性 0003→0004(本窗口)→0005(B 窗口)，`alembic check` 因 B 窗口 0005 与其模型不完全一致而报 diff（检测到 `runs`/`run_events` 等 B 的表），非本窗口迁移问题。

## 测试

- 单元（`backend\tests\test_rag_*.py`，6 个文件 37 用例，含 parser/encoder/fusion/provenance/vectorstore/chunking）：
  - 命令：`backend\.venv\Scripts\python.exe -m pytest backend\tests -q`
  - 结果（本分支）：`151 passed, 39 skipped`；其中 2 个失败为 B 窗口 `test_orchestrator_contract.py`（其 orchestrator router 尚未合并进本分支的 `main.py`，属并行窗口合并前状态，非本窗口缺陷）。
- 真实 PostgreSQL + Qdrant 集成（`backend\tests\test_rag_api_integration.py`，9 用例，已追加进 `scripts/test-db.ps1` 的 pytest 调用）：
  - 命令：`.\scripts\test-db.ps1`
  - 结果：`38 passed`（database/auth/session/document/rag 全部集成测试全绿，33s）。
  - 关键用例：
    - `test_identical_files_from_two_users_stay_isolated`：两用户上传同一文件并确认，管理员检索自己会话仅返回自己的 chunk（来源 document_id 断言），无跨用户泄漏。
    - `test_search_marks_expired_laws_and_downweights_them`：过期法条 `expired=true` 且 relevance ≤ 现行法条。
    - `test_search_detects_tampered_content_hash`：篡改 Qdrant payload 哈希后所有命中 `verified=false` 且 reason 含 hash。
    - `test_session_search_rejects_foreign_session`：管理员检索他人会话 → 404。
    - `test_0004_migration_upgrades_and_downgrades`：升级/降级/再降级逐级断言。
- 真实 BGE 端到端（本机，非 CI）：BGE-M3（ModelScope 权重，本地 CPU）→ reindex 劳动合同法 3 条 → 检索"劳动合同 解除 终止"，`第二条`（合同订立/解除/终止条款）以 score=4.39 排第一，`verified=True`；BGE reranker 相关文本 2.69 vs 无关 -8.92。全程无云 API。
- 说明：`deterministic` 后端用于自动化测试以保证离线可复现；`bge` 后端为生产默认。

## 门禁对照

| 门禁 | 状态 | 证据 |
|---|---|---|
| 能同时检索法规库和当前会话已确认资料 | ✅ | `test_admin_imports_corpus_lists_versions_and_searches`（corpus + user_document 命中）；BGE 端到端 |
| 不同用户上传相同文件，检索结果仍隔离 | ✅ | `test_identical_files_from_two_users_stay_isolated`；单测 `test_document_search_is_isolated_by_tenant_user_session` / `test_document_search_cross_session_is_isolated` |
| 失效法条被标记并降权 | ✅ | `test_search_marks_expired_laws_and_downweights_them`（降权 0.3 倍） |
| 每条结果可回查到原始法规版本或资料页码 | ✅ | 返回 `source`（标题+版本）/`page_or_article`/`content_hash`，corpus 可经 `record_id` 回查 `legal_corpus_records` |
| 伪造条号和错误内容哈希能被程序校验识别 | ✅ | `test_search_detects_tampered_content_hash`；单测 `test_verify_corpus_chunk_rejects_*`（条号/哈希/缺失记录） |
| 迁移 0004 可升级、可回滚 | ✅ | `test_0004_migration_upgrades_and_downgrades` + 手工 alembic 验证 |
| 日志不含原始敏感信息 | ✅ | 仅记 ID/哈希/脱敏文本；reindex CLI 只打印文件数与条数 |
| 新增接口均有 OpenAPI 定义 | ✅ | `test_openapi_documents_rag_endpoints_and_security`（路径 + security 声明断言） |

## 遗留问题与风险

1. **并行窗口合并期依赖**：本分支全量单测中 B 窗口的 2 个 orchestrator 契约测试失败（其 router 尚未进入本分支 `main.py`）；`alembic check` 的 diff 来自 B 窗口 0005 与其模型不一致。两者均非本窗口代码问题，主脑合并 m4/m5/m8 后需复跑确认。
2. **共享工作树被并行窗口交叉提交**：C 窗口提交（`bfea2de`，feat/m8）曾把工作树中的共享文件（main.py/pyproject/locks/compose/test-db.ps1 的 M4 部分）一并带入其分支；本分支已重放全部 M4 共享文件改动，合并时共享文件以增量合并为准，无内容冲突预期。
3. **BGE 权重获取**：HuggingFace 直连与 hf-mirror 在本机不可用（超时），改用 ModelScope 快照并在本地将 `tokenizer_class` 修正为 `XLMRobertaTokenizerFast`（transformers 5.x 慢分词器兼容问题）；同时本地 venv 将 transformers 固定为 4.56.2 以满足 FlagEmbedding。FlagEmbedding/torch/transformers 未进入 production lock（`rag` extra 保留，镜像保持精简）；API 容器内若启用 bge 后端需先安装 rag extra——部署步骤已写入报告与 pyproject 注释。
4. **qdrant 版本**：qdrant-client 1.18.0 对 qdrant-server 1.13.5 有兼容性警告（功能正常）；Docker Hub 暂不可达未升级 server 镜像，后续可将 server 镜像对齐到 v1.18.x。
5. **法规元数据启发式**：旧语料文件无显式机关/生效日期，机关由修正记录正则推断、生效日期=最近修正日、适用地区=全国；如需精确元数据需人工校对（导入 API 支持显式传入日期覆盖）。
6. **未做**：资料侧"会话内全部已确认文档"在搜索时惰性索引（幂等，按内容哈希去重），未接文档确认事件的即时索引钩子（不修改 M3 现有逻辑的前提下）；管理员只能检索自己的会话（跨用户诊断需另行授权方案，避免破坏 RLS 边界）。

## 复现命令

```powershell
# 1) 启动完整栈（含 qdrant）
#    .\scripts\dev.ps1  或  docker compose up -d --build

# 2) 后端单元测试（含 M4 单元测试，离线可跑）
backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# 3) 真实 PostgreSQL + Qdrant 集成测试（需 Docker Desktop）
.\scripts\test-db.ps1

# 4) 命令行重新索引语料（deterministic 后端，离线可跑）
$env:LEGAL_ASSISTANT_DATABASE_URL="postgresql+psycopg://legal_app:<pwd>@127.0.0.1:5432/legal_assistant"
$env:LEGAL_ASSISTANT_QDRANT_URL="http://127.0.0.1:6333"
$env:LEGAL_ASSISTANT_EMBEDDING_BACKEND="deterministic"
$env:PYTHONPATH="backend"
backend\.venv\Scripts\python.exe -m app.rag.reindex
# 真实 BGE：先安装 rag extra（CPU torch），并把 embedding_model_name / reranker_model_name 指向本地权重目录

# 5) 迁移验证
$env:LEGAL_ASSISTANT_MIGRATION_DATABASE_URL="postgresql+psycopg://legal_owner:<pwd>@127.0.0.1:5432/legal_assistant"
(Set-Location backend; alembic upgrade head; alembic downgrade 0003_document_processing; alembic upgrade head)

# 6) 全量回归
.\scripts\check.ps1
```
