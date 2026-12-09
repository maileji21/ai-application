"""岗位推荐：先向量召回，再让模型排一次序。

第一步走 Chroma，把简历和岗位画像都变成向量，取最像的几个。便宜、快，
但不精细：它只看「像不像」，不懂「够不够格」。

第二步一次模型调用，给这几个候选打分、排序、写理由和缺口。
只调一次，不是每条都调，省额度也省时间。

送给模型的只有岗位名和能力标签，没有 JD 原文。JD 是某家公司某次招聘的快照，
会过期，还净是噪音；岗位画像才是稳定的判断依据。
"""

from __future__ import annotations

from app.config import LLM_API_KEY
from app.llm_catalog import DEFAULT_MODEL, PROVIDERS, LLMConfig
from app.services.llm import structured_chat
from app.services.positions import search

# 召回几个：比最终要的多一些，留给重排淘汰。
# 不要调太大：每个候选都要塞进 prompt，条数翻倍输入就翻倍，容易撞超时。
RECALL_K = 5

# 输入上限：实测这个任务的耗时波动很大（67-111 秒），
# 简历再长就会频繁撞 120 秒超时线。前 1200 字已包含学历、技能、项目。
RESUME_CHARS = 1200

RECOMMEND_EXAMPLE = '''{"picks": [{"id": "ai_app", "score": 82, "reason": "有 FastAPI 和 RAG 项目经历，与岗位要求直接对口", "gaps": ["向量数据库", "Agent 工作流"]}]}'''


def _brief(item: dict) -> str:
    """把一条岗位画像压成给模型看的几行字。"""
    skills = "、".join(item["skills"]) or "（未标注）"
    industry = f"｜{item['industry']}" if item.get("industry") else ""
    return (
        f"[{item['id']}] {item['title']}{industry}\n"
        f"定位：{item['summary'] or '（无）'}\n"
        f"必备能力：{skills}"
    )


def _default_cfg() -> LLMConfig:
    """推荐任务没指定模型时用这个：跟全局默认一致（免费模型），不会偷偷烧钱。

    这活儿只是排个序、写句话，用不着旗舰模型。实测耗时：
    glm-5.3-flash 80-110 秒（偶尔撞超时），flashx 45-50 秒但花钱，
    glm-4.7-flash 免费，输入压一压 60-90 秒。
    """
    return LLMConfig(
        provider="zhipu",
        model=DEFAULT_MODEL,
        api_key=LLM_API_KEY,
        base_url=PROVIDERS["zhipu"]["base_url"],
    )


def recommend(resume_text: str, top_n: int = 5, cfg=None) -> dict:
    """按简历推荐岗位。只返回库里真有的岗位，模型编的编号直接丢。"""
    # 简历一般几千字，前 1200 字里学历、技能、项目都在，够召回用了
    candidates = search(resume_text[:1200], top_k=RECALL_K)
    if not candidates:
        return {"picks": [], "message": "岗位库还是空的，请先建索引"}

    brief = "\n\n".join(_brief(c) for c in candidates)

    result = structured_chat(
        task=(
            "你是求职顾问。下面是候选人的简历和若干岗位画像，请挑出最合适的并排序。\n"
            "要求：\n"
            f"1. 只从给定岗位里选，最多 {top_n} 个，宁缺毋滥\n"
            "2. score 是 0-100 的适合度，必须基于简历里真实写了的技能和经历\n"
            "3. 简历里没有的能力不能当成优势，也不要编造经历\n"
            "4. reason 一句话说明为什么适合，25 字以内，具体到技能或项目\n"
            "5. gaps 列出这个岗位要求、但简历里没有的关键能力，最多 3 个，"
            "只能从该岗位的「必备能力」里挑；简历已经具备的不要列\n"
            "6. id 必须原样返回，不能改写\n"
            "7. 按 score 从高到低排序"
        ),
        content=f"【简历】\n{resume_text[:RESUME_CHARS]}\n\n【候选岗位】\n{brief}",
        json_example=RECOMMEND_EXAMPLE,
        cfg=cfg or _default_cfg(),
    )

    by_id = {c["id"]: c for c in candidates}
    picks: list[dict] = []
    for raw in result.get("picks") or []:
        if not isinstance(raw, dict):
            continue
        job_id = str(raw.get("id") or "").strip()
        item = by_id.get(job_id)
        if item is None:
            continue    # 模型编了个不存在的编号，直接丢掉
        try:
            score = int(raw.get("score") or 0)
        except (TypeError, ValueError):
            score = 0

        # gaps 只允许是该岗位真实要求里的能力，防止模型自由发挥
        allowed = set(item["skills"])
        gaps = [
            str(g).strip() for g in (raw.get("gaps") or [])
            if str(g).strip() in allowed
        ][:3]

        picks.append({
            "id": job_id,
            "title": item["title"],
            "industry": item["industry"],
            "direction": item["direction"],
            "score": max(0, min(100, score)),
            "reason": (raw.get("reason") or "").strip(),
            "gaps": gaps,
            "skills": item["skills"],
            "similarity": item["similarity"],
        })

    picks.sort(key=lambda p: p["score"], reverse=True)
    return {"picks": picks[:top_n]}
