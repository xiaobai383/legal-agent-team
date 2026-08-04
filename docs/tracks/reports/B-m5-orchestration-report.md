# 轨道 B · 里程碑 5:持久化共享黑板与状态机 — 完成报告

## 概览

完成 Celery + Redis + LangGraph(PostgreSQL Checkpointer)的编排底座:6 张持久化业务表(runs/stages/agent_tasks/blackboard_entries/reviews/run_events)全部带 tenant/user + FORCE RLS,数据库事务 + 乐观锁 version 字段替代全局单例与线程锁;评审屏障为结构性保证(下一阶段任务只在"评审通过"后创建);Fake Planner/Worker/Judge/Synthesizer 固定输入输出,全程零真实 LLM。新增 3 个公开接口 + 1 个 Feature Flag 触发接口(`LEGAL_ASSISTANT_ORCHESTRATION_ENABLED`,默认关闭)。

## 接口清单

| 方法 | 路径 | 权限 | 说明 |
|---|---|---|---|
| GET | `/api/v1/runs/{run_id}` | AccessCookie | 运行详情(含 stages/tasks/reviews) |
| GET | `/api/v1/runs/{run_id}/events` | AccessCookie | SSE 流式推送阶段/任务状态,`?after=` 断点续传,终态发 `run.terminal` 后关闭 |
| POST | `/api/v1/runs/{run_id}/cancel` | AccessCookie + CSRF | 取消运行(非终态可取消,重取消 409) |
| POST | `/api/v1/runs` | AccessCookie + CSRF + **Feature Flag** | 测试/演示触发;`LEGAL_ASSISTANT_ORCHESTRATION_ENABLED=false` 时 403 |

## 迁移

- 编号与文件:`0005_orchestration_blackboard`(`down_revision = 0004_legal_corpus_rag`,链 0003→0004→0005,与 M4 窗口 A 的迁移衔接)
- 内容:6 张业务表 + RLS 策略/强制 + legal_app DML 授权;LangGraph PostgresSaver 基建表(checkpoint_migrations/checkpoints/checkpoint_blobs/checkpoint_writes,含内部迁移标记 v=0..9)与 legal_app 授权
- 升级验证:`alembic upgrade head` — 通过(集成测试 `test_migration_0005_upgrade_and_downgrade` 断言 10 张表存在)
- 回滚验证:`alembic downgrade 0003_document_processing` — 通过(表全部消失);`alembic check` — "No new upgrade operations detected"(env.py 新增 include_object 排除 checkpoint 基建表,基建表不属于 SQLAlchemy 应用模型)
- 注意:运行时**不调用** `PostgresSaver.setup()`——legal_app 无 schema CREATE 权限(PG16 对 IF NOT EXISTS 仍检查该权限),表由迁移保证存在

## 测试

- 命令:
  - `backend\.venv\Scripts\python.exe -m pytest backend\tests -q` → **140 passed / 60 skipped**(跳过项=PG/Redis 集成测试,需 test-db.ps1 环境变量)
  - `.\scripts\test-db.ps1` → **50 passed**(真实 PostgreSQL;含迁移/RLS/认证/文档/M4 RAG/M5 全部集成)
  - `.\scripts\test-orchestrator.ps1`(**新增**)→ **4 passed**(真实 Redis + 真实 Celery worker 子进程)
- 关键用例(门禁对照见下):
  - 评审拒绝 → `AWAITING_USER`,worker 任务数=1(屏障),后续阶段 pending 且零任务
  - 评审异常 → `RETRYING`,下一阶段任务数=0
  - 重复投递 3 次 → 黑板条目恒为 3,planner 任务恒为 1(幂等键 + 条件领取)
  - worker 失败 → RETRYING;第二次调用(全新 graph/engine 模拟进程重启)从 Checkpointer 恢复完成,`plan.completed` 事件数=1
  - Redis `FLUSHDB`(模拟 broker 数据丢失)后重投递 → 完成且评审全通过、无重复写入
  - worker 进程 kill + 重启 → 恢复完成,无重计划、无重复黑板写
  - 双 run 并发(ThreadPoolExecutor)→ 各自 3 条条目/事件互不串线,命名空间互斥
  - SSE 全事件流 + `after=` 回放 + 终态关闭
  - 跨租户访问 → 404(cancel/详情/events 均隔离)
  - 乐观锁:stale version UPDATE rowcount=0;并发双 cancel 恰一胜出

## 门禁对照

