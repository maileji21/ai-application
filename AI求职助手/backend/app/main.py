from fastapi import FastAPI

app = FastAPI(title="AI求职助手")
@app.get("/health")
def health() -> dict:
    """健康检查：部署后 Docker / 云平台靠它确认服务活着。"""
    return {"status": "ok"}