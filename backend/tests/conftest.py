"""pytest 全局准备：让测试无论从哪个目录启动都能 `import app`。

pytest 会把 rootdir 放进 sys.path 的行为依赖目录里有没有 __init__.py，
显式加一次更稳，也顺便兼容 PyCharm 的“在 tests 目录上右键运行”。
"""

import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))
