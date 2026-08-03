# 轨道 A · 里程碑 4:版本化法律知识库与资料 RAG

> 先读 `docs/tracks/COMMON-PROMPT.md`(共同执行提示词),再读本文件。两者冲突时以共同提示词与 `legal-agent-project.md` 为准。

- **分支**: `feat/m4-legal-corpus-rag`
- **报告**: `docs/tracks/reports/A-m4-rag-report.md`
- **迁移编号**: `0004`(已预留,不可改动编号)

## 任务范围(只做这些)

1. 引入 Qdrant 到 docker-compose(新增服务块,注释 `# --- Milestone 4 ---`);法规库与用户资料用两个不同 Collection。
2. 向量检索: **BGE-M3**(本地模型,CPU 可跑,允许首次下载权重)生成中文语义向量与稀疏向量;RRF 融合 + BGE Reranker 重排。**禁止调用任何云端 API**。
3. 法规库: 重新索引现有 `legal_corpus/` 目录文本(先读 `legal_corpus/README.md`),不导入旧 Qdrant/Chroma 数据。法规记录字段至少:标题、机关、适用地区、生效/失效日期、版本、条号、来源、内容哈希(sha256)。新表在 `backend/app/db/models/corpus.py` 中定义。
4. 资料 RAG: 只有 `status='confirmed'` 的脱敏文档(复用 `backend/app/documents/` 的确认状态)才能写入向量库;写入内容必须是脱敏文本(占位符),禁止明文。
5. 查询强制过滤: 所有检索必须携带 `tenant_id/user_id/session_id`(沿用现有 RLS/事务模式),防跨租户串库;不同用户传相同文件数据仍隔离。
6. 结果溯源: 每条结果含片段 ID、来源、页码或条号、相关度、内容哈希;提供程序校验函数,伪造条号/错误内容哈希能被识别(哈希不符即丢弃/标记)。
7. 失效法条: 按生效/失效日期标记失效,检索时降权或剔除。
8. 管理员接口(需 `is_admin`): `users` 表新增 `is_admin` 布尔列(bootstrap 管理员置 true),随你的 `0004` 迁移。接口:
   - `POST /api/v1/admin/legal-corpus/import`(导入语料)
   - `GET  /api/v1/admin/legal-corpus/versions`(版本列表)
   - `POST /api/v1/sessions/{id}/search`(仅 `is_admin` 可用的诊断检索,返回溯源字段)
   权限模型与现有 auth 一致(读=AccessCookie,写=AccessCookie+CSRF),接口带 docstring 以便 OpenAPI 自动生成。
9. 管理命令: 支持命令行重新索引(如 `python -m app.rag.reindex`)。

## 完成门禁(逐条自检)

- [ ] 能同时检索法规库和当前会话已确认资料
- [ ] 不同用户上传相同文件,检索结果仍隔离
- [ ] 失效法条被标记并降权
- [ ] 每条结果可回查到原始法规版本或资料页码
- [ ] 伪造条号和错误内容哈希能被程序校验识别
- [ ] 迁移 `0004` 可升级、可回滚
- [ ] 日志不含原始敏感信息(只记脱敏文本/哈希/ID)
- [ ] 新增接口均有 OpenAPI 定义

## 禁止

- 不引入任何 LLM(deepseek 等)或外部 API;embedding/rerank 只用本地 BGE 模型
- 不改 `auth/sessions/documents` 现有逻辑(只能 import 复用)
- 不做黑板/状态机/Celery/Redis(M5)、不做 Agent(M6)——那些在别的轨道
- 不碰 docker-compose 中非 M4 的服务块
- 前端无需改动

## 验证

单元 + PostgreSQL 集成测试(集成测试文件记得追加进 `scripts/test-db.ps1` 的 pytest 调用);Qdrant 相关测试可在单元层用内存/临时后端,集成层用 compose 内 qdrant(如不便本地起 qdrant,在报告"遗留问题"里说明并提供可复现命令)。
