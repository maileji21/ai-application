"""会话存储的测试：UPSERT、清理上限、列表摘要、key 不落库。

全部跑在 tmp_path 里的临时库上，绝不碰 backend/data/interview.db。
"""

import sqlite3

import pytest

from app.llm_catalog import LLMConfig
from app.services import store


@pytest.fixture()
def db(tmp_path, monkeypatch):
    """把 store 的库路径指向临时目录，返回这个库的路径。"""
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "interview.db")
    store.init_db()
    return store.DB_PATH


def make_session(sid: str = "s1", **over) -> dict:
    """造一份最小可用的会话 dict。"""
    session = {
        "session_id": sid,
        "jd_text": "岗位：Python 后端",
        "resume_text": "本科，做过 FastAPI 项目",
        "total": 5,
        "current": 1,
        "asked": [],
        "phase": "asking",
        "current_question": "先聊聊你的项目",
        "current_kind": "main",
        "plan": {"items": [{"id": 1, "point": "点1", "source": "jd", "asked_no": 1}], "current": 1},
        "llm_cfg": None,
    }
    session.update(over)
    return session


def test_save_then_load_roundtrip(db) -> None:
    """写进去再读出来，字段和考察点计划都要原样还原。"""
    store.save_session(make_session())
    back = store.load_session("s1")

    assert back is not None
    assert back["jd_text"] == "岗位：Python 后端"
    assert back["plan"]["current"] == 1
    assert back["plan"]["items"][0]["asked_no"] == 1


def test_save_is_upsert_not_insert(db) -> None:
    """同一个 session_id 写两次只留一行，并且字段是最新的。"""
    store.save_session(make_session())
    store.save_session(make_session(current=3, current_question="第二题"))

    with sqlite3.connect(db) as conn:
        count = conn.execute("SELECT COUNT(*) FROM interview_session").fetchone()[0]
    assert count == 1
    assert store.load_session("s1")["current"] == 3


def test_api_key_never_persisted(db) -> None:
    """这是硬约束：库里不能出现 key，备份/分享库文件时不能泄露凭证。"""
    cfg = LLMConfig(provider="zhipu", model="glm-4.7-flash", api_key="sk-secret-should-not-land")
    store.save_session(make_session(llm_cfg=cfg))

    with sqlite3.connect(db) as conn:
        row = conn.execute("SELECT * FROM interview_session").fetchone()
    assert "sk-secret-should-not-land" not in " ".join(str(v) for v in row)
    # key 没了，但来源和模型名要留着，续答时前端靠它回填
    assert store.load_session("s1")["llm_cfg"].model == "glm-4.7-flash"


def test_prune_keeps_newest(db, monkeypatch) -> None:
    """超过上限时删最旧的，保留最新的 N 条。"""
    monkeypatch.setattr(store, "MAX_SESSIONS", 3)

    with sqlite3.connect(db) as conn:
        for i in range(6):
            conn.execute(
                """INSERT INTO interview_session
                   (session_id, jd_text, total, current, asked, phase, created_at, updated_at)
                   VALUES (?, 'jd', 5, 1, '[]', 'asking', ?, ?)""",
                (f"s{i}", f"2026-12-08 10:0{i}", f"2026-12-08 10:0{i}"),
            )
        conn.commit()
        store._prune(conn)
        conn.commit()
        left = [
            r[0]
            for r in conn.execute(
                "SELECT session_id FROM interview_session ORDER BY updated_at DESC"
            )
        ]

    assert left == ["s5", "s4", "s3"]


def test_save_triggers_prune(db, monkeypatch) -> None:
    """保存新会话时顺带清理，保证库不会无限长大。"""
    monkeypatch.setattr(store, "MAX_SESSIONS", 2)

    # updated_at 只精确到秒，直接用计数器造出递增时间，避免 sleep 拖慢测试
    class Clock:
        n = 0

        def __call__(self) -> str:
            Clock.n += 1
            return f"2026-12-08 10:00:{Clock.n:02d}"

    monkeypatch.setattr(store, "_now", Clock())

    for i in range(3):
        store.save_session(make_session(sid=f"live-{i}"))

    assert [r["session_id"] for r in store.list_sessions(10)] == ["live-2", "live-1"]


def test_list_sessions_summary(db) -> None:
    """历史列表只要摘要：答了几题、阶段、总分、模型名。"""
    store.save_session(make_session(
        asked=[{"no": 1, "question": "q", "answer": "a", "score": 8, "comment": "c", "kind": "main"}],
        phase="done",
    ))
    store.save_report("s1", {"overall_score": 80, "summary": "还行", "highlights": [],
                             "improvements": [], "questions": []})

    item = store.list_sessions(10)[0]
    assert item["answered"] == 1
    assert item["phase"] == "done"
    assert item["overall_score"] == 80
    assert item["model"] == "默认"     # 没配模型时展示成「默认」
    assert item["jd_preview"].startswith("岗位：Python")
