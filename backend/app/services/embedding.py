"""文本向量化，调智谱的 embedding-3。

没用 Chroma 自带的向量模型：那个默认模型第一次用要下几百 MB，
离线或者网络差的时候直接卡死。智谱这个走已有的 key，中文效果也更好。
"""

from __future__ import annotations

import httpx

from app.config import LLM_API_KEY

EMBED_URL = "https://open.bigmodel.cn/api/paas/v4/embeddings"
EMBED_MODEL = "embedding-3"
EMBED_BATCH = 32   # 一次最多送这么多条，避免请求体过大
TIMEOUT = 60


class EmbeddingError(Exception):
    """向量化失败，message 可直接展示给用户。"""


def embed_texts(texts: list[str]) -> list[list[float]]:
    """批量转向量，返回等长的 2048 维向量。空串会换成空格，接口不认空输入。"""
    if not texts:
        return []

    key = (LLM_API_KEY or "").strip()
    if not key:
        raise EmbeddingError("没有可用的 embedding key（环境变量 LLM_API_KEY 为空）")

    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH):
        batch = [t.strip() or " " for t in texts[start:start + EMBED_BATCH]]
        try:
            resp = httpx.post(
                EMBED_URL,
                headers={"Authorization": f"Bearer {key}"},
                json={"model": EMBED_MODEL, "input": batch},
                timeout=TIMEOUT,
            )
        except httpx.HTTPError as exc:
            raise EmbeddingError(f"向量化请求失败：{type(exc).__name__}") from exc

        if resp.status_code != 200:
            raise EmbeddingError(f"向量化失败（{resp.status_code}）")

        data = resp.json().get("data") or []
        if len(data) != len(batch):
            raise EmbeddingError("向量化返回条数与输入不一致")
        # 接口可能乱序返回，按 index 排回去，保证向量和文本一一对应
        data.sort(key=lambda item: item.get("index", 0))
        vectors.extend(item["embedding"] for item in data)

    return vectors
