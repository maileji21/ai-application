"""简历和 JD 的匹配接口。

路由只管收文件、抽文本、拼响应，判定全在 services 里。
这样线上接口和离线评测脚本跑的是同一套代码，评测分数才算数。
"""

from __future__ import annotations

import re

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.config import LLM_MODEL
from app.llm_catalog import LLMConfig, build_config
from app.schemas.match import (
    ErrorResponse,
    MatchMeta,
    MatchResponse,
    RequirementItem,
)
from app.services import cache, jobs
from app.services.resume import read_resume
from app.services.streaming import sse

router = APIRouter(prefix="/api", tags=["match"])


# JD 少于 20 个字基本是误操作（粘错了、只粘了个标题），直接挡住
MIN_JD_LENGTH = 20
# 各家限流的报错长这样，命中就返回 503 让用户稍等，别当成代码错误
RATE_LIMIT_HINTS = ("429", "1302", "1305", "速率限制", "访问量过大")


def _band(score: int) -> str:
    """分数换档位，比如 72 分是「65-84」。"""
    if score >= 85:
        return "85-100"
    if score >= 65:
        return "65-84"
    if score >= 40:
        return "40-64"
    return "0-39"


def _decision(score: int) -> str:
    """分数换一句人话。

    模型打分本身有 ±10 分左右的抖动，把「72 分」摆给用户看是假精确，
    说「可以试试」反而实在。
    """
    if score >= 65:
        return "推荐投递"
    if score >= 40:
        return "可以试试"
    return "不建议"


def _normalize(text: str) -> str:
    """去掉空白和首尾标点，用来做宽松一点的比对。

    模型抄原文经常多个句号或者换行，死板地对字符串会把它冤枉成「编造」。
    """
    return re.sub(r"\s+", "", text).strip("。，；：、.,;:")


def _is_verified(excerpt: str, source: str) -> bool:
    """这句摘录能不能在原文里找到。空白差异不算，别的得一模一样。"""
    if not excerpt or not source:
        return False
    return _normalize(excerpt) in _normalize(source)


def _to_response(
    result: dict,
    elapsed_ms: int,
    resume_text: str,
    jd_text: str,
    model_name: str,
    cached: bool = False,
) -> MatchResponse:
    """把模型输出转成给前端的响应，顺手核对每条摘录。

    命中看简历，缺口看 JD，核不过的标 verified=False，前端灰着显示，
    至少让人看得见哪句可能是编的。
    """
    if "raw" in result:
        raise HTTPException(status_code=502, detail="模型输出无法解析，请重试一次")

    requirements = result.get("requirements") or []
    if not requirements:
        raise HTTPException(status_code=502, detail="模型未返回逐条判定，请重试一次")

    score = result.get("score")
    if not isinstance(score, int):
        raise HTTPException(status_code=502, detail="模型未返回有效分数，请重试一次")

    hits: list[RequirementItem] = []
    gaps: list[RequirementItem] = []
    for req in requirements:
        no = req.get("no")
        evidence = (req.get("evidence") or "").strip()
        if not isinstance(no, int) or not evidence:
            continue  # 残缺条目直接扔，别让脏数据混进页面
        is_hit = req.get("verdict") == "hit"
        # 命中的去简历里找原话，缺口的去 JD 里找
        source = resume_text if is_hit else jd_text
        item = RequirementItem(no=no, text=evidence, verified=_is_verified(evidence, source))
        (hits if is_hit else gaps).append(item)

    unverified = sum(1 for item in (*hits, *gaps) if not item.verified)
    return MatchResponse(
        score=score,
        band=_band(score),
        decision=_decision(score),
        direction_ok=bool(result.get("direction_ok", True)),
        summary=(result.get("summary") or "").strip() or "模型未给出总结",
        hits=hits,
        gaps=gaps,
        meta=MatchMeta(model=model_name, elapsed_ms=elapsed_ms, unverified_count=unverified,
                       cached=cached),
    )


