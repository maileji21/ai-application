"""模型调用层的判定和报错翻译测试。

换模型的时候最容易在这两块埋隐性 bug：关思考误伤付费模型、限流文案翻错，
这两种用户都能直接感觉到。
"""

import pytest

from app.llm_catalog import LLMConfig
from app.services import llm
from app.services.llm import _friendly_error, _is_free_model, _thinking_disabled


def cfg(model: str, provider: str = "zhipu", key: str = "test") -> LLMConfig:
    return LLMConfig(provider=provider, model=model, api_key=key)


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("glm-4.7-flash", True),
        ("glm-4.5-flash", True),
        ("glm-4.6v-flash", True),
        ("glm-4-flash", True),
        ("glm-4.6", False),          # 付费且是推理模型：不能替用户关思考
        ("glm-5.3-flash", False),
        ("glm-5.3-flashx", False),
    ],
)
def test_free_model_detection(model: str, expected: bool) -> None:
    """免费模型只认白名单，不能靠前缀猜。"""
    assert _is_free_model(cfg(model)) is expected


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("glm-4.7-flash", True),
        ("glm-4.5-flash", True),
        ("glm-4.6v-flash", True),
        ("glm-4-flash", False),      # 免费但不带推理，不需要这个参数
        ("glm-4.6", False),          # 付费推理模型保留思考能力
        ("glm-5.3-flashx", False),
    ],
)
def test_thinking_disabled_scope(model: str, expected: bool) -> None:
    """关思考只对免费推理模型生效，别把付费模型也一起关掉。"""
    assert _thinking_disabled(cfg(model)) is expected


def test_thinking_disabled_only_for_zhipu() -> None:
    """别的厂商没有这个参数，不能乱加。"""
    assert _thinking_disabled(cfg("glm-4.7-flash", provider="custom")) is False


@pytest.mark.parametrize(
    ("raw", "must_contain"),
    [
        ("Error code: 401 - invalid api key", "Key"),
        ("Error code: 403 - permission denied", "权限"),
        ("Error code: 404 - model not found", "模型名"),
        ("Error code: 429 - rate limit", "限流"),
        ('{"code":"1305","message":"该模型当前访问量过大"}', "忙"),
        ("Error code: 400 - invalid_request_error", "400"),
    ],
)
def test_friendly_error_maps_vendor_messages(raw: str, must_contain: str) -> None:
    """厂商英文报错要翻成人话，并且保留原文便于排查。"""
    text = _friendly_error(raw)
    assert must_contain in text
    assert raw in text          # 原始信息要附在后面，不然没法排查


def test_client_reused_for_same_config(monkeypatch) -> None:
    """同一套配置要复用客户端，别每次都重新握手 TLS。"""
    built = []
    monkeypatch.setattr(llm, "_CLIENTS", {})
    monkeypatch.setattr(llm, "_build_client", lambda c: built.append(c) or object())

    first = llm._make_client(cfg("glm-4.7-flash"))
    second = llm._make_client(cfg("glm-4.7-flash"))

    assert first is second
    assert len(built) == 1


def test_client_not_reused_across_keys(monkeypatch) -> None:
    """换了 key 就是另一个客户端，不能拿别人的连接池。"""
    built = []
    monkeypatch.setattr(llm, "_CLIENTS", {})
    monkeypatch.setattr(llm, "_build_client", lambda c: built.append(c) or object())

    a = llm._make_client(cfg("glm-4.7-flash", key="k1"))
    b = llm._make_client(cfg("glm-4.7-flash", key="k2"))

    assert a is not b
    assert len(built) == 2
