# 里程碑 1：项目基线

## 范围

本里程碑只建立 FastAPI、Vue、Pinia、SSE、Docker Compose 和 Caddy 基线，不包含登录、数据库、资料处理或 Agent。

## 迁移决策

- `D:\法律智能agent` 是唯一主仓库。
- `E:\个人 AI 工作流助手` 仅作为迁移参考，不与新仓库双向同步。
- 旧 `legal_agent_team/` 不接入新的应用入口。
- 不迁移 Gradio、Streamlit、文件监听、定时任务、批处理和桌面通知。

## 验收命令

```powershell
.\scripts\check.ps1
```

该命令包含 Compose 配置校验、镜像构建、临时端口启动、经 Caddy 请求首页与系统接口，以及自动清理。

依赖变更后使用以下命令重新生成 Python 锁文件：

```powershell
uv pip compile backend\pyproject.toml --python-version 3.12 --universal --generate-hashes --output-file backend\requirements.lock
uv pip compile backend\pyproject.toml --extra dev --python-version 3.12 --universal --generate-hashes --output-file backend\requirements-dev.lock
```

开发锁文件包含 Agno，仅用于运行旧 `legal_agent_team/` 的真实回归测试；生产锁文件和新 API 运行时不包含 Agno。

## 回滚

本里程碑只增加新目录和根级基础配置。回滚时撤销里程碑提交即可；旧版 `legal_agent_team/` 未修改，可以继续按原方式运行。

## 日志

- API 和 Caddy 当前将启动、访问与错误日志写入容器标准输出，可用 `docker compose logs api web` 查看。
- 本里程碑不记录请求正文、Cookie、上传资料或环境变量值。
- 结构化追踪、日志聚合和长期留存将在生产可观测性里程碑启用。

## 下一里程碑前置条件

- 后端测试、前端测试和前端生产构建全部通过。
- npm 完整审计为 0 个漏洞。
- Compose 配置可解析，API 和 Web 镜像可构建。
- 自动 smoke 能启动 Compose，并经 Caddy 验证首页、健康、版本和 OpenAPI。
- 健康检查返回服务版本和依赖状态。
- Python 依赖锁文件、npm lockfile 和基础镜像 digest 均已版本化。
