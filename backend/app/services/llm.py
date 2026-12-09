"""调模型的统一入口。

外面不用管是哪家厂商、哪个模型、谁的 key，这里统一收口。
厂商之间的差别全在 _make_client 里，加一家就多一个分支，别处不用动。
"""

from __future__ import annotations

import json
import random
import re
import threading
import time
from typing import Any

from app.config import LLM_API_KEY, LLM_MODEL
from app.llm_catalog import DEFAULT_MODEL, DEFAULT_PROVIDER, PROVIDERS, LLMConfig

# 限流的常见字样，命中才退避重试，其余错误直接抛
_RATE_HINTS = ("429", "1302", "速率限制", "rate limit", "too many requests", "频率")

# 一次请求最多等多久。给 120 秒是因为岗位推荐实测要 60 秒上下，
# 网络一抖就超时，最早写的 90 秒太紧了
REQUEST_TIMEOUT = 120

# 问平台模型列表不用等那么久，拿不到就尽快回落
MODELS_LIST_TIMEOUT = 30

# 部分厂商不认 response_format=json_object，命中后去掉重试一次
_JSON_MODE_HINTS = ("response_format", "json_object", "unsupported", "not support")

# key 的常见形态：OpenAI 系 sk-xxx、智谱系 32 位 hex 点 16 位
_KEY_PATTERNS = (
    re.compile(r"sk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"\b[0-9a-f]{32}\.[A-Za-z0-9]{16}\b"),
)


class LLMError(RuntimeError):
    """模型调用出错。message 打过码，前后端都能直接用。"""


def default_config() -> LLMConfig:
    """服务端默认配置：环境变量里的 key，加上 config.py 里写的模型。"""
    provider = DEFAULT_PROVIDER
    return LLMConfig(
        provider=provider,
        model=LLM_MODEL or DEFAULT_MODEL,
        api_key=LLM_API_KEY,
        base_url=PROVIDERS[provider]["base_url"],
    )


def resolve(cfg: LLMConfig | None) -> LLMConfig:
    """这次到底用谁的配置。

    用户填了 key 就用他的，没填才用服务端默认。顺带保证不会「填个假 key 还烧平台额度」。
    """
    if cfg is not None and (cfg.api_key or "").strip():
        return cfg
    return default_config()


def _clean_error(msg: str, secret: str | None = None) -> str:
    """报错信息里可能带着明文 key，打过码才能往外给。

    secret 传的是这次实际用的 key，按原文整段替换，防止格式特殊的 key 漏网。
    """
    if secret:
        msg = msg.replace(secret, "****")
        if len(secret) >= 12:
            # 有的服务会把 key 截短了回显，前缀也一起抹掉
            msg = msg.replace(secret[:12], "****")
    for pattern in _KEY_PATTERNS:
        msg = pattern.sub("****", msg)
    return msg[:300]


# 常见失败原因 → 一句能直接给用户看的话。顺序有讲究：越具体的放越前面
_ERROR_HINTS: tuple[tuple[tuple[str, ...], str], ...] = (
    (("401", "unauthorized", "invalid api key", "authentication", "invalid_api_key"),
     "API Key 不对或已失效（401），重新复制一遍再试"),
    (("403", "forbidden", "permission"),
     "这个 Key 没有该模型的权限（403），换模型或换 Key"),
    (("404", "not found", "not_found", "does not exist", "no such model"),
     "模型名或接口地址不存在（404），检查模型名拼写、地址是否要带 /v1"),
    (("timeout", "timed out", "timedout"),
     "请求超时，检查网络，或接口地址是否能访问"),
    (("getaddrinfo", "name or service not known", "connection error", "connection refused",
      "failed to establish", "connect timeout", "network"),
     "连不上这个接口地址，检查地址拼写和网络"),
    (("ssl", "certificate"),
     "证书校验失败：自建服务如果是 http，地址要写成 http:// 开头"),
    (("502", "503", "504", "bad gateway", "service unavailable"),
     "接口返回 502/503/504，地址可能不通或被系统代理拦下：本地服务先确认端口起没起，内网地址可能需要绕过代理"),
    (("1305", "访问量过大", "当前访问量"),
     "模型太忙了（免费模型高峰期常见），稍后再试，或在「模型设置」里换 glm-4.5-flash / glm-4-flash"),
    (("429", "rate limit", "too many requests", "速率限制", "频率"),
     "调用太频繁被限流，等一会儿再试，或把批量间隔拉长"),
    (("insufficient", "quota", "balance", "余额", "欠费"),
     "账户额度不足，去控制台确认余额"),
    (("400", "invalid_request", "bad request"),
     "请求被拒绝（400），多半是模型名不在该平台的白名单里，或某个参数不被支持；看括号里服务端列的可用模型名"),
)


def _friendly_error(msg: str) -> str:
    """把厂商的英文报错翻成一句人话，后面挂上原始信息方便排查。"""
    text = msg.lower()
    for hints, tip in _ERROR_HINTS:
        if any(hint in text for hint in hints):
            return f"{tip}（原始信息：{msg}）"
    return msg


def _build_client(cfg: LLMConfig) -> Any:
    """真去造一个客户端。除了智谱，其它都走 OpenAI 兼容协议。

    两边都写死 max_retries=0：重试统一归 _call_model 管，SDK 自己再重试一层的话，
    一次调用会打出去好几个请求，本来就限流，越重试越容易被封。
    timeout 也显式给，自建服务卡住的时候不至于一直占着线程。
    """
    if cfg.provider == "zhipu":
        from zai import ZhipuAiClient  # 这个导入要 0.2 秒，用到才付

        # 智谱默认指向 open.bigmodel.cn；用户填了别的地址（中转/代理）就按他的来
        kwargs: dict[str, Any] = {
            "api_key": cfg.api_key,
            "max_retries": 0,
            "timeout": REQUEST_TIMEOUT,
        }
        custom_base = (cfg.base_url or "").strip().rstrip("/")
        if custom_base and custom_base != PROVIDERS["zhipu"]["base_url"]:
            kwargs["base_url"] = custom_base
        return ZhipuAiClient(**kwargs)

    if not (cfg.base_url or "").strip():
        raise LLMError("这个模型来源需要填写接口地址（base_url）")

    from openai import OpenAI  # 用到才导入，没装也不影响默认那条链路

    return OpenAI(
        api_key=cfg.api_key,
        base_url=cfg.base_url,
        max_retries=0,
        timeout=REQUEST_TIMEOUT,
    )


# 客户端缓存：键是「来源 + 地址 + key」，最多留 8 个
_CLIENTS: dict[tuple[str, str, str], Any] = {}
_CLIENT_LIMIT = 8
_CLIENT_LOCK = threading.Lock()


def _make_client(cfg: LLMConfig) -> Any:
    """拿这个配置对应的客户端，有就复用。

    每次新建都等于重新握一次 TLS，白扔几十到几百毫秒；批量评测时这些开销会攒起来。
    key 也算进缓存键里，换了 key 就是另一个客户端。
    """
    key = (cfg.provider, (cfg.base_url or "").rstrip("/"), cfg.api_key)
    with _CLIENT_LOCK:
        client = _CLIENTS.get(key)
        if client is None:
            client = _build_client(cfg)
            if len(_CLIENTS) >= _CLIENT_LIMIT:
                _CLIENTS.pop(next(iter(_CLIENTS)))  # 满了就扔最早那个
            _CLIENTS[key] = client
        return client


# 智谱的免费模型跟一大堆人共用池子，动不动就 1305，所以重试次数给得比付费模型多。
# 只列真免费的，别把 glm-4.6 这种付费推理模型也算进来
FREE_MODELS = frozenset({
    "glm-4.7-flash",
    "glm-4.5-flash",
    "glm-4.6v-flash",
    "glm-4-flash",
})

# 免费模型里带推理的那几个：默认先想后答，慢得肉眼可见，得关掉
_REASONING_FREE_MODELS = frozenset({"glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash"})


def _is_free_model(cfg: LLMConfig) -> bool:
    """是不是智谱的免费模型，用来决定重试几次。"""
    return cfg.provider == "zhipu" and cfg.model in FREE_MODELS


def _thinking_disabled(cfg: LLMConfig) -> bool:
    """这个模型要不要在请求里显式关掉思考。

    只对免费的推理模型下手。它们默认先吐一大段 reasoning_content 再给答案，
    可这儿要的只是一个 JSON：同一条匹配实测开思考 70 秒、关掉 20 秒，JSON 完整度没差。
    付费的 glm-4.6 / glm-5.3 系列不碰：人家花钱选高档模型，多半就是要它的推理，
    替他把思考关了等于偷偷降智。
    """
    return cfg.provider == "zhipu" and cfg.model in _REASONING_FREE_MODELS


def _create(client: Any, cfg: LLMConfig, messages: list[dict], json_mode: bool) -> Any:
    """发一次请求，顺手处理各家的不兼容。

    分两层退：先带「关思考」发，网关不认这个参数就退回普通请求；
    普通请求再不认 response_format，就把 json 模式去掉再发一次。
    分开写是为了出错的时候一眼看出是哪一层不认。
    """
    kwargs: dict[str, Any] = {"model": cfg.model, "messages": messages}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    if _thinking_disabled(cfg):
        try:
            return client.chat.completions.create(
                **kwargs, extra_body={"thinking": {"type": "disabled"}}
            )
        except Exception as exc:
            text = str(exc).lower()
            # 只有「不认这个参数」才降级，限流、超时这种得原样抛给上层去重试
            if "thinking" not in text and "extra_body" not in text:
                raise

    try:
        return client.chat.completions.create(**kwargs)
    except Exception as exc:
        if json_mode and any(hint in str(exc).lower() for hint in _JSON_MODE_HINTS):
            kwargs.pop("response_format", None)
            return client.chat.completions.create(**kwargs)
        raise


def _call_model(cfg: LLMConfig, messages: list[dict], json_mode: bool = True) -> str:
    """调模型，拿回原始文本。限流自动退避，其它错误转成打过码的 LLMError。"""
    client = _make_client(cfg)
    # 免费模型是共享池，中午和晚上经常 1305「访问量过大」，
    # 多给几次机会、退避封顶，比直接报错实用。付费模型不用这么磨。
    delay = 2.0
    max_attempts = 6 if _is_free_model(cfg) else 4
    for attempt in range(1, max_attempts + 1):
        try:
            resp = _create(client, cfg, messages, json_mode)
            return resp.choices[0].message.content or ""
        except LLMError:
            raise
        except Exception as exc:  # noqa: BLE001  SDK 可能抛任何异常，这里必须兜底
            text = str(exc).lower()
            is_rate = any(hint in text for hint in _RATE_HINTS)
            if not is_rate or attempt == max_attempts:
                raise LLMError(_friendly_error(_clean_error(str(exc), cfg.api_key))) from None
            wait = min(delay * (2 ** (attempt - 1)), 12) + random.uniform(0, 2)
            print(f"[限流] 第 {attempt} 次触发，{wait:.0f}s 后重试…")
            time.sleep(wait)
    raise LLMError("模型调用重试耗尽")


def _build_prompt(task: str, content: str, json_example: str) -> str:
    """拼调模型的 prompt。非流式和流式共用同一份，别让两边描述跑偏。"""
    return f"""
                 任务：{task}
                 只返回一个 JSON 对象，不要解释、不要代码块、不要 markdown。
                 JSON 结构：{json_example}
                 输入内容：{content}
              """


def _repair_json(
    cfg: LLMConfig, messages: list[dict], raw: str, exc: json.JSONDecodeError
) -> dict:
    """把模型自己的输出连同报错位置贴回去，让它改一遍。

    再失败就返回 {"raw": 原文}，让上层决定怎么兜。
    """
    messages = [
        *messages,
        {"role": "assistant", "content": raw},
        {
            "role": "user",
            "content": (
                f"上面的输出不是合法JSON，解析错误：{exc.msg}，"
                f"出错位置在第 {exc.pos} 个字符附近。只返回修正后的完整JSON，不要任何解释。"
            ),
        },
    ]
    fixed = _call_model(cfg, messages)
    try:
        return json.loads(fixed)
    except json.JSONDecodeError:
        return {"raw": fixed}


def _delta_text(chunk: Any) -> str:
    """从一个流式分块里取出文本增量。空块（只有 usage 那种）返回空串。"""
    choices = getattr(chunk, "choices", None)
    if not choices:
        return ""
    delta = getattr(choices[0], "delta", None)
    return getattr(delta, "content", None) or ""


def _stream_raw(cfg: LLMConfig, messages: list[dict], json_mode: bool = True):
    """流式调模型，一块一块往外吐文本。

    第一块吐出来之前，出错还能重试、还能降级参数；等已经开始吐了再出错就没法回头，
    只能往上抛（前端看到半截，会提示重试）。
    """
    client = _make_client(cfg)
    kwargs: dict[str, Any] = {"model": cfg.model, "messages": messages, "stream": True}
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    extra_body: dict[str, Any] | None = (
        {"thinking": {"type": "disabled"}} if _thinking_disabled(cfg) else None
    )

    delay = 2.0
    max_attempts = 6 if _is_free_model(cfg) else 4
    attempt = 0
    produced = False
    while attempt < max_attempts:
        attempt += 1
        try:
            call_kwargs = dict(kwargs)
            if extra_body:
                call_kwargs["extra_body"] = extra_body
            stream = client.chat.completions.create(**call_kwargs)
            for chunk in stream:
                text = _delta_text(chunk)
                if text:
                    produced = True
                    yield text
            return
        except Exception as exc:  # noqa: BLE001  SDK 可能抛任何异常，这里必须兜底
            message = str(exc).lower()
            if produced:
                raise LLMError(_friendly_error(_clean_error(str(exc), cfg.api_key))) from None
            # 网关不认 thinking 参数：去掉再来一次，不算重试次数
            if extra_body and ("thinking" in message or "extra_body" in message):
                extra_body = None
                attempt -= 1
                continue
            # 不认 response_format：去掉 json 模式
            if kwargs.get("response_format") and any(h in message for h in _JSON_MODE_HINTS):
                kwargs.pop("response_format", None)
                attempt -= 1
                continue
            if any(h in message for h in _RATE_HINTS) and attempt < max_attempts:
                wait = min(delay * (2 ** (attempt - 1)), 12) + random.uniform(0, 2)
                print(f"[限流] 第 {attempt} 次触发，{wait:.0f}s 后重试…")
                time.sleep(wait)
                continue
            raise LLMError(_friendly_error(_clean_error(str(exc), cfg.api_key))) from None
    raise LLMError("模型调用重试耗尽")


def stream_chat(
    task: str,
    content: str,
    json_example: str,
    cfg: LLMConfig | None = None,
):
    """跟 structured_chat 一样要一份 JSON，只是边生成边吐。

    产出两种事件：
        ("delta", "文本片段")  模型吐一块就发一块
        ("done", {解析好的 dict})  最后一次性给出

    解析失败时会让模型改一遍（这一步不流式），跟非流式那条路保持一致。
    """
    active = resolve(cfg)
    messages = [{"role": "user", "content": _build_prompt(task, content, json_example)}]

    chunks: list[str] = []
    for text in _stream_raw(active, messages):
        chunks.append(text)
        yield "delta", text

    raw = "".join(chunks)
    try:
        yield "done", json.loads(raw)
    except json.JSONDecodeError as exc:
        yield "done", _repair_json(active, messages, raw, exc)


def structured_chat(
    task: str,
    content: str,
    json_example: str,
    cfg: LLMConfig | None = None,
) -> dict:
    """让模型吐一个 JSON 对象出来。

    json_example 是格式示例，必须是个对象，不能是数组。
    模型不听话、解析失败的话，把它的输出连同报错位置一起贴回去让它改一遍；
    还不行就返回 {"raw": 原文}，让上层自己决定怎么兜。
    """
    active = resolve(cfg)
    messages = [{"role": "user", "content": _build_prompt(task, content, json_example)}]
    text = _call_model(active, messages)

    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        return _repair_json(active, messages, text, exc)


def test_connection(cfg: LLMConfig) -> dict:
    """用最小的请求试一下配置通不通，前端那个「测试连接」按钮就是它。"""
    try:
        text = _call_model(
            cfg,
            [{"role": "user", "content": "只回复两个字：可用"}],
            json_mode=False,  # 只测连通性，不要求 JSON
        )
        return {"ok": True, "message": "连接成功", "reply": (text or "").strip()[:20]}
    except LLMError as exc:
        return {"ok": False, "message": str(exc)}
    except Exception as exc:  # noqa: BLE001  兜底：出什么意外都不能把 key 带出去
        return {"ok": False, "message": _friendly_error(_clean_error(str(exc), cfg.api_key))}


def list_models(cfg: LLMConfig) -> dict:
    """问平台「你现在能调哪些模型」。

    走各家都有的 GET /v1/models。没用 SDK：智谱的客户端没封这个方法，
    但接口本身是标准的，那就直接发 HTTP，各家一视同仁。
    """
    import httpx

    url = (cfg.base_url or "").rstrip("/") + "/models"
    try:
        resp = httpx.get(
            url,
            headers={"Authorization": f"Bearer {cfg.api_key}"},
            timeout=MODELS_LIST_TIMEOUT,
        )
    except Exception as exc:  # noqa: BLE001  网络层什么都可能抛
        return {"ok": False, "models": [], "message": _friendly_error(_clean_error(str(exc), cfg.api_key))}

    if resp.status_code == 404:
        return {
            "ok": False, "models": [],
            "message": "这个平台没有开放的模型列表接口，请用「自定义模型名」自己填",
        }
    if resp.status_code != 200:
        raw = _clean_error(f"{resp.status_code} {resp.text[:200]}", cfg.api_key)
        return {"ok": False, "models": [], "message": _friendly_error(raw)}

    try:
        items = (resp.json() or {}).get("data") or []
    except Exception:  # noqa: BLE001  返回的不是 JSON，八成是地址指错了
        return {"ok": False, "models": [], "message": "平台返回的不是 JSON，检查接口地址是否正确"}

    names = sorted({
        str(i.get("id") or "").strip()
        for i in items
        if isinstance(i, dict)
    } - {""})
    if not names:
        return {"ok": False, "models": [], "message": "平台返回了空列表，请用「自定义模型名」自己填"}
    return {"ok": True, "models": names, "message": f"拉到 {len(names)} 个可用模型"}


if __name__ == "__main__":
    print("默认配置：", default_config())
    print("结构化输出：", structured_chat(
        task="提取技能",
        content="我会 Python 和 pandas",
        json_example='{"skills": ["字符串"]}',
    ))
    print("测试默认：", test_connection(default_config()))
    print("测试假 key：", test_connection(
        LLMConfig(
            provider="openai",
            model="deepseek-chat",
            api_key="sk-thisisafakekey123456",
            base_url="https://api.deepseek.com/v1",
        )
    ))
