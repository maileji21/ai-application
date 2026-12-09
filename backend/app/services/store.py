"""面试会话的存储，落在本地 SQLite 文件里。

会话原来就在内存字典里，服务一重启全没了，所以改成落盘：重启能接着答，
历史报告也能回看。

库里不存 API Key。key 是用户凭证，明文落盘就是泄露，所以只存来源、模型名、
接口地址这三样，key 每次由前端提交时带上来，不带就用服务端的默认模型。

表就一张，字段跟内存里的 session dict 一一对应，asked 和 report 直接存 JSON 文本，
省得再拆子表。
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

from app.llm_catalog import LLMConfig

# 数据库放在 backend/data/ 下，和代码分开
DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
DB_PATH = DATA_DIR / "interview.db"

# 最多保留多少场面试，超出就删最旧的。
# 每场都存了简历原文和 JD，属于个人信息，不是越多越好；
# 单场大约 2~8KB，50 场也就几百 KB，真正的约束是隐私而不是磁盘。
MAX_SESSIONS = 50

_SCHEMA = """
CREATE TABLE IF NOT EXISTS interview_session (
    session_id       TEXT PRIMARY KEY,
    jd_text          TEXT NOT NULL,
    resume_text      TEXT NOT NULL DEFAULT '',
    total            INTEGER NOT NULL,
    current          INTEGER NOT NULL,
    asked            TEXT NOT NULL DEFAULT '[]',
    phase            TEXT NOT NULL DEFAULT 'asking',
    current_question TEXT NOT NULL DEFAULT '',
    current_kind     TEXT NOT NULL DEFAULT 'main',
    plan             TEXT NOT NULL DEFAULT '{}',
    provider         TEXT NOT NULL DEFAULT '',
    model            TEXT NOT NULL DEFAULT '',
    base_url         TEXT NOT NULL DEFAULT '',
    report           TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_session_updated ON interview_session(updated_at DESC);
"""


def _now() -> str:
    """当前时间，精确到秒。"""
    return datetime.now().isoformat(timespec="seconds")


def _connect() -> sqlite3.Connection:
    """开一个连接。

    每次操作新建、用完就关：sqlite3 的连接默认不能跨线程共享，而路由都是丢线程池跑的。
    WAL 模式让读写互不阻塞，这个场景够用了。
    """
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db() -> None:
    """建目录和表，启动时调一次，重复调也没副作用。

    老库得单独补字段：CREATE TABLE IF NOT EXISTS 不会给已经存在的表加列，
    所以这儿再看一眼 PRAGMA，缺哪列补哪列。SQLite 的 ADD COLUMN 很轻，不重写数据。
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with closing(_connect()) as conn:
        conn.executescript(_SCHEMA)
        cols = {row["name"] for row in conn.execute("PRAGMA table_info(interview_session)")}
        if "plan" not in cols:
            conn.execute("ALTER TABLE interview_session ADD COLUMN plan TEXT NOT NULL DEFAULT '{}'")
        conn.commit()


def _prune(conn: sqlite3.Connection) -> None:
    """只留最近 MAX_SESSIONS 场，多出来的按更新时间删掉。

    按 updated_at 而不是 created_at：一场老面试要是今天接着答完了，
    它比今天新开但没动的更值得留。
    """
    conn.execute(
        """
        DELETE FROM interview_session
        WHERE session_id NOT IN (
            SELECT session_id FROM interview_session
            ORDER BY updated_at DESC
            LIMIT ?
        )
        """,
        (MAX_SESSIONS,),
    )


def save_session(session: dict) -> None:
    """把整个会话写进库，新建和更新都走这一条。

    用 UPSERT：同一个 session_id 第二次进来就是更新，created_at 只在第一次插入时写。
    """
    cfg = session.get("llm_cfg")
    now = _now()
    with closing(_connect()) as conn:
        conn.execute(
            """
            INSERT INTO interview_session
                (session_id, jd_text, resume_text, total, current, asked, phase,
                 current_question, current_kind, plan, provider, model, base_url,
                 created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id) DO UPDATE SET
                current          = excluded.current,
                asked            = excluded.asked,
                phase            = excluded.phase,
                current_question = excluded.current_question,
                current_kind     = excluded.current_kind,
                plan             = excluded.plan,
                provider         = excluded.provider,
                model            = excluded.model,
                base_url         = excluded.base_url,
                updated_at       = excluded.updated_at
            """,
            (
                session["session_id"],
                session["jd_text"],
                session.get("resume_text") or "",
                session["total"],
                session["current"],
                json.dumps(session.get("asked") or [], ensure_ascii=False),
                session.get("phase") or "asking",
                session.get("current_question") or "",
                session.get("current_kind") or "main",
                json.dumps(session.get("plan") or {}, ensure_ascii=False),
                cfg.provider if cfg else "",
                cfg.model if cfg else "",
                cfg.base_url if cfg else "",
                now,
                now,
            ),
        )
        _prune(conn)   # 顺手清掉超额的旧会话，保证库不会无限长大
        conn.commit()


def _row_to_session(row: sqlite3.Row) -> dict:
    """把库里一行还原成内存的 session dict。

    还原出来的 llm_cfg 没有 key，库里本来就没存。调用方要么让前端重新带上，
    要么就靠 resolve() 回落服务端默认模型。
    """
    cfg = None
    if row["provider"]:
        cfg = LLMConfig(
            provider=row["provider"],
            model=row["model"],
            api_key="",
            base_url=row["base_url"],
        )
    return {
        "session_id": row["session_id"],
        "jd_text": row["jd_text"],
        "resume_text": row["resume_text"],
        "total": row["total"],
        "current": row["current"],
        "asked": json.loads(row["asked"] or "[]"),
        "phase": row["phase"],
        "current_question": row["current_question"],
        "current_kind": row["current_kind"],
        "plan": json.loads(row["plan"] or "{}"),
        "llm_cfg": cfg,
    }


def load_session(session_id: str) -> dict | None:
    """按编号取一场面试，没有就返回 None。"""
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT * FROM interview_session WHERE session_id = ?", (session_id,)
        ).fetchone()
    return _row_to_session(row) if row else None


