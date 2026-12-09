async def synthesize(text: str, voice: str = "zh-CN-YunjianNeural") -> bytes:
    """把文字合成为 mp3 音频，返回字节流。

    edge-tts 要 0.4 秒才导入得完，放函数里，启动时不为它买单。
    """
    import edge_tts

    communicate = edge_tts.Communicate(text, voice, rate="-8%", pitch="-3Hz")
    audio = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio.extend(chunk["data"])
    return bytes(audio)