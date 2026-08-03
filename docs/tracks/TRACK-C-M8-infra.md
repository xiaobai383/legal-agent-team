# 轨道 C · 里程碑 8 基建先行:可观测性与生产部署骨架

> 先读 `docs/tracks/COMMON-PROMPT.md`(共同执行提示词),再读本文件。两者冲突时以共同提示词与 `legal-agent-project.md` 为准。

- **分支**: `feat/m8-observability-infra`
- **报告**: `docs/tracks/reports/C-m8-infra-report.md`
- **迁移编号**: 本块一般不需要业务表;如确需系统配置表,用 `0008`(先确认无人占用,在报告里说明理由)

## 任务范围(只做这些)

你的工作是"基建先行":不依赖 M4/M5/M6 业务代码,让后续里程碑直接受益。

1. 结构化日志: structlog 统一接入 FastAPI;日志统一携带 `trace_id`(请求级 uuid 即可)+ `run_id/task_id` 占位字段(用 contextvars 定义好接口,后续里程碑填充);**禁止记录原始敏感内容**(密码/明文文本/密钥)。
2. Prometheus 指标: `/api/v1/metrics` 端点(prometheus-client),至少请求数、延迟、错误数;docker-compose 新增 `prometheus`、`loki`、`grafana` 服务块(注释 `# --- Milestone 8 ---`),grafana 提供简单看板(JSON 放 `infra/monitoring/dashboards/`)。
3. Caddy 生产版: 自动 HTTPS、安全响应头(X-Content-Type-Options 等)、CORS 限制(仅允许前端域名);不影响现有开发 8080 流程。
4. MinIO 服务: compose 加 `minio` 服务块;M3 已实现 `MinioObjectStore`(Feature Flag 开关 `LEGAL_ASSISTANT_DOCUMENT_STORAGE_BACKEND=minio`),本块负责让 minio 服务可启动并配好桶初始化(minio-init 一次性容器),并验证切换到 minio 后 M3 文档流程仍工作。
5. 备份脚本: `scripts/backup.ps1`——PostgreSQL(pg_dump)、Qdrant(snapshot API)、MinIO(mc mirror)每日备份,加密(AES/gpg)后输出到备份目录;`scripts/restore.ps1`——在空环境恢复;脚本自身有可复现演练(备份产物可校验)。
6. 部署脚本: `scripts/deploy.ps1`——一条命令 docker compose 构建 + 启动 + 健康检查 + 滚动更新;healthcheck 对齐现有 compose。
7. Runbook: `docs/runbooks/` 下四份——部署、备份恢复、故障排查、模型切换(模型切换为 M6 预留章节结构,写明配置入口位置)。
8. 文档: 把本块的用法与验证方式写进 README 对应章节(或新增小节)。

## 完成门禁(逐条自检)

- [ ] API 日志携带 `trace_id` 且无敏感字段(测试断言)
- [ ] `/api/v1/metrics` 可抓取,Prometheus 配置可解析
- [ ] Caddy 生产配置含 HTTPS/安全头/CORS,`caddy validate` 通过
- [ ] 备份 → 清空 → 恢复流程在 compose 环境演练通过(脚本化可复现)
- [ ] 一条命令完成部署与健康检查(脚本可运行,不要求真实服务器)
- [ ] 四份 Runbook 文档齐全
- [ ] `scripts/check.ps1` 全量回归仍绿(未影响 M1-M3)

## 禁止

- 不实现任何业务表/业务接口(文档/检索/编排/Agent 都不是你的范围)
- 不接 LLM、不做前端 UI
- 不碰 compose 中 M1-M5 的服务块(只新增你自己的 4 个服务块)
- 不修改 main

## 验证

单元测试 + `scripts/check.ps1` 全量回归;备份/恢复演练用 compose 内服务进行,把完整命令序列写进报告,保证可复现。
