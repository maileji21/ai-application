"""匹配规则的纯函数测试：档位映射、证据核对。

这两块最容易改坏了还没人发现：分数怎么解释、依据算不算数，全指望它们。
调 prompt 的时候别让它们跟着漂。
"""

import pytest

from app.routers.match import _band, _decision, _is_verified, _normalize


@pytest.mark.parametrize(
    ("score", "band"),
    [
        (100, "85-100"),
        (85, "85-100"),
        (84, "65-84"),
        (65, "65-84"),
        (64, "40-64"),
        (40, "40-64"),
        (39, "0-39"),
        (0, "0-39"),
    ],
)
def test_band_boundaries(score: int, band: str) -> None:
    """档位边界必须精确：84 和 85 是两个档。"""
    assert _band(score) == band


@pytest.mark.parametrize(
    ("score", "decision"),
    [
        (100, "推荐投递"),
        (65, "推荐投递"),
        (64, "可以试试"),
        (40, "可以试试"),
        (39, "不建议"),
    ],
)
def test_decision_boundaries(score: int, decision: str) -> None:
    """决策只在 65 / 40 两个点翻转。"""
    assert _decision(score) == decision


def test_normalize_strips_space_and_punctuation() -> None:
    """原文常带换行、全角空格和句号，归一化后应该一模一样。"""
    raw = " 编程语言：Python。\n"
    assert _normalize(raw) == "编程语言：Python"
    assert _normalize("a  b\tc") == "abc"


def test_normalize_keeps_inner_colon() -> None:
    """只剥首尾标点，句子中间的冒号不能被吃掉。"""
    assert _normalize("熟悉 MySQL 或 PostgreSQL，了解向量库") == (
        "熟悉MySQL或PostgreSQL，了解向量库"
    )


def test_verified_when_only_whitespace_differs() -> None:
    """模型摘录多一个空格/换行，不该被判成编造。"""
    source = "技能：Python、pandas、Flask、FastAPI"
    assert _is_verified("Python、pandas、 Flask", source) is True


def test_verified_rejects_rephrased_text() -> None:
    """改写过就找不到逐字依据，必须判 False。这是整个项目的防线，不能松。"""
    source = "熟悉 FastAPI，了解 RAG 知识库"
    assert _is_verified("掌握 FastAPI 并做过 RAG 项目", source) is False


def test_verified_rejects_empty_input() -> None:
    """空摘录、空原文都算核对不通过，不能因为“没内容”就放行。"""
    assert _is_verified("", "随便一段原文") is False
    assert _is_verified("随便一段", "") is False
