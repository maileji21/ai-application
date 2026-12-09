"""模型清单与配置拼装的测试：地址规范化、来源校验、缺参报错。

用户在这里的输入最随意（多斜杠、漏协议、少 /v1），
所以「规整」和「早报错」这两件事必须有测试兜着。
"""

import pytest

from app.llm_catalog import (
    DEFAULT_MODEL,
    PROVIDERS,
    build_config,
    normalize_base_url,
    validate_provider,
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("", ""),
        ("api.example.com", "https://api.example.com/v1"),
        ("https://api.example.com/", "https://api.example.com/v1"),
        ("https://api.example.com/v1/", "https://api.example.com/v1"),
        ("http://127.0.0.1:8001", "http://127.0.0.1:8001/v1"),
        # 自带路径的一律不动，免得把人家正确的地址改坏
        ("https://open.bigmodel.cn/api/paas/v4", "https://open.bigmodel.cn/api/paas/v4"),
    ],
)
def test_normalize_base_url(raw: str, expected: str) -> None:
    assert normalize_base_url(raw) == expected


def test_validate_provider_is_case_insensitive() -> None:
    """前端传大写也能过。"""
    assert validate_provider("ZHIPU") == "zhipu"


def test_validate_provider_rejects_unknown() -> None:
    """不在白名单的来源必须拒掉，不能让它带着任意地址跑。"""
    with pytest.raises(ValueError, match="不支持"):
        validate_provider("some-random-vendor")


def test_build_config_returns_none_without_key() -> None:
    """没填 key 就返回 None，由上层回落到服务端默认模型。"""
    assert build_config("zhipu", "glm-4.7-flash", "", "") is None
    assert build_config(None, None, None, None) is None


def test_build_config_uses_first_preset_model() -> None:
    """只选来源不选模型时，用清单里的第一个，且默认那个必须是免费模型。"""
    cfg = build_config("zhipu", None, "sk-test", "")
    assert cfg is not None
    assert cfg.model == PROVIDERS["zhipu"]["models"][0]
    assert cfg.model == DEFAULT_MODEL


def test_build_config_custom_requires_model_and_base() -> None:
    """custom 来源没有预置值，缺模型名或缺地址都要当场报错。"""
    with pytest.raises(ValueError, match="模型名"):
        build_config("custom", None, "sk-test", "https://api.example.com/v1")
    with pytest.raises(ValueError, match="接口地址"):
        build_config("custom", "gpt-4o-mini", "sk-test", "")


def test_build_config_normalizes_custom_base() -> None:
    """用户少写 /v1 时自动补上。"""
    cfg = build_config("custom", "gpt-4o-mini", "sk-test", "api.example.com")
    assert cfg is not None
    assert cfg.base_url == "https://api.example.com/v1"


def test_default_model_is_free() -> None:
    """守住这条：默认模型必须是免费的，否则会悄悄烧用户额度。"""
    assert DEFAULT_MODEL in {"glm-4.7-flash", "glm-4.5-flash", "glm-4.6v-flash", "glm-4-flash"}
