"""模拟面试的业务逻辑：排考察点、推进会话、出报告。

题目不是随机生成的。开场先按 JD 和简历列 5 个考察点，再针对第一个出题；
每答完一题先评分，答得不行就追问一次，否则换下一个没问过的考察点出题；
考察点全问完了，才出一道收尾题。

不这么排的话，模型每轮都在简历里随便抓素材，5 道题可能全在问同一个项目，
JD 里写的硬性要求一条都没考到。有了考察点清单，出题有依据，
报告也能直接说清哪些要求考了、哪些没考。

会话每改一次就写进 SQLite（store.py），所以服务重启了也能接着答。
"""

import uuid

from app.llm_catalog import LLMConfig
from app.services.llm import LLMError, stream_chat, structured_chat
from app.services.store import save_session

# 模型没按要求给出考察点时的兜底：宁可少一个点，也不要编一个假的
_FALLBACK_POINT = {
    "point": "项目经历里最能体现岗位要求的部分",
    "source": "resume",
}


def _normalize_plan(raw, total: int) -> list[dict]:
    """把模型给的考察点整理成固定结构。

    模型会多给、少给、给重复，甚至把对象写成字符串，这儿统一兜住：
    去空、去重、截到 total 条。截完不够就不补了，少一个考察点只是最后多道收尾题，
    硬补一条假的反而会把报告弄脏。
    """
    items: list[dict] = []
    seen: set[str] = set()

    for entry in raw if isinstance(raw, list) else []:
        if isinstance(entry, dict):
            point = str(entry.get("point") or "").strip()
            source = str(entry.get("source") or "").strip().lower()
        else:
            point = str(entry or "").strip()
            source = ""

        if not point or point in seen:
            continue
        seen.add(point)
        items.append({
            "id": len(items) + 1,
            "point": point[:40],
            "source": source if source in ("jd", "resume") else "resume",
            "asked_no": None,
        })
        if len(items) >= total:
            break

    if not items:
        items.append({
            "id": 1,
            "point": _FALLBACK_POINT["point"],
            "source": _FALLBACK_POINT["source"],
            "asked_no": None,
        })
    return items


def plan_and_first_question(
    jd_text: str, resume_text: str, total: int, cfg: LLMConfig | None = None
) -> tuple[list[dict], str]:
    """一次调用干两件事：列考察点、出第一题。

    合起来是为了少一次往返。开场本来就慢，没必要为了结构好看多等十几秒。
    """
    result = structured_chat(
        task=(
            "你是技术面试官。先列考察点，再出第一题。\n"
            f"1. 列 {total} 个考察点，按这个优先级挑：\n"
            "   ① JD 明确要求、但简历里体现不充分的能力（source 填 jd）\n"
            "   ② 简历里写了但缺细节、缺数据的经历（source 填 resume）\n"
            "   每条 20 字以内，要具体到技术点或项目细节，不要写「基础扎实」「学习能力强」这种空话\n"
            f"   数量必须正好 {total} 条\n"
            "2. 针对第 1 条考察点出第一道题：口语化、30 字以内、一题只问一件事\n"
        ),
        content=f"【岗位要求】\n{jd_text}\n\n【候选人简历】\n{resume_text or '(未提供)'}",
        json_example=(
            '{"plan": [{"point": "考察点1", "source": "jd"}, '
            '{"point": "考察点2", "source": "resume"}], "question": "第一道题"}'
        ),
        cfg=cfg,
    )

    items = _normalize_plan(result.get("plan"), total)
    question = str(result.get("question") or "").strip() or f"先聊聊：{items[0]['point']}"
    return items, question


def create_session(
    jd_text: str, resume_text: str, total: int = 5, cfg: LLMConfig | None = None
) -> dict:
    """建一场面试的会话，返回 session dict。"""
    session_id = str(uuid.uuid4())
    items, first_question = plan_and_first_question(jd_text, resume_text, total, cfg)
    # 第一题问的就是第 1 个考察点，先标上，不然报告里会显示成「没考」
    items[0]["asked_no"] = 1

    session = {
        "session_id": session_id,
        "jd_text": jd_text,
        "resume_text": resume_text,
        "total": total,
        "current": 1,
        "asked": [],
        "phase": "asking",
        "current_question": first_question,
        "current_kind": "main",  # main 主问题，followup 追问
        "plan": {"items": items, "current": items[0]["id"]},
        "llm_cfg": cfg,  # 整场面试用同一个模型；None 就是服务端默认
    }
    save_session(session)
    return session