def list_sessions(limit: int = 20) -> list[dict]:
    """列出最近的几场面试，给前端做历史列表。

    只给摘要，不带 JD 和简历全文：列表用不上，还白白让响应变大。
    """
    with closing(_connect()) as conn:
        rows = conn.execute(
            """
            SELECT session_id, jd_text, total, phase, asked, report,
                   provider, model, created_at, updated_at
            FROM interview_session
            ORDER BY updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    items: list[dict] = []
    for row in rows:
        asked = json.loads(row["asked"] or "[]")
        report = json.loads(row["report"]) if row["report"] else None
        preview = " ".join((row["jd_text"] or "").split())[:40]
        items.append({
            "session_id": row["session_id"],
            "jd_preview": preview,
            "answered": len(asked),
            "total": row["total"],
            "phase": row["phase"],
            "overall_score": report.get("overall_score") if report else None,
            "model": row["model"] or "默认",
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        })
    return items


def save_report(session_id: str, report: dict) -> None:
    """把报告存起来。报告得调一次模型才出得来，存下就省掉每次点开都重新花钱。"""
    with closing(_connect()) as conn:
        conn.execute(
            "UPDATE interview_session SET report = ?, updated_at = ? WHERE session_id = ?",
            (json.dumps(report, ensure_ascii=False), _now(), session_id),
        )
        conn.commit()


def load_report(session_id: str) -> dict | None:
    """取已经存过的报告，还没生成过就返回 None。"""
    with closing(_connect()) as conn:
        row = conn.execute(
            "SELECT report FROM interview_session WHERE session_id = ?", (session_id,)
        ).fetchone()
    if not row or not row["report"]:
        return None
    return json.loads(row["report"])
