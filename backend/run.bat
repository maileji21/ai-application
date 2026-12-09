@echo off
chcp 65001 >nul
cd /d "%~dp0"

rem 环境不存在，或存在但被上次中断装坏了 —— 都走一次 uv sync 修好
if not exist ".venv\Scripts\python.exe" goto INSTALL

rem 只查模块在不在，不真的导入：真 import chromadb 要一秒多，双击后白等
rem 列的是各功能离不开的包，缺哪个都说明上次装到一半断了
.venv\Scripts\python.exe -c "import importlib.util as u,sys; sys.exit(0 if all(u.find_spec(m) for m in ('fastapi','uvicorn','pydantic','zai','chromadb','fitz','docx','edge_tts')) else 1)" >nul 2>&1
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
