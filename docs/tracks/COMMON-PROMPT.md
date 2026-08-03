# 并行轨道 · 共同执行提示词(所有窗口必读)

> 你是「法律智能助手」项目并行开发轨道的执行者。开工前**必须读完**本文件与你的轨道任务文件,并遵守其中全部约束。本文件对所有窗口通用;每个窗口独有的任务在 `docs/tracks/TRACK-*.md` 中。

## 1. 你的轨道(三选一,看主脑分配)

| 窗口 | 轨道任务文件 | 分支 | 完成后报告 |
|---|---|---|---|
| A | `docs/tracks/TRACK-A-M4-rag.md` | `feat/m4-legal-corpus-rag` | `docs/tracks/reports/A-m4-rag-report.md` |
| B | `docs/tracks/TRACK-B-M5-orchestration.md` | `feat/m5-blackboard-orchestration` | `docs/tracks/reports/B-m5-orchestration-report.md` |
| C | `docs/tracks/TRACK-C-M8-infra.md` | `feat/m8-observability-infra` | `docs/tracks/reports/C-m8-infra-report.md` |

## 2. 开工前必读(按顺序)

1. `legal-agent-project.md` — 项目规则、当前状态、迁移编号分配、硬性规则(违反即返工)
2. `README.md` — 项目结构与验证方式
3. `docs/milestones/01-baseline.md`、`docs/milestones/02-database-foundation.md` — 既有架构约定
4. 你自己的轨道任务文件(上面表格中的路径)

## 3. 基线与环境

- 仓库: `D:\法律智能agent`,远程 `https://github.com/xiaobai383/legal-agent-team.git`
- 基线: **`main` 分支最新提交(含 M1-M3 与并行准备提交)**。开工第一步:
  ```powershell
  git fetch origin
  git checkout main
  git pull origin main
  git checkout -b <你的分支名>   # 见上面表格
  ```
- 后端虚拟环境: `backend\.venv`(依赖已按 lock 安装);新增依赖时按 `legal-agent-project.md` 第 8 条更新 lock。

## 4. 开发流程(TDD,强制)

1. 为每个功能先写**失败测试**(红),记录失败输出
2. 实现到测试通过(绿)
3. 只允许在绿色状态下重构
4. 完成前必须跑全量验证(见下),以 pytest 输出作为完成证据

## 5. 验证命令(全部必须执行并记录)

```powershell
# 1) 后端单元测试(全量)
backend\.venv\Scripts\python.exe -m pytest backend\tests -q

# 2) 真实 PostgreSQL 集成测试(需 Docker Desktop 运行中)
.\scripts\test-db.ps1

# 3) 全量回归(单测 + 集成 + 前端构建 + smoke)
.\scripts\check.ps1
```

集成测试注意:`scripts/test-db.ps1` 末尾的 pytest 调用按文件列出;你新增的 `test_*_api_integration.py` 文件**必须追加**到该调用中(若你的轨道涉及新集成测试)。

## 6. 提交规范

- 只提交到自己的分支,绝不操作 `main` 或其他分支
- 中文 Conventional Commits: `feat: 描述` / `fix: 描述` / `docs: 描述` / `chore: 描述`
- 提交前自查: `git status` 中只应出现你自己的文件;不得把个人文件、`qdrant_data/`、`.mimocode/`、venv、密钥等提交入库
- 每个里程碑完成时一个主要 commit 即可,过程 commit 按需

## 7. 完成标准(全部满足才算完成)

- [ ] 轨道任务文件中的完成门禁逐条通过
- [ ] 单元测试、集成测试全绿,无"后续再补"的跳过项(需要环境变量的跳过要写明原因)
- [ ] 迁移可升级(`alembic upgrade head`)、可回滚(`alembic downgrade -1`)并已验证
- [ ] 日志无原始敏感信息;新增接口有 OpenAPI 定义;查询带租户/用户过滤
- [ ] 未破坏其他轨道模块(只新增自己的,不修改别人的)

## 8. 输出报告(必须)

完成后,在你的分支上**自建报告文件**(路径见第 1 节表格,目录 `docs/tracks/reports/` 已存在),内容模板:

````markdown
# <轨道名> 完成报告

## 概览
(2-3 句总结;Feature Flag 开关状态)

## 接口清单
| 方法 | 路径 | 权限 | 说明 |

## 迁移
- 编号与文件: 000X_xxx
- 升级验证: (命令 + 结果)
- 回滚验证: (命令 + 结果)

## 测试
- 命令: ...
- 结果: X passed / Y failed / Z skipped(附跳过原因)
- 关键用例: (集成/并发/隔离场景用例名 + 结果)

## 门禁对照
| 门禁 | 状态 | 证据 |
|---|---|---|

## 遗留问题与风险
(未做、做了一半、与规则冲突点——如实写,主脑据此决定是否放行)

## 复现命令
(从零复现: 启动、迁移、验证的完整命令序列)
````

然后:

```powershell
git add -A
git commit -m "feat: <轨道>完成并附完成报告"
git push -u origin <你的分支名>
```

推送完成后告知主脑(用户),由主脑审查、验收、合并。

## 9. 禁止事项(红线)

- 不接真实 LLM(deepseek 等)或外部云 API——M6 之前一律 Mock;BGE 本地模型除外(见轨道文件)
- 不实现自己轨道之外的内容(如 A 不做编排、B 不做检索、C 不做业务表)
- 不修改 `legal-agent-project.md` 与别人的轨道文件;发现冲突记录到报告的"遗留问题"
- 不删除、不覆盖任何已有测试或代码(只能 import 复用)
