"""手动启动后端。PyCharm 里右键运行就行，等价于这条命令：

    python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

起来之后打开 http://127.0.0.1:8000 ，接口文档在 /docs 。
"""

from __future__ import annotations

import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import uvicorn

HOST = "127.0.0.1"
PORT = 8000
# 改代码自动重启。开了之后 uvicorn 会再起一个子进程，停止时要点两次红色方块
RELOAD = True

# PyCharm 右键运行时工作目录不一定是 backend，所以把脚本目录塞进 sys.path，
# 这样 app 包在哪个目录下都导得进来
BACKEND_DIR = Path(__file__).resolve().parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def port_in_use(host: str, port: int) -> bool:
    """连一下试试，连得上就说明端口已经被占了。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.3)  # 别在这儿卡住，连不上就算了
        # connect_ex 返回 0 表示连上了，非 0 是各种连不上的情况
        return sock.connect_ex((host, port)) == 0


def open_browser_when_ready(timeout: float = 60.0) -> None:
    """等端口真能连上了再开浏览器，最多等 timeout 秒。

    以前写的是固定 sleep 1.5 秒，太天真了：光 import chromadb 就要 1 秒多，
    开了 reload 还要多起一个子进程，浏览器基本都先到，看到的是连接被拒绝，刷新才好。
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if port_in_use(HOST, PORT):
            webbrowser.open(f"http://{HOST}:{PORT}")
            return
        time.sleep(0.2)


if __name__ == "__main__":
    if port_in_use(HOST, PORT):
        print(f"[启动失败] 端口 {PORT} 已被占用。")
        print("大概率是上一次的服务还在跑：关掉那个运行窗口，或把本文件里的 PORT 改成 8001。")
        raise SystemExit(1)

    print(f"服务启动中…  页面 http://{HOST}:{PORT}   接口文档 http://{HOST}:{PORT}/docs")
    print("停止服务：点 PyCharm 控制台的红色停止按钮（或按 Ctrl+C）")
    threading.Thread(target=open_browser_when_ready, daemon=True).start()
    uvicorn.run("app.main:app", host=HOST, port=PORT, reload=RELOAD)
