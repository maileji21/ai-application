"""后台跑的匹配任务。

问题：页面一跳转，浏览器就把请求掐了，模型调用也跟着断，用户回来啥都没有。
所以把调用放进独立线程，请求只当观察者：页面走了任务照跑，回来接着看进度。

同一份输入只会有一个任务，重复提交直接挂到原来那个，不会重复烧额度。
结果算完顺手写进缓存，任务过期清掉之后，再请求就是缓存命中。
"""

from __future__ import annotations

import threading
import time
from typing import Any

from app.services import cache
from app.services.llm import LLMError, stream_chat
from app.services.match import (
    MATCH_JSON_EXAMPLE,
    MATCH_TASK,
    build_content,
    cap_direction_score,
)
from app.services.streaming import count_items

# 同时最多留几个任务、一个任务留多久（秒）
MAX_JOBS = 16
JOB_TTL = 900.0


class MatchJob:
    """一次匹配的完整状态，可以同时被好几个请求看着。"""

    def __init__(self, key: str, resume: str, jd_text: str, cfg: Any, model_name: str) -> None:
        self.key = key
        self.resume = resume
        self.jd_text = jd_text
        self.model_name = model_name
        self.started = time.monotonic()
        self.items = 0
        self.done = False
        self.error: str | None = None
        self.result: dict | None = None

        self._cfg = cfg
        self._chunks: list[str] = []
        self._cond = threading.Condition()

    def run(self) -> None:
        """在后台线程里把模型跑完。谁来观察都不影响它。"""
        try:
            stream = stream_chat(
                MATCH_TASK, build_content(self.resume, self.jd_text), MATCH_JSON_EXAMPLE, self._cfg
            )
            for kind, payload in stream:
                if kind == "delta":
                    with self._cond:
                        self._chunks.append(payload)
                        self.items = count_items("".join(self._chunks))
                        self._cond.notify_all()
                elif isinstance(payload, dict) and "raw" not in payload:
                    self.result = cap_direction_score(payload)
        except LLMError as exc:
            with self._cond:
                self.error = str(exc)
        except Exception as exc:  # noqa: BLE001  后台线程里出错没人接，必须自己兜住
            with self._cond:
                self.error = f"匹配失败：{type(exc).__name__}"
        finally:
            with self._cond:
                self.done = True
                self._cond.notify_all()
            self._cfg = None   # key 只在跑的时候用，跑完就别攥着了
            if self.result is not None:
                cache.put(self.key, self.result)

    def snapshot(self) -> dict:
        """给观察者看的一眼状态。"""
        with self._cond:
            return {
                "items": self.items,
                "done": self.done,
                "error": self.error,
                "result": self.result,
                "elapsed_ms": int((time.monotonic() - self.started) * 1000),
            }

    def wait_done(self, timeout: float | None = None) -> bool:
        """等任务结束。超时返回 False，任务本身还在跑。"""
        with self._cond:
            return self._cond.wait_for(lambda: self.done, timeout=timeout)

    def wait_change(self, seen_items: int, timeout: float = 8.0) -> None:
        """等进度变化或者任务结束，最多等 timeout 秒。"""
        with self._cond:
            self._cond.wait_for(lambda: self.items > seen_items or self.done, timeout=timeout)


# 任务表：键是缓存键，值是正在跑或刚跑完的任务
_jobs: dict[str, MatchJob] = {}
_lock = threading.Lock()


def _prune(now: float) -> None:
    """清掉过期任务，顺便保证总数不超标。"""
    for key in [k for k, job in _jobs.items() if now - job.started > JOB_TTL]:
        _jobs.pop(key, None)
    if len(_jobs) > MAX_JOBS:
        oldest = sorted(_jobs.items(), key=lambda kv: kv[1].started)
        for key, _ in oldest[: len(_jobs) - MAX_JOBS]:
            _jobs.pop(key, None)


def get_or_start(resume: str, jd_text: str, cfg: Any, model_name: str) -> MatchJob:
    """同一个输入只跑一次；已经有任务在跑，就把那个还给调用方。"""
    key = cache.make_key("match", model_name, resume, jd_text)
    with _lock:
        _prune(time.monotonic())
        job = _jobs.get(key)
        if job is not None:
            snap = job.snapshot()
            if snap["done"] and snap["result"] is None:
                # 上次是失败的（报错或者没解析出来），重来一次，别让用户卡在错误上
                job = None
        if job is None:
            job = MatchJob(key, resume, jd_text, cfg, model_name)
            _jobs[key] = job
            # daemon 线程：进程退出时不拦着，任务没跑完也认了
            threading.Thread(target=job.run, name="match-job", daemon=True).start()
        return job


def find(key: str) -> MatchJob | None:
    """按缓存键找还活着的任务，测试和排查用。"""
    with _lock:
        return _jobs.get(key)
