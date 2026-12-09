"""岗位库：一堆岗位画像，加一个 Chroma 向量检索。

早期是直接拿 20 条 JD 全文当语料，后来发现两个问题：
JD 是「某家公司某次招聘」的快照，下架就废了；而且公司介绍、福利待遇这些噪音
混在里面，向量化之后反而把真正有用的能力信号稀释掉了。

现在用的是岗位画像：岗位名、一句话定位、通用能力标签。这些算行业常识，
不会因为哪条 JD 下架而过期。要更新就改 backend/data/positions.json，然后重建索引。

文件里一条长这样：

    {
      "id": "ai_app",
      "title": "AI 应用开发工程师",
      "direction": "AI 应用",
      "level": "校招 / 初级",
      "summary": "把大模型能力接进业务系统，做 RAG、Agent、Prompt 落地",
      "skills": ["Python", "LLM API 调用", "Prompt 工程", ...],
      "source_jds": ["jd_01", "jd_03", ...]
    }

source_jds 只用来溯源，说明这个画像是从哪几条真实 JD 归纳出来的，不参与检索。
"""

from __future__ import annotations

import json
from contextlib import suppress
from pathlib import Path
from typing import Any

from app.services.embedding import embed_texts

DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
CHROMA_DIR = DATA_DIR / "chroma"
PROFILE_FILE = DATA_DIR / "positions.json"

COLLECTION = "positions"
# 用余弦距离：句向量只看方向不看长度，L2 会让标签多的岗位吃亏
COLLECTION_META = {"hnsw:space": "cosine"}


def _client() -> Any:
    """打开本地 Chroma 目录，不存在会自动建。

    chromadb 要 1 秒多才导入完，所以放在函数里：启动时不碰它，
    第一次真要用推荐功能了才付这个钱。
    """
    import chromadb

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return chromadb.PersistentClient(path=str(CHROMA_DIR))


def _collection(client: Any):
    """取岗位 collection；第一次创建时把距离度量定成 cosine。"""
    return client.get_or_create_collection(COLLECTION, metadata=COLLECTION_META)


def load_positions() -> list[dict]:
    """读岗位画像文件。文件不在就当空库，格式不对直接报错。"""
    if not PROFILE_FILE.exists():
        return []
    try:
        data = json.loads(PROFILE_FILE.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"positions.json 格式不对：{exc}") from exc
    if not isinstance(data, list):
        raise TypeError("positions.json 顶层必须是数组")

    items: list[dict] = []
    for raw in data:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if not title:
            continue
        skills = [str(s).strip() for s in (raw.get("skills") or []) if str(s).strip()]
        items.append({
            "id": str(raw.get("id") or title),
            "title": title,
            "industry": str(raw.get("industry") or ""),
            "direction": str(raw.get("direction") or ""),
            "level": str(raw.get("level") or ""),
            "summary": str(raw.get("summary") or ""),
            "skills": skills,
        })
    return items


def _embed_text(item: dict) -> str:
    """拼出拿去向量化的文本。

    不放 JD、不放公司、不放城市，只留「这岗位是干什么的 + 要什么能力」。
    """
    return f"{item['title']}\n{item['summary']}\n技能：{'、'.join(item['skills'])}"

def _cleanup_empty_segments() -> int:
    """清掉重建索引时留下的空 segment 目录。

    Chroma 每回 delete_collection 再重建都会留一个空 UUID 目录，建几次攒几个。
    不影响检索（向量和元数据都在 chroma.sqlite3 里），就是看着乱，顺手删掉。
    只删完全为空的，有文件的一概不碰：万一哪个版本真把索引写目录里，删了得重算。
    """
    removed = 0
    if not CHROMA_DIR.exists():
        return 0
    for path in CHROMA_DIR.iterdir():
        if not path.is_dir():
            continue
        try:
            if any(path.iterdir()):
                continue
            path.rmdir()
            removed += 1
        except OSError:
            # 目录正被占用（Windows 文件锁）或没权限，跳过即可
            continue
    return removed


def build_index(force: bool = False) -> dict:
    """把岗位画像灌进 Chroma。force=True 是清空重建，改完 positions.json 用这个。"""
    client = _client()
    items = load_positions()
    if not items:
        return {"count": 0, "message": "没读到岗位画像，检查 backend/data/positions.json"}

    if force:
        # collection 不存在时 delete 会抛，忽略即可，下面 get_or_create 会新建
        with suppress(Exception):
            client.delete_collection(COLLECTION)

    col = _collection(client)
    if col.count() >= len(items) and not force:
        return {"count": col.count(), "message": "索引已存在，跳过重建"}

    vectors = embed_texts([_embed_text(item) for item in items])
    col.add(
        ids=[item["id"] for item in items],
        documents=[_embed_text(item) for item in items],
        embeddings=vectors,
        metadatas=[
            {
                "title": item["title"],
                "industry": item["industry"],
                "direction": item["direction"],
                "level": item["level"],
                "summary": item["summary"],
                # Chroma 的 metadata 只收标量，列表要序列化成字符串
                "skills": json.dumps(item["skills"], ensure_ascii=False),
            }
            for item in items
        ],
    )
    _cleanup_empty_segments()
    return {"count": len(items), "message": f"已入库 {len(items)} 个岗位画像"}

def search(query: str, top_k: int = 8) -> list[dict]:
    """按语义相似度找岗位，库是空的话会先自动建一次索引。"""
    client = _client()
    col = _collection(client)
    if col.count() == 0:
        build_index()
        col = _collection(client)
        if col.count() == 0:
            return []

    vector = embed_texts([query])[0]
    res = col.query(query_embeddings=[vector], n_results=min(top_k, col.count()))

    out: list[dict] = []
    ids = (res.get("ids") or [[]])[0]
    metas = (res.get("metadatas") or [[]])[0]
    dists = (res.get("distances") or [[]])[0]
    for i, job_id in enumerate(ids):
        meta = metas[i] or {}
        dist = dists[i] if i < len(dists) else None
        try:
            skills = json.loads(meta.get("skills") or "[]")
        except json.JSONDecodeError:
            skills = []
        out.append({
            "id": job_id,
            "title": meta.get("title") or job_id,
            "industry": meta.get("industry") or "",
            "direction": meta.get("direction") or "",
            "level": meta.get("level") or "",
            "summary": meta.get("summary") or "",
            "skills": skills,
            # cosine 距离 = 1 - 相似度，换算回来方便人看
            "similarity": round(1 - dist, 4) if dist is not None else None,
        })
    return out
