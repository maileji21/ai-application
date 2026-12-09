"""岗位推荐接口。

先向量召回一批候选，再让模型在里面排序、写理由。
"""

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from starlette.concurrency import run_in_threadpool

from app.llm_catalog import DEFAULT_MODEL, build_config
from app.schemas.recommend import IndexResponse, RecommendResponse
from app.services import cache
from app.services.embedding import EmbeddingError
from app.services.llm import LLMError
from app.services.positions import build_index
from app.services.recommend import recommend
from app.services.resume import read_resume

router = APIRouter(prefix="/api/recommend", tags=["recommend"])


@router.post("", response_model=RecommendResponse, summary="按简历推荐岗位")
async def recommend_positions(
    file: UploadFile | None = File(None, description="简历文件，PDF 或 DOCX"),  # noqa: B008
    resume_text: str | None = Form(None, description="或直接粘贴简历文本"),
    provider: str | None = Form(None, description="模型来源，不填用默认"),
    model: str | None = Form(None, description="模型名"),
    api_key: str | None = Form(None, description="用户自己的 API Key"),
    base_url: str | None = Form(None, description="接口地址，custom 来源必填"),
    top_n: int = Form(5, description="返回几条推荐"),
) -> RecommendResponse:
    """把简历向量化，从岗位库里召回相近岗位，再由模型排序给理由。"""
    if top_n < 1 or top_n > 10:
        raise HTTPException(status_code=400, detail="top_n 要在 1-10 之间")

    try:
        cfg = build_config(provider, model, api_key, base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    resume = await read_resume(file, resume_text)
    if not resume.strip():
        raise HTTPException(status_code=400, detail="简历内容为空")

    # 推荐一次要一两分钟，同一份简历、同一个模型、同一个 top_n 没必要重算
    cache_key = cache.make_key("recommend", cfg.model if cfg else DEFAULT_MODEL, resume, top_n)
    hit = cache.get(cache_key)
    if hit is not None:
        return RecommendResponse(**hit)

    try:
        result = await run_in_threadpool(recommend, resume, top_n, cfg)
    except EmbeddingError as exc:
        raise HTTPException(status_code=502, detail=f"向量化失败：{exc}") from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=f"模型调用失败：{exc}") from exc
    cache.put(cache_key, result)
    return RecommendResponse(**result)


@router.post("/index", response_model=IndexResponse, summary="重建岗位向量索引")
async def rebuild_index(
    force: bool = Form(False, description="true 表示清空重建"),
) -> IndexResponse:
    """把岗位画像重新灌进 Chroma。

    平时不用管：第一次推荐的时候会自动建。改了岗位库或者想换向量模型，才手动重建。
    """
    try:
        result = await run_in_threadpool(build_index, force)
    except EmbeddingError as exc:
        raise HTTPException(status_code=502, detail=f"向量化失败：{exc}") from exc
    # 岗位库变了，之前缓存的推荐结果就不能用了
    cache.clear()
    return IndexResponse(**result)