def mark_focus(session: dict, focus_id: int | None, no: int) -> None:
    """把第 no 题记到某个考察点上。

    模型偶尔会给问过的编号，或者给个根本不存在的编号，所以不全信它：
    先用它指的，不行就取第一个没问过的。
    """
    plan = session.setdefault("plan", {"items": [], "current": 0})
    items = plan.get("items") or []

    target = None
    if focus_id:
        target = next((it for it in items if it["id"] == focus_id and not it.get("asked_no")), None)
    if target is None:
        target = next((it for it in items if not it.get("asked_no")), None)

    if target is None:
        # 都问过了，这题是收尾题，不用再记覆盖
        plan["current"] = 0
        return

    target["asked_no"] = no
    plan["current"] = target["id"]


def handle_answer(session: dict, answer: str) -> dict:
    """记下这一轮的回答，返回面试官下一句。"""
    no = session["current"]
    question = session["current_question"]
    ev = evaluate_and_continue(session, answer, session.get("llm_cfg"))
    return commit_answer(session, no, question, answer, ev)


def commit_answer(session: dict, no: int, question: str, answer: str, ev: dict) -> dict:
    """把这一轮记进会话、落库，返回给前端的结构。"""
    kind = session["current_kind"]

    if no >= session["total"]:
        finished = True
        action = "finish"  # 题数到上限了，该追问也得收尾
    elif ev["action"] == "followup":
        finished = False
        action = "followup"
        # current 不动：还在同一题上，考察点也不换
    else:
        finished = False
        action = "next"
        session["current"] = min(no + 1, session["total"])
        # 换题的时候才知道下一个考哪个点：模型给了就听它的，没给就挑第一个没问过的
        mark_focus(session, ev.get("focus_id"), session["current"])

    session["asked"].append({
        "no": no,
        "question": question,
        "answer": answer,
        "score": ev["score"],
        "comment": ev["comment"],
        "kind": kind,
    })

    session["phase"] = "done" if finished else "asking"
    session["current_question"] = ev["next_question"]
    session["current_kind"] = "followup" if action == "followup" else "main"

    # 这一轮得落库：服务重启后从库里还原，才能接着答
    save_session(session)

    return {
        "reply": "面试结束，感谢参与" if finished else ev["next_question"],
        "answer_score": ev["score"],
        "comment": ev["comment"],
        "progress": {
            "current": session["current"],
            "total": session["total"],
        },
        "phase": session["phase"],
        "action": action,
    }


def build_report(session: dict, cfg: LLMConfig | None = None) -> dict:
    """拿这场的问答记录出报告：总分、总评、亮点、建议，还有考察点覆盖情况。"""
    cfg = cfg or session.get("llm_cfg")
    asked = session["asked"]
    items = (session.get("plan") or {}).get("items") or []

    records = "\n".join(
        f"{q['no']}. 问：{q['question']}\n   答：{q['answer']}\n   得分：{q['score']}/10"
        for q in asked
    )

    # 覆盖情况既给模型当上下文，也直接回给前端展示
    covered_text = "、".join(
        f"{it['point']}（第 {it['asked_no']} 题）" for it in items if it.get("asked_no")
    ) or "（无）"
    uncovered_text = "、".join(it["point"] for it in items if not it.get("asked_no")) or "（无）"

    result = structured_chat(
        task=(
            "你是一名面试教练。根据这场面试的逐题记录，写一份总结。\n"
            "1. summary：一句话总评，40 字以内，具体不空泛\n"
            "2. highlights：2-3 条做得好的地方，每条 20 字以内\n"
            "3. improvements：2-3 条具体改进建议，每条 20 字以内；"
            "如果有考察点没被考到，其中一条要提醒候选人自查那一块\n"
            f"岗位要求：{session['jd_text']}\n"
            f"考察点覆盖情况：已覆盖 {covered_text}；未覆盖 {uncovered_text}"
        ),
        content=records,
        json_example='{"summary": "总评", "highlights": ["亮点"], "improvements": ["建议"]}',
        cfg=cfg,
    )
    avg = sum(q["score"] for q in asked) / len(asked)
    total_score = int(avg * 10)  # 平均分从 0-10 换成百分制
    return {
        "overall_score": total_score,
        "summary": result.get("summary") or "整体表现一般",
        "highlights": result.get("highlights") or [],
        "improvements": result.get("improvements") or [],
        "questions": asked,
        "coverage": [
            {"point": it["point"], "no": it.get("asked_no")} for it in items
        ],
    }


def _asked_same_no(session: dict) -> int:
    """这道题已经追问过几次。"""
    return sum(1 for q in session["asked"] if q["no"] == session["current"])


