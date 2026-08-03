# 轨道 B · 里程碑 5:持久化共享黑板与状态机

> 先读 `docs/tracks/COMMON-PROMPT.md`(共同执行提示词),再读本文件。两者冲突时以共同提示词与 `legal-agent-project.md` 为准。

- **分支**: `feat/m5-blackboard-orchestration`
- **报告**: `docs/tracks/reports/B-m5-orchestration-report.md`
- **迁移编号**: `0005`(已预留,不可改动编号)

## 任务范围(只做这些)

1. 引入 Celery + Redis + LangGraph + PostgreSQL Checkpointer 到 docker-compose(新增 `redis`、`worker` 服务块,注释 `# --- Milestone 5 ---`);API 侧用 Celery 发任务,Worker 消费。
2. 新增表(在 `backend/app/db/models/orchestrator.py` 中定义):`runs`、`stages`、`agent_tasks`、`blackboard_entries`、`reviews`、`run_events`,全部带 `tenant_id/user_id` + 强制 RLS(沿用现有事务/RLS 模式)。
   - `blackboard_entries` 字段至少:run_id、stage_id、task_id、namespace、版本、作者、内容哈希、批准状态。
3. 用数据库事务 + 乐观锁(version 字段)替代全局单例和线程锁;同阶段任务只能读取上一阶段"批准"快照;同阶段任务不能读取其他未评判结果。
4. 所有任务必须有幂等键,重复投递不重复写黑板(验收点)。
5. 状态机(写死合法迁移):
   `QUEUED → PLANNING → STAGE_RUNNING → JUDGING → PAUSED/RETRYING → SYNTHESIZING → COMPLETED`
   终态: `AWAITING_USER`、`FAILED`、`CANCELLED`
6. 用固定输入输出的 Fake Planner / Fake Worker / Fake Judge 验证状态机(**禁止接真实 LLM**)。
7. 接口(权限与现有 auth 一致):
   - `GET  /api/v1/runs/{run_id}`(运行详情)
   - `GET  /api/v1/runs/{run_id}/events`(SSE 流式推送阶段与任务状态)
   - `POST /api/v1/runs/{run_id}/cancel`(取消)
   另提供测试/演示用的内部触发(如 `POST /api/v1/runs`),用 dev 环境变量开关,默认关闭(Feature Flag)。
8. 关键保证: 任一评判失败后绝不创建下一阶段任务;API 或 Worker 重启后从 Checkpointer 恢复;Redis 重连不跳过评判屏障。

## 完成门禁(逐条自检)

- [ ] 评判失败后下一阶段任务数为 0
- [ ] API/Worker 重启后可从检查点恢复(测试模拟进程被杀场景)
- [ ] Redis 重连不会跳过评判屏障
- [ ] 幂等键保证重复投递不重复写黑板
- [ ] 两个并发 Run 的黑板/事件/状态互不串线(并发集成测试)
- [ ] SSE 能稳定推送阶段与任务状态
- [ ] 迁移 `0005` 可升级、可回滚
- [ ] 日志不含敏感内容;所有任务日志预留 `trace_id/run_id/task_id` 字段(占位即可,后续里程碑填充)
- [ ] 新增接口有 OpenAPI 定义

## 禁止

- 不接真实 LLM(deepseek 等)——本块全部用 Fake 组件,固定输入输出
- 不做检索/Qdrant/法规库(M4 在别的轨道,不要碰 rag 相关)
- 不改 `auth/sessions/documents` 现有逻辑(只能 import)
- 不碰 compose 中非 M5 的服务块(只新增 `redis`、`worker`)
- 前端无需改动

## 验证

单元 + PostgreSQL 集成测试(集成测试文件记得追加进 `scripts/test-db.ps1` 的 pytest 调用);Celery/Redis 相关测试用 compose 内服务(可仿照 `scripts/test-db.ps1` 的编排方式,或直接用 `redis`/`worker` 服务做集成验证,把可复现命令写进报告)。
