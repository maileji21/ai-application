"""模型选择接口：给前端下拉框喂数据、测试用户填的 key 能不能用。"""

from fastapi import APIRouter, HTTPException
from starlette.concurrency import run_in_threadpool

from app.llm_catalog import (
    DEFAULT_MODEL,
    DEFAULT_PROVIDER,
    PROVIDERS,
    build_config,
    build_config_for_probe,
)
from app.schemas.llm import (
    LLMModelsRequest,
    LLMModelsResponse,
    LLMTestRequest,
    LLMTestResponse,
)
from app.services.llm import default_config, list_models, test_connection

router = APIRouter(prefix="/api/llm", tags=["llm"])


@router.get("/catalog", summary="可选的模型来源与模型清单")
async def get_catalog() -> dict:
    """前端靠它渲染「来源」和「模型」两个下拉框。

    只给展示用得上的字段，key 一个都不往外带。
    """
    return {
        "providers": {
            name: {
                "label": item["label"],
                "models": item["models"],
                "allow_custom_base": item["allow_custom_base"],
                "note": item["note"],
            }
            for name, item in PROVIDERS.items()
        },
        "default_provider": DEFAULT_PROVIDER,
        "default_model": DEFAULT_MODEL,
    }


@router.post("/test", response_model=LLMTestResponse, summary="测试模型配置是否可用")
async def test(req: LLMTestRequest) -> LLMTestResponse:
    """发一个最小请求，看 key、地址、模型名能不能配上套。

    这里和正式调用走的是同一个 build_config，所以「测试通过」基本就等于正式请求也能过。
    """
    try:
        cfg = build_config(req.provider, req.model, req.api_key, req.base_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if cfg is None:
        # schema 已要求 key 非空，这里是兜底，避免静默回落到平台默认模型
        raise HTTPException(status_code=400, detail="请填写 API Key")

    # 测试也是网络请求，必须丢线程池，别堵事件循环
    result = await run_in_threadpool(test_connection, cfg)
    return LLMTestResponse(**result)


@router.post("/models", response_model=LLMModelsResponse, summary="拉取该平台当前可用的模型名")
async def fetch_models(req: LLMModelsRequest) -> LLMModelsResponse:
    """问平台要一份最新的模型清单。

    各家模型名改得勤：Kimi 的 moonshot-v1 整个下线，DeepSeek 也换过版本号，
    写死在代码里的名单迟早过期，所以留个按钮让前端随时问一次。
    平台不给这个接口的，回 ok=False，前端接着用内置名单。
    """
    try:
        cfg = build_config_for_probe(req.provider, req.api_key, req.base_url)
    except ValueError as exc:
        # 平台默认来源（智谱）由服务端代付，没填 key 也能问一下有哪些模型
        if req.provider == DEFAULT_PROVIDER and not (req.api_key or "").strip():
            cfg = default_config()
        else:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    result = await run_in_threadpool(list_models, cfg)
    return LLMModelsResponse(**result)
