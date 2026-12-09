"""模拟面试接口：开场、答题、出报告、翻历史。

报告只在第一次生成的时候调模型，之后都读缓存。
"""

from fastapi import APIRouter, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool

from app.llm_catalog import build_config
from app.schemas.interview import (
    ASRResponse,
    InterviewDetail,
    InterviewHistoryItem,
    InterviewProgress,
    InterviewReplyRequest,
    InterviewReplyResponse,
    InterviewReport,
    InterviewStartResponse,
)
from app.services.asr import ASRError, transcribe
from app.services.interview import build_report, create_session, handle_answer, handle_answer_steps
from app.services.llm import LLMError
from app.services.resume import read_resume
from app.services.store import (
    list_sessions,
    load_report,
    load_session,
    save_report,
)
from app.services.streaming import partial_field, sse
from app.services.tts import synthesize

router = APIRouter(prefix="/api/interview", tags=["interview"])


@router.post("/start", response_model=InterviewStartResponse, summary="开始一场模拟面试")
async def start_interview(
    jd_text: str = Form(..., description="职位描述原文"),
    file: UploadFile | None = File(None, description="简历文件，PDF 或 DOCX"),  # noqa: B008
    resume_text: str | None = Form(None, description="或直接粘贴简历文本"),
    provider: str | None = Form(None, description="模型来源，不填用默认"),
    model: str | None = Form(None, description="模型名，不填用该来源的第一个"),
    api_key: str | None = Form(None, description="用户自己的 API Key，不填用服务端默认"),
    base_url: str | None = Form(None, description="接口地址，custom 来源必填"),
) -> InterviewStartResponse:
    """开一场面试，返回会话编号和第一题。

    模型配置就在这传一次、存进会话，后面 /reply 和 /report 直接接着用。
    """
    if len(jd_text.strip()) < 20:
        raise HTTPException(status_code=400, detail="JD 内容过短")

    try:
        cfg = build_config(provider, model, api_key, base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    resume = await read_resume(file, resume_text)
    try:
        session = await run_in_threadpool(create_session, jd_text, resume, 5, cfg)
    except LLMError as exc:
        # key 填错的话这儿会收到 401。LLMError 的 message 打过码，能直接给用户看
        raise HTTPException(status_code=502, detail=f"模型调用失败：{exc}") from exc
    return InterviewStartResponse(
        session_id=session["session_id"],
        reply=session["current_question"],  # 第一题是模型现出的，不是写死的
        progress=InterviewProgress(current=1, total=session["total"]),
        phase="asking",
    )


async def _load_reply_session(payload: InterviewReplyRequest) -> dict:
    """读会话、把这一轮要用的模型配置准备好。整块和流式两个入口共用。"""
    session = await run_in_threadpool(load_session, payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if session["phase"] == "done":
        raise HTTPException(status_code=400, detail="这场面试已经结束")

    # 库里不存 key。前端这次带了就用新的，没带就沿用库里记的来源和模型
    try:
        cfg = build_config(payload.provider, payload.model, payload.api_key, payload.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if cfg is not None:
        session["llm_cfg"] = cfg
    elif session["llm_cfg"] is not None and session["llm_cfg"].provider != "zhipu":
        # 库里只有来源和模型名，没 key。别的厂商没法拿平台默认 key 顶上
        raise HTTPException(
            status_code=400,
            detail="这场面试是服务重启前开的，继续答题请重新填写 API Key",
        )
    return session


@router.post("/reply", response_model=InterviewReplyResponse, summary="提交一轮回答")
async def reply(payload: InterviewReplyRequest) -> InterviewReplyResponse:
    """交这一轮的回答，返回面试官下一句。

    会话每次都从库里读，所以服务重启过也能接着答。
    """
    session = await _load_reply_session(payload)
    try:
        result = await run_in_threadpool(handle_answer, session, payload.answer)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=f"模型调用失败：{exc}") from exc
    return InterviewReplyResponse(**result)


def _reply_events(session: dict, answer: str):
    """流式版的答题：把模型写的下一题逐字发出去，最后给完整结果。"""
    buffer: list[str] = []
    shown = ""
    result = None
    yield sse("stage", {"stage": "scoring"})

    try:
        for kind, payload in handle_answer_steps(session, answer):
            if kind == "delta":
                buffer.append(payload)
                text = partial_field("".join(buffer), "next_question")
                if len(text) > len(shown):
                    shown = text
                    yield sse("delta", {"text": text})
            elif kind == "saved":
                result = payload
    except LLMError as exc:
        yield sse("error", {"message": str(exc)})
        return

    if result is None:
        yield sse("error", {"message": "模型输出无法解析，请重试一次"})
        return
    yield sse("result", result)


@router.post("/reply/stream", summary="提交一轮回答（下一题逐字返回）")
async def reply_stream(payload: InterviewReplyRequest):
    """跟 /reply 一样，只是面试官下一句边生成边发。

    事件顺序：stage → delta（可能有多次，只有 next_question 的文本）→ result / error。
    delta 里的文本是不断变长的前缀，前端直接覆盖显示就行。
    """
    session = await _load_reply_session(payload)
    return StreamingResponse(
        _reply_events(session, payload.answer),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/report", response_model=InterviewReport, summary="获取面试报告")
async def get_report(
    session_id: str = Query(..., min_length=1, description="面试会话编号"),
) -> InterviewReport:
    """取整场报告：逐题回顾、总分、建议。

    出报告要调一次模型，所以第一次生成完就存库，之后直接读缓存，
    刷新页面不会重复花钱。
    """
    session = await run_in_threadpool(load_session, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    if not session["asked"]:
        raise HTTPException(status_code=400, detail="还没有任何回答")

    cached = await run_in_threadpool(load_report, session_id)
    if cached:
        return InterviewReport(**cached)

    try:
        report = await run_in_threadpool(build_report, session)
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=f"模型调用失败：{exc}") from exc
    await run_in_threadpool(save_report, session_id, report)
    return InterviewReport(**report)


@router.get("/history", response_model=list[InterviewHistoryItem], summary="历史面试列表")
async def history(
    limit: int = Query(20, ge=1, le=100, description="最多返回几条"),
) -> list[InterviewHistoryItem]:
    """按更新时间倒序排最近的几场，页面左边那个历史列表就是它。"""
    items = await run_in_threadpool(list_sessions, limit)
    return [InterviewHistoryItem(**item) for item in items]


@router.get("/detail", response_model=InterviewDetail, summary="面试详情（用于恢复答题）")
async def detail(
    session_id: str = Query(..., min_length=1, description="面试会话编号"),
) -> InterviewDetail:
    """取一场面试的完整状态，前端靠它把答过的题还原出来，接着往下问。"""
    session = await run_in_threadpool(load_session, session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    return InterviewDetail(
        session_id=session["session_id"],
        jd_text=session["jd_text"],
        resume_text=session["resume_text"],
        total=session["total"],
        current=session["current"],
        asked=session["asked"],
        phase=session["phase"],
        current_question=session["current_question"],
        current_kind=session["current_kind"],
    )


@router.get("/tts", summary="把文字转成语音")
async def text_to_speech(text: str = Query(..., min_length=1, max_length=100)):
    audio = await synthesize(text)
    return Response(content=audio, media_type="audio/mpeg")


@router.post("/asr", response_model=ASRResponse, summary="把录音转成文字")
async def speech_to_text(
    file: UploadFile = File(..., description="录音文件，wav / mp3 / m4a / webm"),  # noqa: B008
    api_key: str | None = Form(None, description="智谱 API Key，不填用服务端默认"),
) -> ASRResponse:
    """把这一轮的录音转成文字。

    只转文字，不落盘：音频读进内存，转完就丢。
    打分还是走原来的文字链路，前端把文字填进输入框，用户自己看一眼再提交，
    识别错个字也不会悄悄影响分数。
    """
    audio = await file.read()
    if not audio:
        raise HTTPException(status_code=400, detail="录音是空的，请重新录一次")

    try:
        text = await run_in_threadpool(
            transcribe, audio, file.filename or "answer.wav", api_key or ""
        )
    except ASRError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return ASRResponse(text=text)
