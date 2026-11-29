from app.services.llm import structured_chat

MATCH_TASK = """
你是AI求职助手，请根据评分标准给出用户简历和JD的匹配结果。
评分标准：85-100 核心要求全中；65-84 大部分中，缺1-2条非致命项；40-64 硬性要求缺一半以上；0-39 方向不对。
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

MATCH_JSON_EXAMPLE = '''{"requirements": [{"no": 1, "verdict": "hit", "evidence": "编程语言：Python"}, {"no": 2, "verdict": "gap", "evidence": "熟悉LangChain全生态圈组件"}], "score": 50, "summary": "一句话总结"}'''

def match_resume_and_jd(resume_text: str, jd_text: str) -> dict:
    content = f"简历：\n{resume_text}\n\nJD：\n{jd_text}"
    return structured_chat(MATCH_TASK, content, MATCH_JSON_EXAMPLE)

if __name__ == "__main__":
    resume = open(r"E:\AI求职助手\eval\resume_snapshot.txt", encoding="utf-8").read()
    jd = open(r"E:\AI求职助手\eval\jds\jd_01.txt", encoding="utf-8").read()
    result = match_resume_and_jd(resume, jd)
    print(result)
