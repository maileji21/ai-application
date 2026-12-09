from pathlib import Path

from app.services.llm import structured_chat

MATCH_TASK = """
你是AI求职助手，请根据评分标准给出用户简历和JD的匹配结果。

第一步：判断岗位方向是否与候选人一致。
候选人方向：Python / AI 应用开发（LLM 应用、RAG、Agent、数据分析）。
若 JD 属于算法研究/机器学习建模、纯前端、测试、运维、硬件、Java 或 C++ 后端等明显不同的职能，
或岗位硬性要求研究生及以上学历的算法岗，则 direction_ok 为 false。
否则 direction_ok 为 true。
direction_ok 为 false 时，score 封顶 39，不因技能条目命中而上调。

第二步：按对口程度定档。
评分标准：
85-100 核心要求全中，项目经历直接对口；
65-84 大部分满足，仅缺 1-2 条非致命项；
40-64 硬性要求缺一半以上；
0-39 岗位职能或技术栈方向明显不符。
工作年限、学历等硬门槛不满足时，把分数上限压到 64，但不要因此把分数压到档位下限；技能与项目对口程度才是定档主依据。

只允许依据简历原文和JD原文判断，不能编造。
对 JD 中列出录用条件的编号条目逐条判定（『加分项』不参与判定，标题可能叫任职要求、技能要求、岗位职责等）：
满足则 verdict 为 "hit"，evidence 为简历原文连续摘录（30字内）；
不满足则 verdict 为 "gap"，evidence 为该条要求原文连续摘录（30字内）。
判 hit 的唯一依据是简历原文中有对应表述，evidence 必须能从简历原文中逐字找到；找不到简历原文依据的，一律判 gap。
每条要求输出且只输出一条判定，requirements 的条数等于录用条件条数。
未满足条数超过一半，或判为 gap 的条目中含工作年限/学历等致命硬性门槛时，score 不得超过 64。
全部条目判断完毕后，按评分标准给出 score。
下面的 JSON 仅为格式示意，所有内容必须根据实际输入重新分析生成，禁止照抄示例内容。
"""

MATCH_JSON_EXAMPLE = '''{"direction_ok": true, "requirements": [{"no": 1, "verdict": "hit", "evidence": "编程语言：Python"}, {"no": 2, "verdict": "gap", "evidence": "熟悉LangChain全生态圈组件"}], "score": 50, "summary": "一句话总结"}'''


def build_content(resume_text: str, jd_text: str) -> str:
    """拼给模型看的内容。整块和流式两条路共用，别让两边格式跑偏。"""
    return f"简历：\n{resume_text}\n\nJD：\n{jd_text}"


def cap_direction_score(result: dict) -> dict:
    """方向不对的岗位，分数封到 39，原始分留在 score_raw 里。

    封顶在代码里做，不指望模型自己老实遵守。
    """
    if isinstance(result, dict) and "raw" not in result and result.get("direction_ok") is False:
        score = result.get("score")
        if isinstance(score, int) and score > 39:
            result["score_raw"] = score
            result["score"] = 39
    return result


def match_resume_and_jd(resume_text: str, jd_text: str, cfg=None) -> dict:
    """拿简历和 JD 问模型，返回它给的 JSON。

    方向不对的岗位，模型有时候还是会给高分，所以这里再兜一层：
    direction_ok 是 false 就把分数封到 39，原始分留在 score_raw 里方便回头查。
    """
    result = structured_chat(MATCH_TASK, build_content(resume_text, jd_text), MATCH_JSON_EXAMPLE, cfg=cfg)
    return cap_direction_score(result)


if __name__ == "__main__":
    # 本地调试，在 backend 下跑 python -m app.services.match
    root = Path(__file__).resolve().parents[3]  # 往上数三层就是项目根
    resume = (root / "eval" / "resume_snapshot.txt").read_text(encoding="utf-8")
    jd = (root / "eval" / "jds" / "jd_01.txt").read_text(encoding="utf-8")
    result = match_resume_and_jd(resume, jd)
    print(result)
