@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 环境不存在，或存在但被上次中断装坏了 —— 都走一次 uv sync 修好
if not exist ".venv\Scripts\python.exe" goto INSTALL

.venv\Scripts\python.exe -c "import fastapi, uvicorn, numpy, chromadb" >nul 2>&1
if not errorlevel 1 goto RUN

echo [检查] 依赖不完整（可能上次安装被中断），正在修复...
echo.

:INSTALL
echo [1/2] 正在创建环境并安装依赖（首次可能几分钟，别关窗口）...
uv sync
if errorlevel 1 (
    echo.
    echo 安装失败：请先装 uv（https://docs.astral.sh/uv/），或检查网络
    pause
    exit /b 1
)
echo.

:RUN
echo [2/2] 启动服务...
.venv\Scripts\python.exe run_server.py
pause
