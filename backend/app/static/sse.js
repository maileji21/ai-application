/**
 * 读服务端推过来的 SSE。
 *
 * 没用 EventSource：它只能发 GET，而我们的接口要带表单和 JSON。
 * 所以自己用 fetch + ReadableStream 解一下，格式就「event 一行、data 一行、空行结束」。
 *
 * 用法：
 *   SSE.post('/api/match/stream', { body: form }, {
 *     stage: (d) => {},     // 阶段变化
 *     progress: (d) => {},  // 中间进度
 *     result: (d) => {},    // 拿到最终结果
 *     error: (d) => {},     // 服务端报错
 *   }).catch((err) => { ... });
 *
 * 拿不到流（老浏览器、接口不存在、服务端没按流式返回）时，抛出的错误带
 * needsFallback = true，调用方可以退回普通的整块接口。
 */
(function () {
  function parseFrame(frame) {
    let event = 'message';
    const dataLines = [];
    for (const line of frame.split('\n')) {
      if (line.startsWith('event:')) event = line.slice(6).trim();
      else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
    }
    if (!dataLines.length) return null;
    try {
      return { event, data: JSON.parse(dataLines.join('\n')) };
    } catch (err) {
      return null;   // 半截的帧，丢掉，下一帧会重新对齐
    }
  }

  async function post(url, options, handlers) {
    const resp = await fetch(url, { method: 'POST', ...options });

    if (!resp.ok) {
      const data = await resp.json().catch(() => ({}));
      const err = new Error(data.detail || `请求失败（${resp.status}）`);
      // 接口不存在，多半是服务端还是老版本，让调用方走整块接口
      if (resp.status === 404 || resp.status === 405) err.needsFallback = true;
      throw err;
    }
    if (!resp.body) {
      const err = new Error('这个浏览器不支持流式读取');
      err.needsFallback = true;
      throw err;
    }

    const reader = resp.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let cut;
      while ((cut = buffer.indexOf('\n\n')) >= 0) {
        const frame = buffer.slice(0, cut);
        buffer = buffer.slice(cut + 2);
        const parsed = parseFrame(frame);
        if (parsed && handlers[parsed.event]) handlers[parsed.event](parsed.data);
      }
    }
  }

  window.SSE = { post };
})();
