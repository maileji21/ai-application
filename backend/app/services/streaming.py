"""流式输出用到的小工具：拼 SSE 帧、从没写完的 JSON 里抠字段。"""

from __future__ import annotations

import json
import re


def sse(event: str, data: dict) -> str:
    """拼一个 SSE 帧。

    格式就是一行 event、一行 data、再一个空行。data 里不能有真换行，
    json.dumps 会把换行转义成 \\n，正好符合要求。
    """
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def partial_field(buffer: str, name: str) -> str:
    """从还没写完的 JSON 里抠一个字符串字段，抠到哪算哪。

    模型是一块一块吐 token 的，等整个 JSON 写完再显示，用户就得干等几十秒。
    这里用正则盯住 "name": "..." 这一段，值还差个右引号也能先拿出来。
    """
    match = re.search(rf'"{re.escape(name)}"\s*:\s*"((?:[^"\\]|\\.)*)', buffer)
    if not match:
        return ""
    raw = match.group(1)
    try:
        return json.loads(f'"{raw}"')
    except json.JSONDecodeError:
        # 刚写一半，转义还没闭合，先把能看的原样给出去
        return raw


def count_items(buffer: str, marker: str = '"verdict"') -> int:
    """数一下模型已经写了几条判定，用来做「第 3/5 条」这种进度。"""
    return buffer.count(marker)
