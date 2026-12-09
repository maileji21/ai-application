"""项目配置。key 从环境变量读，模型名写死在这。

默认用智谱的 glm-4.7-flash，免费，不烧额度。这模型会先「想」再答，
调用层已经把 thinking 关了，不关的话一次匹配要等一分多钟。
换模型改下面 LLM_MODEL 就行。
"""
import os
from pathlib import Path


def _load_dotenv(path: Path) -> None:
    """读 .env 里的 KEY=VALUE，塞进环境变量。

    只认最简单的写法，不想为了这点事多装一个 python-dotenv。
    用 setdefault：系统里已经有的环境变量优先，临时改 key 调试不会被文件盖掉。
    """
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip().strip("'\""))


# .env 放 backend 下，跟 pyproject.toml 一起
_load_dotenv(Path(__file__).resolve().parent.parent / ".env")

LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = "glm-4.7-flash"  # 想换模型改这行

# 录音转文字用的，0.06 元/分钟，和上面的模型共用一个 key
ASR_MODEL = "glm-asr-2512"
