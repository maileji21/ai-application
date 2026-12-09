"""FastAPI 入口。

页面挂在根路径，接口在 /api 下面。得先注册路由、再把静态目录挂到 "/"，
不然 /api/* 会被静态文件抢走。
"""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.routers import interview as interview_router
from app.routers import llm as llm_router
from app.routers import match as match_router
from app.routers import recommend as recommend_router
from app.services.store import init_db


@asynccontextmanager
async def lifespan(app: FastAPI):
    """启动时建库建表，已经有了就跳过。"""
    init_db()
    yield


app = FastAPI(title="AI求职助手", version="0.2.0", lifespan=lifespan)

# 放行跨域：本地调试时页面可能从别的端口访问，同源部署之后可以收紧
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(match_router.router)
app.include_router(interview_router.router)
app.include_router(llm_router.router)
app.include_router(recommend_router.router)


# 页面改了要立刻看到。StaticFiles 默认不发 Cache-Control，浏览器就自己猜缓存多久，
# 表现是重开页面还是旧版、刷新一下才对。
# no-cache 不是不缓存，是每次用之前问一句服务端：没变就返回 304，很快。
_NO_CACHE_SUFFIX = (".html", ".js", ".css", ".json")


@app.middleware("http")
async def disable_stale_cache(request, call_next):
    response = await call_next(request)
    path = request.url.path
    if path == "/" or path.endswith(_NO_CACHE_SUFFIX):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response


@app.get("/health")
def health() -> dict:
    """健康检查，Docker 和云平台靠它判断服务死没死。"""
    return {"status": "ok"}


STATIC_DIR = Path(__file__).resolve().parent / "static"
if STATIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
