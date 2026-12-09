"""小缓存的测试：键不撞、过期的算没有、存满了先扔最早那条。"""

import pytest

from app.services import cache


@pytest.fixture(autouse=True)
def clean_cache(monkeypatch):
    """每个用例都从空缓存开始，别互相污染。"""
    monkeypatch.setattr(cache, "MAX_ITEMS", 3)
    monkeypatch.setattr(cache, "TTL_SECONDS", 60.0)
    cache.clear()


def test_key_differs_when_parts_split_differently() -> None:
    """("ab","c") 和 ("a","bc") 不能拼成同一个键，不然会串结果。"""
    assert cache.make_key("ab", "c") != cache.make_key("a", "bc")


def test_put_then_get_roundtrip() -> None:
    """存进去能原样拿出来。"""
    cache.put("k", {"score": 80})
    assert cache.get("k") == {"score": 80}


def test_expired_item_is_gone(monkeypatch) -> None:
    """过期了就当作没存过。"""
    # TTL 给负数，保证存进去就已经过期，不用 sleep 也能稳定复现
    monkeypatch.setattr(cache, "TTL_SECONDS", -1.0)
    cache.put("k", "v")
    assert cache.get("k") is None


def test_full_cache_drops_oldest(monkeypatch) -> None:
    """满了先扔最早进来的，最新的要留着。"""
    for i in range(4):
        cache.put(f"k{i}", i)
    assert cache.get("k0") is None
    assert cache.get("k3") == 3


def test_stats_count_hits_and_misses() -> None:
    """命中统计要能对得上，排查「怎么没走缓存」时靠它。"""
    before = cache.stats()
    cache.put("k", 1)
    cache.get("k")
    cache.get("nope")
    after = cache.stats()
    assert after["hits"] == before["hits"] + 1
    assert after["misses"] == before["misses"] + 1
