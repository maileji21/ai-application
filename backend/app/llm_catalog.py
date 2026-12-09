"""可选模型清单。纯数据加校验，不干别的。

前端拿这张表渲染下拉框，后端拿它做白名单。除了智谱，其它厂商都是 OpenAI 兼容协议，
区别只在 base_url。
"""

from dataclasses import dataclass, field
from urllib.parse import urlsplit

PROVIDERS = {
    "zhipu": {
        "label": "智谱 GLM",
        "base_url": "https://open.bigmodel.cn/api/paas/v4",
        "models": [
            "glm-4.7-flash",      # 默认：免费文本模型，带推理，慢但不要钱
            "glm-4.5-flash",      # 免费备选
            "glm-4-flash",        # 免费、更老、不带推理
            "glm-4.6v-flash",     # 免费视觉模型，纯文本任务也能用
            "glm-5.3-flash",      # 以下都消耗付费额度
            "glm-5.3-flashx",
            "glm-5.3",
            "glm-5.2",
            "glm-4.6",
        ],
        "allow_custom_base": False,
        "note": "默认提供，不用填 key；名字会变，可点「拉取列表」问平台",
    },
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "models": ["deepseek-flash", "deepseek-v4-pro"],
        "allow_custom_base": False,
        "note": "接口白名单只有这两个名字，写错会报 400",
    },
    "moonshot": {
        "label": "月之暗面 Kimi",
        "base_url": "https://api.moonshot.cn/v1",
        "models": ["kimi-k3.1-pro", "kimi-k3.1-pro-highspeed", "kimi-k3"],
        "allow_custom_base": False,
        "note": "moonshot-v1 系列已全部下线，只能用 k3 系列",
    },
    "dashscope": {
        "label": "阿里通义",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "models": ["qwen-max", "qwen-plus", "qwen-turbo", "qwen-long"],
        "allow_custom_base": False,
        "note": "qwen-max/plus/turbo 是长期别名，一般指向最新版；报错就选「自定义模型名」填新版名字",
    },
    "custom": {
        "label": "其他 OpenAI 兼容接口",
        "base_url": "",
        "models": [],
        "allow_custom_base": True,
        "note": "自建服务或其它厂商，自己填接口地址和模型名",
    },
}

DEFAULT_PROVIDER = "zhipu"
DEFAULT_MODEL = "glm-4.7-flash"


@dataclass(frozen=True)
class LLMConfig:
    provider: str
    model: str
    api_key: str = field(repr=False)   # repr=False：print 这个对象时不会带出 key
    base_url: str = ""


def validate_provider(provider: str) -> str:
    """来源得是白名单里的，不是就报错。返回去掉空格、转小写之后的名字。"""
    key = (provider or "").strip().lower()
    if key not in PROVIDERS:
        raise ValueError(f"不支持的模型来源：{provider}")
    return key


def normalize_base_url(raw: str) -> str:
    """把用户填的接口地址整成能直接用的样子。

    常见的三种写法，统一成最后一种：
        api.example.com             → https://api.example.com/v1
        https://api.example.com/    → https://api.example.com/v1
        https://api.example.com/v1/ → https://api.example.com/v1

    只有完全没写路径的才补 /v1。人家填了 /api/paas/v4 这种自带路径的，
    一个字都别动，不然后面调用全 404。空字符串还是给空字符串。
    """
    url = (raw or "").strip()
    if not url:
        return ""
    if not url.lower().startswith(("http://", "https://")):
        url = "https://" + url
    url = url.rstrip("/")
    if not urlsplit(url).path:
        url += "/v1"
    return url


def build_config_for_probe(
    provider: str,
    api_key: str,
    base_url: str,
) -> LLMConfig:
    """拼一份只用来「问平台有哪些模型」的配置。

    跟 build_config 不一样的地方：这会儿本来就没有模型名，所以跳过模型名校验，
    只验来源和地址。
    """
    prov = validate_provider(provider)
    key = (api_key or "").strip()
    if not key:
        raise ValueError("先填 API Key 才能拉取模型列表")

    raw_base = (base_url or "").strip() or PROVIDERS[prov]["base_url"]
    if not raw_base:
        raise ValueError("这个来源要填接口地址，例如 https://your-api.com/v1")

    return LLMConfig(
        provider=prov,
        model="",
        api_key=key,
        base_url=normalize_base_url(raw_base),
    )


def build_config(
    provider: str | None,
    model: str | None,
    api_key: str | None,
    base_url: str | None,
) -> LLMConfig | None:
    """把请求里带的模型字段拼成配置，匹配和面试两个路由共用。

    没填 key 就返回 None，上层自己回落到服务端默认模型。
    缺地址、缺模型名这种明显的错，在这儿就报出来，别拖到调模型的时候才炸。
    """
    key = (api_key or "").strip()
    if not key:
        return None

    prov = validate_provider(provider or DEFAULT_PROVIDER)
    item = PROVIDERS[prov]

    mdl = (model or "").strip()
    if not mdl:
        presets = item["models"]
        if not presets:
            # custom 来源没有预置模型名，必须让用户自己填
            raise ValueError("这个来源要自己填模型名，例如 gpt-4o-mini")
        mdl = presets[0]

    raw_base = (base_url or "").strip() or item["base_url"]
    if not raw_base:
        raise ValueError("这个来源要填接口地址，例如 https://your-api.com/v1")

    return LLMConfig(
        provider=prov,
        model=mdl,
        api_key=key,
        base_url=normalize_base_url(raw_base),
    )
