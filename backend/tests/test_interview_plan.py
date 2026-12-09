"""考察点计划的纯函数测试：规范化、覆盖标记。

这块决定「每道题考的是哪个点」和「报告里的覆盖统计准不准」。
模型给的 focus_id 靠不住，所以代码里的兜底必须测到。
"""

from app.services.interview import _normalize_plan, mark_focus


def _items(*points: str) -> list[dict]:
    """快速造一组考察点，都是未问状态。"""
    return [
        {"id": i, "point": p, "source": "jd", "asked_no": None}
        for i, p in enumerate(points, start=1)
    ]


def test_normalize_truncates_to_total() -> None:
    """多给的必须截断，题目数量由 total 说了算。"""
    raw = [{"point": f"点{i}", "source": "jd"} for i in range(1, 9)]
    items = _normalize_plan(raw, 5)
    assert len(items) == 5
    assert [it["id"] for it in items] == [1, 2, 3, 4, 5]


def test_normalize_dedupes_and_skips_empty() -> None:
    """重复的和空串要丢掉，否则会出现两道一模一样的题。"""
    raw = [
        {"point": "A", "source": "jd"},
        {"point": "A", "source": "resume"},
        {"point": "   "},
        "B",
    ]
    items = _normalize_plan(raw, 5)
    assert [it["point"] for it in items] == ["A", "B"]


def test_normalize_falls_back_when_model_returns_nothing() -> None:
    """模型给了非列表或空列表时，至少留一条兜底点，不能让后续流程崩。"""
    for raw in ([], None, "bad", {"point": "not a list"}):
        items = _normalize_plan(raw, 5)
        assert len(items) == 1
        assert items[0]["id"] == 1
        assert items[0]["asked_no"] is None


def test_normalize_unknown_source_becomes_resume() -> None:
    """source 只允许 jd / resume，脏值统一归到 resume，前端标签才不会显示乱码。"""
    items = _normalize_plan([{"point": "X", "source": "whatever"}], 5)
    assert items[0]["source"] == "resume"


def test_mark_focus_uses_suggested_id() -> None:
    """模型指定了没问过的 3，就该记在 3 上。"""
    session = {"plan": {"items": _items("点1", "点2", "点3"), "current": 1}}
    mark_focus(session, 3, 2)
    assert session["plan"]["items"][2]["asked_no"] == 2
    assert session["plan"]["current"] == 3


def test_mark_focus_falls_back_when_id_already_asked() -> None:
    """模型给了已问过的编号：不能覆盖旧记录，要退到第一个没问的点。"""
    session = {"plan": {"items": _items("点1", "点2", "点3"), "current": 1}}
    session["plan"]["items"][0]["asked_no"] = 1

    mark_focus(session, 1, 2)

    assert session["plan"]["items"][0]["asked_no"] == 1  # 原来的记录不动
    assert session["plan"]["items"][1]["asked_no"] == 2  # 落到点2
    assert session["plan"]["current"] == 2


def test_mark_focus_falls_back_when_id_not_exist() -> None:
    """模型瞎编一个 99，也应回落到第一个没问的点。"""
    session = {"plan": {"items": _items("点1", "点2"), "current": 0}}
    mark_focus(session, 99, 1)
    assert session["plan"]["items"][0]["asked_no"] == 1


def test_mark_focus_marks_wrapup_when_all_covered() -> None:
    """考察点全问完了，这题是收尾题，current 归 0，不再新增覆盖。"""
    session = {"plan": {"items": _items("点1"), "current": 1}}
    session["plan"]["items"][0]["asked_no"] = 1

    mark_focus(session, 0, 2)

    assert session["plan"]["current"] == 0
    assert session["plan"]["items"][0]["asked_no"] == 1
