"""进程内的小缓存，给重复请求兜底。

不引 Redis，就是一个带过期时间和容量上限的字典：单机单人用，
命中一次省二三十秒的模型调用，代价只有几百 KB 内存。

只在当前进程有效，重启就没了，也不跨 worker。真要多进程部署得换正经缓存。
"""

from __future__ import annotations

import hashlib
import threading
import time
from typing import Any

# 最多存多少条，每条活多久
MAX_ITEMS = 32
TTL_SECONDS = 3600.0

_items: dict[str, tuple[float, Any]] = {}
_lock = threading.Lock()
_hits = 0
_misses = 0


def make_key(*parts: Any) -> str:
    """把几个值拼成缓存键。

    分隔符用 \\x00，不然 "ab" + "c" 和 "a" + "bc" 会拼成同一个键。
    """
    digest = hashlib.sha256()
    for part in parts:
        digest.update(str(part).encode("utf-8"))
        digest.update(b"\x00")
    return digest.hexdigest()


def get(key: str) -> Any | None:
    """取缓存，过期的当作没有。"""
    global _hits, _misses
    with _lock:
        item = _items.get(key)
        if item is None:
            _misses += 1
            return None
        expire_at, value = item
        if expire_at < time.monotonic():
            _items.pop(key, None)
            _misses += 1
            return None
        _hits += 1
        return value


def put(key: str, value: Any) -> None:
    """存一条，顺手清掉过期的；满了就扔最早进来那个。"""
    with _lock:
        now = time.monotonic()
        for stale in [k for k, (exp, _) in _items.items() if exp < now]:
            _items.pop(stale, None)
        if len(_items) >= MAX_ITEMS and key not in _items:
            _items.pop(next(iter(_items)))
        _items[key] = (now + TTL_SECONDS, value)


def clear() -> None:
    """清空。测试用，岗位库重建之后也该清一次。"""
    with _lock:
        _items.clear()


def stats() -> dict:
    """命中情况，排查「为什么没走缓存」时有用。"""
    with _lock:
        return {"items": len(_items), "hits": _hits, "misses": _misses}
