@echo off
chcp 65001 >nul
title ⚖️ AI Legal Agent Team - 法律智能体团队

echo ============================================
echo  ⚖️ AI Legal Agent Team - 法律智能体团队
echo ============================================
echo.
echo 请选择启动模式：
echo.
echo  [1] DeepSeek 版（推荐 — 国内速度快，性价比高）
echo  [2] 本地 Ollama 版（全离线，无需 API Key）
echo  [3] 退出
echo.

set /p choice=请输入数字 (1-3):

if "%choice%"=="1" (
    echo.
    echo 正在启动 DeepSeek 版...
    echo 请确保已配置 .env 文件中的 API Key
    echo.
    streamlit run legal_agent_team.py
    goto end
)

if "%choice%"=="2" (
    echo.
    echo 正在启动本地版...
    echo 请确保 Ollama 和 Qdrant 已运行
    echo.
    streamlit run local_legal_agent.py
    goto end
)

:end
pause
