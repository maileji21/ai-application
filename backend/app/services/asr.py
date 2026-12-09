"""把录音转成文字。

用智谱的 glm-asr-2512：和聊天模型共用一个 key，不用再注册一家；0.06 元一分钟，
一局面试（5 题，每题二十来秒）大概一毛钱；接口就是标准 multipart 上传，不用装 SDK。

音频只在内存里过一遍，不落盘。录音算个人信息，转完就丢，库里只存文字。
"""

from __future__ import annotations

import httpx

from app.config import ASR_MODEL, LLM_API_KEY

ASR_URL = "https://open.bigmodel.cn/api/paas/v4/audio/transcriptions"

# 转写是同步接口，60 秒足够 2 分钟音频；再长说明网络或服务有问题，早点报错
TIMEOUT = 60.0

# 2 分钟 16k 单声道 16bit 的 WAV 约 3.8MB，留一倍余量
MAX_BYTES = 8 * 1024 * 1024

# 按后缀给 Content-Type：部分网关会校验，给错了直接 400
_MIME = {
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".webm": "audio/webm",
    ".ogg": "audio/ogg",
}


class ASRError(Exception):
    """转写失败。message 已经翻成人话，能直接给用户看。"""


def _friendly(status: int, body: str) -> str:
    """把接口状态码翻成人话，别把原始 JSON 甩给用户。"""
    if status in (401, 403):
        return "转写失败：API Key 无效或没有语音模型权限"
    if status == 413:
        return "录音太长了，请控制在 2 分钟以内"
    if status == 429:
        return "转写请求太频繁，请稍等一下再试"
    return f"转写失败（HTTP {status}）"


def transcribe(audio: bytes, filename: str = "answer.wav", api_key: str = "") -> str:
    """把一段音频转成文字。api_key 不传就用服务端的。"""
    key = (api_key or LLM_API_KEY or "").strip()
    if not key:
        raise ASRError("没有可用的转写 key（环境变量 LLM_API_KEY 为空）")
    if not audio:
        raise ASRError("录音是空的，请重新录一次")
    if len(audio) > MAX_BYTES:
        raise ASRError("录音太长了，请控制在 2 分钟以内")

    suffix = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ".wav"
    mime = _MIME.get(suffix, "audio/wav")

    try:
        resp = httpx.post(
            ASR_URL,
            headers={"Authorization": f"Bearer {key}"},
            data={"model": ASR_MODEL},
            files={"file": (filename, audio, mime)},
            timeout=TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise ASRError(f"转写请求失败：{type(exc).__name__}") from exc

    if resp.status_code != 200:
        raise ASRError(_friendly(resp.status_code, resp.text))

    # 各家返回结构不完全一样，这里兼容两种常见的写法
    try:
        data = resp.json()
    except ValueError as exc:
        raise ASRError("转写返回的不是 JSON") from exc

    text = data.get("text") or (data.get("data") or {}).get("text") or ""
    text = str(text).strip()
    if not text:
        raise ASRError("没听清，请再说一遍")
    return text
