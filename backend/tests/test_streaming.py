"""流式输出相关的测试：SSE 帧、半截 JSON 取字段、后台任务与观察者。

真调模型太慢也太贵，这里把 stream_chat 换成假的，只验我们自己那层逻辑。
"""

import json
import threading

from app.routers import interview as interview_router
from app.routers import match as match_router
from app.services import cache, jobs
from app.services.llm import LLMError
from app.services.streaming import count_items, partial_field, sse


def _payload(frame: str) -> dict:
    """从一帧 SSE 里把 data 抠出来。"""
    return json.loads(frame.split("data: ", 1)[1].strip())


def test_sse_frame_format() -> None:
    """帧格式要能被标准 SSE 解析：event 一行、data 一行、空行结尾。"""
    frame = sse("delta", {"text": "你好"})
    assert frame.startswith("event: delta\ndata: ")
    assert frame.endswith("\n\n")
    assert _payload(frame)["text"] == "你好"


def test_partial_field_returns_growing_prefix() -> None:
    """值还没写完、连右引号都没有时，也要能把已经写出来的部分拿出来。"""
    buf = '{"answer_score": 6, "comment": "还行", "next_question": "说说你的项'
    assert partial_field(buf, "next_question") == "说说你的项"
    assert partial_field('{"next_question": "第一题？"}', "next_question") == "第一题？"


def test_partial_field_handles_escaped_quote() -> None:
    """字段里有转义引号也不能截断。"""
    assert partial_field(r'{"q": "他说\"好\"了"}', "q") == '他说"好"了'


def test_partial_field_missing_returns_empty() -> None:
    """还没写到这个字段时返回空串，前端直接不显示。"""
    assert partial_field('{"answer_score": 1', "next_question") == ""


def test_count_items_counts_complete_verdicts() -> None:
    """数判定条数时，只数写完的 verdict 标记。"""
    buf = '{"requirements": [{"no": 1, "verdict": "hit"}, {"no": 2, "verdict'
    assert count_items(buf) == 1


def test_job_runs_and_reports_progress(monkeypatch) -> None:
    """后台任务要能跑完、记进度，并让观察者收到 stage → progress → result。"""
    cache.clear()
    final = {
        "direction_ok": True,
        "requirements": [
            {"no": 1, "verdict": "hit", "evidence": "Python"},
            {"no": 2, "verdict": "gap", "evidence": "MySQL"},
        ],
        "score": 72,
        "summary": "还行",
    }

    def fake_stream(task, content, example, cfg=None):
        yield "delta", '{"direction_ok": true, "requirements": ['
        yield "delta", '{"no": 1, "verdict": "hit", "evidence": "Python"}, '
        yield "delta", '{"no": 2, "verdict": "gap", "evidence": "MySQL"}], '
        yield "delta", '"score": 72, "summary": "还行"}'
        yield "done", final

    monkeypatch.setattr(jobs, "stream_chat", fake_stream)
    job = jobs.get_or_start("简历A：Python、pandas", "岗位A：要求 MySQL", None, "glm-test")
    assert job.wait_done(5)

    events = list(match_router._match_events(job))
    names = [frame.split("\n", 1)[0].replace("event: ", "") for frame in events]
    assert names[0] == "stage"
    assert "progress" in names
    assert names[-1] == "result"
    assert _payload(events[-1])["score"] == 72
    # 算完要顺手进缓存，任务过期之后还能秒回
    assert cache.get(job.key)["score"] == 72


def test_same_input_shares_one_job(monkeypatch) -> None:
    """同一个输入重复提交，只能跑一次模型，两次请求看的是同一个任务。"""
    cache.clear()
    started = threading.Event()
    release = threading.Event()
    calls = []

    def slow_stream(task, content, example, cfg=None):
        calls.append(1)
        yield "delta", '{"requirements": ['
        started.set()
        release.wait(3)
        yield "delta", '{"no": 1, "verdict": "hit", "evidence": "Python"}], "score": 60, "summary": "x"}'
        yield "done", {
            "direction_ok": True,
            "requirements": [{"no": 1, "verdict": "hit", "evidence": "Python"}],
            "score": 60,
            "summary": "x",
        }

    monkeypatch.setattr(jobs, "stream_chat", slow_stream)
    first = jobs.get_or_start("简历B：Python", "岗位B：后端", None, "glm-test")
    assert started.wait(2)
    second = jobs.get_or_start("简历B：Python", "岗位B：后端", None, "glm-test")
    release.set()

    assert first is second
    assert first.wait_done(5)
    assert len(calls) == 1


def test_job_records_error(monkeypatch) -> None:
    """后台线程里的报错要落到任务上，别让它静默消失。"""
    cache.clear()

    def boom(task, content, example, cfg=None):
        yield "delta", "x"
        raise LLMError("模型太忙了，稍后再试")

    monkeypatch.setattr(jobs, "stream_chat", boom)
    job = jobs.get_or_start("简历C", "岗位C", None, "glm-test")
    assert job.wait_done(5)

    snap = job.snapshot()
    assert snap["error"] == "模型太忙了，稍后再试"
    assert snap["result"] is None
    assert cache.get(job.key) is None


def test_reply_events_stream_question_text(monkeypatch) -> None:
    """下一题要边写边发，而且发的是越来越长的前缀。"""
    def fake_steps(session, answer):
        yield "delta", '{"answer_score": 7, "comment": "还行", "next_question": "说说你的'
        yield "delta", '项目里最难的部分？", "action": "next", "focus_id": 2}'
        yield "saved", {"reply": "说说你的项目里最难的部分？", "answer_score": 7}

    monkeypatch.setattr(interview_router, "handle_answer_steps", fake_steps)
    events = list(interview_router._reply_events({"current": 1}, "我的回答"))

    texts = [_payload(f)["text"] for f in events if f.startswith("event: delta")]
    assert texts[0] == "说说你的"
    assert texts[-1] == "说说你的项目里最难的部分？"
    assert _payload(events[-1])["reply"] == "说说你的项目里最难的部分？"