async def _prepare(
    jd_text: str,
    file: UploadFile | None,
    resume_text: str | None,
    provider: str | None,
    model: str | None,
    api_key: str | None,
    base_url: str | None,
) -> tuple[str, LLMConfig | None, str]:
    """校验参数、拼模型配置、读简历。整块和流式两个入口共用。"""
    if len(jd_text.strip()) < MIN_JD_LENGTH:
        raise HTTPException(status_code=400, detail="JD 内容过短，请粘贴完整的职位描述")

    try:
        cfg = build_config(provider, model, api_key, base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    resume = await read_resume(file, resume_text)
    return resume, cfg, cfg.model if cfg else LLM_MODEL


@router.post(
    "/match",
    response_model=MatchResponse,
    responses={400: {"model": ErrorResponse}, 502: {"model": ErrorResponse}, 503: {"model": ErrorResponse}},
    summary="简历与 JD 匹配打分",
)
async def match_resume(
    jd_text: str = Form(..., description="职位描述原文"),
    file: UploadFile | None = File(None, description="简历文件，PDF 或 DOCX"),  # noqa: B008
    resume_text: str | None = Form(None, description="或直接粘贴简历纯文本"),
    provider: str | None = Form(None, description="模型来源，不填用默认"),
    model: str | None = Form(None, description="模型名，不填用该来源的第一个"),
    api_key: str | None = Form(None, description="用户自己的 API Key，不填用服务端默认"),
    base_url: str | None = Form(None, description="接口地址，custom 来源必填"),
) -> MatchResponse:
    """对一份简历和一段 JD 逐条比对，返回分数、档位和缺什么。

    简历传文件或者直接粘文本都行，两个至少给一个。
    """
    resume, cfg, model_name = await _prepare(
        jd_text, file, resume_text, provider, model, api_key, base_url
    )
    return await _wait_for_job(resume, jd_text, cfg, model_name)


async def _wait_for_job(
    resume: str, jd_text: str, cfg: LLMConfig | None, model_name: str
) -> MatchResponse:
    """拿一个匹配任务（没有就新起），等它算完再回。

    任务跑在独立线程里，所以就算请求中途断了，结果也照样会算完并进缓存。
    """
    key = cache.make_key("match", model_name, resume, jd_text)
    hit = cache.get(key)
    if hit is not None:
        return _to_response(hit, 0, resume, jd_text, model_name, cached=True)

    job = jobs.get_or_start(resume, jd_text, cfg, model_name)
    await run_in_threadpool(job.wait_done, 300)

    snap = job.snapshot()
    if snap["error"]:
        detail = snap["error"]
        if any(hint in detail for hint in RATE_LIMIT_HINTS):
            raise HTTPException(status_code=503, detail="模型繁忙，请稍后重试")
        raise HTTPException(status_code=502, detail=detail[:200])
    if snap["result"] is None:
        raise HTTPException(status_code=502, detail="模型输出无法解析，请重试一次")

    return _to_response(snap["result"], snap["elapsed_ms"], resume, jd_text, model_name)


def _match_events(job: jobs.MatchJob):
    """盯着任务跑，进度一变就往前端推一帧。

    页面断开只是这个生成器停了，任务本身在自己的线程里照跑。
    回头发一次同样的请求，会挂到同一个任务上，接着看进度。
    """
    seen = -1
    yield sse("stage", {"stage": "model", "elapsed_ms": job.snapshot()["elapsed_ms"]})

    while True:
        snap = job.snapshot()
        if snap["items"] > seen:
            seen = snap["items"]
            # 带上服务端算的真实耗时：前端页面重开过也能把秒表对回去
            yield sse("progress", {"items": seen, "elapsed_ms": snap["elapsed_ms"]})

        if snap["done"]:
            if snap["error"]:
                yield sse("error", {"message": snap["error"]})
            elif snap["result"] is None:
                yield sse("error", {"message": "模型输出无法解析，请重试一次"})
            else:
                try:
                    response = _to_response(
                        snap["result"], snap["elapsed_ms"], job.resume, job.jd_text, job.model_name
                    )
                except HTTPException as exc:
                    yield sse("error", {"message": exc.detail})
                    return
                yield sse("result", response.model_dump())
            return

        # 没新进展就等一会儿，顺便发个心跳，免得中间代理把连接当死链接掐掉
        job.wait_change(seen, timeout=8)
        yield sse("ping", {"elapsed_ms": snap["elapsed_ms"]})


def _cached_result(response: MatchResponse):
    """缓存命中：不用起任务，直接给一帧结果。"""
    yield sse("result", response.model_dump())


@router.post("/match/stream", summary="简历与 JD 匹配打分（边算边报进度）")
async def match_stream(
    jd_text: str = Form(..., description="职位描述原文"),
    file: UploadFile | None = File(None, description="简历文件，PDF 或 DOCX"),  # noqa: B008
    resume_text: str | None = Form(None, description="或直接粘贴简历纯文本"),
    provider: str | None = Form(None, description="模型来源，不填用默认"),
    model: str | None = Form(None, description="模型名，不填用该来源的第一个"),
    api_key: str | None = Form(None, description="用户自己的 API Key，不填用服务端默认"),
    base_url: str | None = Form(None, description="接口地址，custom 来源必填"),
):
    """跟 /match 一样，只是把过程实时吐出来。

    事件顺序：stage（开始）→ progress（写了几条判定，可能多次）→ result / error，
    中间没动静的时候每 8 秒一个 ping 心跳。
    页面跳走、请求断掉都不影响后台任务，回来再请求一次就能接上。
    """
    resume, cfg, model_name = await _prepare(
        jd_text, file, resume_text, provider, model, api_key, base_url
    )

    key = cache.make_key("match", model_name, resume, jd_text)
    hit = cache.get(key)
    if hit is not None:
        events = _cached_result(_to_response(hit, 0, resume, jd_text, model_name, cached=True))
    else:
        events = _match_events(jobs.get_or_start(resume, jd_text, cfg, model_name))

    return StreamingResponse(
        events,
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