| 门禁 | 状态 | 证据 |
|---|---|---|
| 评判失败后下一阶段任务数为 0 | ✅ | `test_judgment_rejection_never_creates_next_stage_tasks` / `test_judge_failure_marks_run_retrying_without_next_stage` |
| API/Worker 重启后可从检查点恢复 | ✅ | `test_worker_failure_retries_and_resumes_via_checkpoint`(PG)+ `test_worker_restart_resumes_run_from_checkpoint`(真 worker kill/restart) |
| Redis 重连不跳过评判屏障 | ✅ | `test_redis_flush_reconnect_keeps_judgment_barrier`(FLUSHDB 模拟断连;恢复后评审 3/3 通过、无跳级) |
| 幂等键保证重复投递不重复写黑板 | ✅ | `test_duplicate_delivery_writes_blackboard_once`(eager)+ `test_duplicate_delivery_executes_once`(真 Redis,确定性 task_id 去重 + DB 幂等) |
| 两个并发 Run 互不串线 | ✅ | `test_two_concurrent_runs_stay_isolated` |
| SSE 稳定推送阶段与任务状态 | ✅ | `test_sse_streams_stage_and_task_status_until_terminal` / `test_sse_after_supports_replay_from_sequence` |
| 迁移 0005 可升级、可回滚 | ✅ | `test_migration_0005_upgrade_and_downgrade` + `alembic check` |
| 日志无敏感内容;预留 trace_id/run_id/task_id | ✅ | run_events payload 仅含 id/stage_index/error_class;worker 日志经 `app/orchestrator/logcontext.py` 的 `OrchestrationLogFilter` 统一附加三字段(占位 `-`) |
| 新增接口有 OpenAPI 定义 | ✅ | 全部路由带 docstring/response_model;OpenAPI security 契约经 `test_orchestrator_routes_exist_in_openapi_with_auth_contract` 断言 |

## 遗留问题与风险

1. **共享工作区被并行窗口覆盖(重要,主脑需知)**:
   - 工作区 `D:\法律智能agent` 被 A(M4)/C(M8)窗口同时修改。`backend/app/main.py`、`docker-compose.yml`、`docker-compose.test.yml`、`scripts/test-db.ps1`、`backend/pyproject.toml`、`backend/app/db/models/__init__.py` 均被其他窗口重写过、我的改动被多次清掉后又重新加入。**提交前请复查各窗口分支合并顺序与冲突**。
   - 我的分支依赖 A 的迁移文件 `0004_legal_corpus_rag.py`(0005 链在其后),因此本提交**包含 A 的 0004 迁移文件**(否则 main 上 0005 无法升级)。若 A 后续自行提交,内容相同则合并无冲突。
   - A 的 `test_rag_api_integration.py::test_0004_migration_upgrades_and_downgrades` 断言有误:`downgrade to 0004` 后断言 corpus 表已删除(实际 alembic 语义是"回到 0004 状态",corpus 表仍在)。该失败在共享树上出现,未改动 A 的文件(规则禁止),建议主脑转告窗口 A 修正(将断言改为 downgrade 到 `0003_document_processing` 或检查 0005 回滚后的状态)。
2. worker 使用 `--pool=solo`(Windows/开发环境兼容);生产多进程并发由后续里程碑(M6+)评估。
3. `POST /api/v1/runs` 未接会话(session_id 仅透传存储),会话联动属 M6。
4. SSE 断线靠 ASGI 取消生成器回收(已移除会阻塞的 `is_disconnected()` 轮询),长连接心跳未做,后续里程碑可加。
5. 事件 payload 只记错误类别(error_class),不记异常消息,避免敏感信息泄漏;异常详情排查依赖后续观测里程碑。
6. `docker-compose.yml` 的 api 服务块新增了两行 M5 环境变量(broker URL + Feature Flag)——按"只新增不修改"精神的最小侵入,主脑验收时留意。

## 复现命令

```powershell
# 1) 后端单元测试(含 M5 契约/状态机/黑板/API 契约)
backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# 2) 真实 PostgreSQL 集成(迁移/RLS/生命周期/屏障/幂等/并发/SSE/乐观锁)
.\scripts\test-db.ps1

# 3) 真实 Redis + 真实 Celery worker(端到端投递/重复投递去重/Redis 断连屏障/worker 重启恢复)
.\scripts\test-orchestrator.ps1

# 4) 迁移专项验证
$env:LEGAL_ASSISTANT_MIGRATION_DATABASE_URL = '<legal_owner URL>'
backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini downgrade 0003_document_processing
backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini upgrade head
backend\.venv\Scripts\python.exe -m alembic -c backend\alembic.ini check

# 5) compose 全栈(可选,含 redis/worker 服务)
docker compose config   # 校验 M5 服务块
docker compose up -d    # 默认不含 production profile;orchestration 开关默认关闭
```

报告完成时间:2026-08-03(工作区与 A/C 窗口共享,期间多次被覆盖重加,最终状态以本次提交为准)。