def _eval_inputs(session: dict, answer: str) -> tuple[str, str, str]:
    """拼「评这一轮」要用的 task / content / 示例。

    整块和流式两条路共用这一份，省得改了一边忘了另一边。
    """
    asked_text = "\n".join(f"{q['no']}. {q['question']}" for q in session["asked"]) or "(还没问过)"
    same_no_count = _asked_same_no(session)

    plan_items = (session.get("plan") or {}).get("items") or []
    plan_text = "\n".join(
        f"{it['id']}. [{'已问' if it.get('asked_no') else '未问'}] {it['point']}"
        for it in plan_items
    ) or "(没有考察点)"
    focus = (session.get("plan") or {}).get("current") or 0

    task = (
            "你是一名技术面试官。完成四件事：\n"
            "1. 给候选人对【当前问题】的回答打分，0-10 整数\n"
            "2. 写一句点评，30字内，指出具体问题\n"
            "3. 判断下一步：\n"
            "   - 本题得分 ≤ 4 且本题还没追问过 → action 填 followup，"
            "next_question 写一句针对当前回答的追问（30字以内，focus_id 填 0）\n"
            "   - 否则 action 填 next\n"
            "4. action 为 next 时出下一题：\n"
            "   - 从「未问」的考察点里挑一个，围绕它提问，30字以内、口语化，focus_id 填该考察点编号\n"
            "   - 不要和已问过的问题重复角度；如果刚才的回答暴露了新漏洞，可以顺着追，"
            "但仍要落在选中的考察点上\n"
            "   - 如果没有「未问」的考察点了，就针对本场最薄弱的地方出一道收尾题，focus_id 填 0\n"
            "   - action 为 followup 时 focus_id 填 0\n"
            "5. 评分标准：0-3 没答到点或答错；4-6 答了但笼统、缺关键细节；"
            "7-8 说清了做法和理由；9-10 有量化结果和取舍思考\n"
            f"岗位要求：{session['jd_text']}\n"
            f"候选人简历：{session['resume_text'] or '(未提供)'}\n"
            f"已问问题：{asked_text}\n"
            f"考察点清单：\n{plan_text}"
    )
    content = (
        f"当前问题：{session['current_question']}（对应考察点 {focus or '无'}）\n"
        f"候选人回答：{answer}\n"
        f"本题已追问次数：{same_no_count}"
    )
    example = (
        '{"answer_score": 6, "comment": "点评", "next_question": "下一题", '
        '"action": "next", "focus_id": 2}'
    )
    return task, content, example


def _normalize_eval(result: dict, same_no_count: int) -> dict:
    """把模型输出收成能用的结构：动作、分数、下一题、考察点编号。"""
    action = result.get("action")
    if action not in ("followup", "next"):
        action = "next"
    # 每题最多追一次，这条得在代码里兜，不能指望 prompt 自己记住
    if action == "followup" and same_no_count >= 1:
        action = "next"

    try:
        score = int(result.get("answer_score") or 0)
    except (TypeError, ValueError):
        score = 0

    try:
        focus_id = int(result.get("focus_id") or 0)
    except (TypeError, ValueError):
        focus_id = 0

    return {
        "score": max(0, min(10, score)),
        "comment": result.get("comment") or "未给出点评",
        # 模型偶尔漏写 next_question：追问轮要是落到「今天先到这里」，面试直接被掐断，
        # 所以两种动作各给一句像样的兜底
        "next_question": (
            str(result.get("next_question") or "").strip()
            or ("能举个例子具体说说吗？" if action == "followup" else "今天先到这里。")
        ),
        "action": action,
        "focus_id": focus_id,
    }


def evaluate_and_continue(
    session: dict, answer: str, cfg: LLMConfig | None = None
) -> dict:
    """评这一答，顺便决定下一题考哪个点，一次模型调用搞定。"""
    cfg = cfg or session.get("llm_cfg")
    task, content, example = _eval_inputs(session, answer)
    result = structured_chat(task=task, content=content, json_example=example, cfg=cfg)
    return _normalize_eval(result, _asked_same_no(session))


def evaluate_and_continue_steps(session: dict, answer: str, cfg: LLMConfig | None = None):
    """流式版：模型吐一块转一块，最后给出归一化后的结果。

    产出 ("delta", 文本) 若干次，最后一次 ("done", dict)。
    """
    cfg = cfg or session.get("llm_cfg")
    task, content, example = _eval_inputs(session, answer)
    result = None
    for kind, payload in stream_chat(task, content, example, cfg):
        if kind == "delta":
            yield "delta", payload
        else:
            result = payload
    if not isinstance(result, dict) or "raw" in result:
        raise LLMError("模型输出无法解析，请重试一次")
    yield "done", _normalize_eval(result, _asked_same_no(session))


def handle_answer_steps(session: dict, answer: str):
    """流式版的 handle_answer：边吐边算，最后落库并给出完整结果。

    产出 ("delta", 文本) 和 ("saved", 前端要的那个 dict)。
    """
    no = session["current"]
    question = session["current_question"]
    for kind, payload in evaluate_and_continue_steps(session, answer, session.get("llm_cfg")):
        if kind == "done":
            yield "saved", commit_answer(session, no, question, answer, payload)
        else:
            yield kind, payload
