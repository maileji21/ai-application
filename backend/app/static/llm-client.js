/**
 * 模型设置面板，两个页面共用一份配置。
 *
 * 用起来就三步：页面里放个 <div id="llmPanel"></div>，引这个文件，
 * 发请求前调一下 LLM.appendTo(formData)。不放那个 div 也行，下面的 API 照样能用。
 *
 * 配置存在 localStorage，所以在匹配页设一次，面试页也认。
 */
(function () {
  const STORE = 'app_llm_setting';
  const MODEL_STORE = 'app_llm_models';   // 拉取到的模型清单缓存，按「来源@地址」分开存
  const CUSTOM = '__custom__';   // 模型下拉里「自定义模型名」的哨兵值
  let catalog = null;
  let panel = null;

  const CSS = `
  .llm-card { border: 1px solid #e5e8ec; border-radius: 14px; background: #fff; padding: 18px 20px; margin-top: 16px; }
  .llm-head { display: flex; align-items: baseline; justify-content: space-between; margin-bottom: 14px; }
  .llm-head h2 { font-size: 15px; font-weight: 700; margin: 0; color: #1f2328; }
  .llm-note { font-size: 12.5px; color: #8b949e; }
  .llm-row { display: flex; gap: 10px; align-items: center; margin-bottom: 10px; flex-wrap: wrap; }
  .llm-row > select { flex: 1; min-width: 180px; }
  .llm-body input, .llm-body select, .llm-row select {
    width: 100%; padding: 10px 12px; font-family: inherit; font-size: 14px;
    border: 1px solid #e5e8ec; border-radius: 10px; color: #1f2328; background: #fff;
  }
  .llm-body input:focus, .llm-body select:focus, .llm-row select:focus {
    outline: 2px solid #cfe0ff; border-color: #2f6feb;
  }
  .llm-body input + input { margin-top: 10px; }
  .llm-hint { font-size: 12.5px; color: #8b949e; line-height: 1.7; }
  /* 每个输入框上面都有名字：只靠 placeholder 的话，一填内容就看不见提示了 */
  .llm-label {
    margin: 14px 0 6px; text-indent: 0; font-size: 12.5px; font-weight: 600;
    color: #57606a; line-height: 1.4;
  }
  .llm-test {
    appearance: none; border: 1px solid #2f6feb; background: #f2f6ff; color: #2f6feb;
    font-size: 13px; font-weight: 600; padding: 7px 14px; border-radius: 8px; cursor: pointer;
  }
  .llm-test:disabled { opacity: .6; cursor: default; }
  .llm-result { font-size: 13px; color: #8b949e; word-break: break-all; }
  .llm-result.ok { color: #1a7f37; }
  .llm-result.fail { color: #c62828; }
  .llm-keyrow { display: flex; gap: 8px; align-items: center; }
  .llm-keyrow input { flex: 1; }
  .llm-eye, .llm-fetch {
    flex: none; border: 1px solid #e5e8ec; background: #f6f8fa; color: #57606a;
    font-size: 12px; padding: 10px 12px; border-radius: 10px; cursor: pointer;
    white-space: nowrap;
  }
  .llm-eye:hover, .llm-fetch:hover { background: #eef1f4; }
  .llm-eye:disabled, .llm-fetch:disabled { opacity: .55; cursor: default; }
  .llm-link {
    border: none; background: none; color: #8b949e; font-size: 12.5px;
    padding: 0 0 0 4px; cursor: pointer; text-decoration: underline;
  }
  .llm-link:hover { color: #2f6feb; }
  .llm-example { font-size: 12px; color: #8b949e; margin: -2px 0 8px; line-height: 1.6; }
  .llm-notice {
    margin-top: 12px; padding: 10px 12px; border-radius: 10px;
    background: #fff8e6; border: 1px solid #ffe1a8;
    font-size: 12.5px; line-height: 1.7; color: #7a5a12;
  }
  .llm-hidden { display: none !important; }
  `;

  function injectStyle() {
    const style = document.createElement('style');
    style.textContent = CSS;
    document.head.appendChild(style);
  }

  function el(tag, cls, attrs) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    Object.assign(node, attrs || {});
    return node;
  }

  /* ---------- 存储 ---------- */
  function readStore() {
    try {
      return JSON.parse(localStorage.getItem(STORE) || 'null');
    } catch (e) {
      return null;
    }
  }

  /** 拉取到的模型清单：{ "moonshot@": { models: [...], at: 时间戳 } } */
  function readModelCache() {
    try {
      return JSON.parse(localStorage.getItem(MODEL_STORE) || '{}') || {};
    } catch (e) {
      return {};
    }
  }

  /** 缓存键按「来源@地址」分：同一个 custom 换了地址就是另一份清单 */
  function modelCacheKey() {
    return panel.provSel.value + '@' + panel.baseInput.value.trim();
  }

  function writeModelCache(models) {
    const all = readModelCache();
    all[modelCacheKey()] = { models, at: Date.now() };
    try {
      localStorage.setItem(MODEL_STORE, JSON.stringify(all));
    } catch (e) {
      // 存不下就算了，不影响当次使用
    }
  }

  /** 拿这份清单：优先用拉取缓存的，没有才用代码里的内置名单 */
  function modelsFor(item) {
    const hit = readModelCache()[modelCacheKey()];
    if (hit && Array.isArray(hit.models) && hit.models.length) return hit.models;
    return item.models;
  }

  /** 当前生效的配置；选了默认（或没填 key）返回 null，表示用服务端默认模型 */
  function current() {
    const d = readStore();
    if (!d || !d.provider || !d.apiKey) return null;
    return d;
  }

  /** 把配置塞进 FormData；用默认模型时什么都不做 */
  function appendTo(form) {
    const d = current();
    if (!d) return;
    form.append('provider', d.provider);
    form.append('model', d.model || '');
    form.append('api_key', d.apiKey);
    form.append('base_url', d.baseUrl || '');
  }

  /* ---------- 面板 ---------- */
  function buildPanel(container) {
    const card = el('div', 'llm-card');

    const head = el('div', 'llm-head');
    head.appendChild(el('h2', '', { textContent: '模型设置' }));
    head.appendChild(el('span', 'llm-note', { textContent: '不填也能用，默认走平台免费模型' }));

    // 第一行永远可见：模型来源
    const row1 = el('div', 'llm-row');
    const provSel = el('select', 'llm-provider');
    row1.appendChild(provSel);

    const hint = el('p', 'llm-hint', {
      textContent: '当前使用平台提供的免费模型（智谱 GLM-4.7-Flash），不需要填 Key。'
        + '免费模型和很多人共用，高峰期可能要等较久，也可能等了一会儿直接失败；'
        + '赶时间可以在这里换成 glm-4-flash 或付费模型。',
    });

    // 选了具体厂商才出现的第二块。顺序按填写的自然顺序：地址 → 模型 → Key
    const body = el('div', 'llm-body llm-hidden');

    // ① 接口地址（只有「其他兼容接口」需要）
    const baseLabel = el('p', 'llm-label llm-hidden', { textContent: '接口地址' });
    const baseInput = el('input', 'llm-base llm-hidden', {
      placeholder: '例如 https://openrouter.ai/api/v1',
    });
    const example = el('p', 'llm-example llm-hidden', {
      textContent: '填服务商文档里的 base_url，一般以 /v1 结尾；没写 http(s):// 或末尾少了 /v1，会自动补上。',
    });

    // ② 模型：固定厂商给下拉，自定义来源给输入框
    const modelLabel = el('p', 'llm-label', { textContent: '模型' });
    const row2 = el('div', 'llm-row');
    const modelSel = el('select', 'llm-model');
    row2.appendChild(modelSel);

    const customLabel = el('p', 'llm-label llm-hidden', { textContent: '模型名' });
    const customInput = el('input', 'llm-custom llm-hidden', {
      placeholder: '例如 gpt-4o-mini、openai/gpt-4o-mini',
    });

    // ③ Key：输入框 + 显隐按钮（防止截图或旁边有人时被看走）
    const keyLabel = el('p', 'llm-label', { textContent: 'API Key' });
    const keyRow = el('div', 'llm-keyrow');
    const keyInput = el('input', 'llm-key', {
      type: 'password',
      placeholder: '只存在本机浏览器，不上传服务端',
    });
    const eyeBtn = el('button', 'llm-eye', { type: 'button', textContent: '显示' });
    keyRow.appendChild(keyInput);
    keyRow.appendChild(eyeBtn);

    // ④ 操作
    const row3 = el('div', 'llm-row');
    // 模型名改得勤，给一个按钮直接问平台要最新清单，省得跟着改代码
    const fetchBtn = el('button', 'llm-fetch', { type: 'button', textContent: '拉取列表' });
    const testBtn = el('button', 'llm-test', { type: 'button', textContent: '测试连接' });
    const result = el('span', 'llm-result');
    const resetBtn = el('button', 'llm-link', { type: 'button', textContent: '恢复默认' });
    row3.appendChild(fetchBtn);
    row3.appendChild(testBtn);
    row3.appendChild(result);
    row3.appendChild(resetBtn);

    body.appendChild(baseLabel);
    body.appendChild(baseInput);
    body.appendChild(example);
    body.appendChild(modelLabel);
    body.appendChild(row2);
    body.appendChild(customLabel);
    body.appendChild(customInput);
    body.appendChild(keyLabel);
    body.appendChild(keyRow);
    body.appendChild(row3);

    card.appendChild(head);
    card.appendChild(row1);
    card.appendChild(hint);
    card.appendChild(body);

    // 固定提示：简历是个人信息，别往境外接口送
    card.appendChild(el('p', 'llm-notice', {
      textContent: '建议优先使用国内厂商。简历属于个人信息，调用境外模型会涉及数据出境。自己拿自己的简历测试没问题，但别拿它处理真实用户的数据。',
    }));

    container.appendChild(card);

    panel = {
      card, provSel, hint, body, modelSel, customInput,
      keyInput, eyeBtn, baseInput, example, testBtn, result, resetBtn, fetchBtn,
      baseLabel, modelLabel, customLabel, keyLabel,
    };
    return panel;
  }

  function selectedProvider() {
    return catalog && catalog.providers[panel.provSel.value];
  }

  /** 是否属于「没有可选项、只能手填模型名」的状态。
   *  自定义来源拉到列表之后就有选项了，不再算手填。 */
  function isFreeFormProvider() {
    const item = selectedProvider();
    if (!item || item.models.length > 0) return false;
    return modelsFor(item).length === 0;
  }

  /** 当前选中的模型名（自定义输入框优先） */
  function selectedModel() {
    if (isFreeFormProvider()) return panel.customInput.value.trim();
    if (panel.modelSel.value === CUSTOM) return panel.customInput.value.trim();
    return panel.modelSel.value;
  }

  function fillProviders() {
    panel.provSel.innerHTML = '';

    // 第一项 = 用平台默认模型，这是默认状态
    const def = document.createElement('option');
    def.value = '';
    def.textContent = `默认（免费 · ${catalog.default_model}）`;
    panel.provSel.appendChild(def);

    Object.entries(catalog.providers).forEach(([key, item]) => {
      const opt = document.createElement('option');
      opt.value = key;
      opt.textContent = item.label;
      panel.provSel.appendChild(opt);
    });

    panel.provSel.value = '';
    renderState();
  }

  /** 模型名输入框和它的标签一起显隐，避免只藏了框、标签还杵在那 */
  function showCustomInput(show) {
    panel.customInput.classList.toggle('llm-hidden', !show);
    panel.customLabel.classList.toggle('llm-hidden', !show);
  }

  function fillModels() {
    const item = selectedProvider();
    if (!item) return;

    // 先处理地址：固定厂商不需要地址。缓存键是「来源@地址」，
    // 得在算键之前清掉上一家的地址，否则会去查一个不存在的键。
    if (!item.allow_custom_base) {
      panel.baseInput.value = '';
    }
    panel.baseLabel.classList.toggle('llm-hidden', !item.allow_custom_base);
    panel.baseInput.classList.toggle('llm-hidden', !item.allow_custom_base);
    panel.example.classList.toggle('llm-hidden', !item.allow_custom_base);

    panel.modelSel.innerHTML = '';

    // 优先用拉取到的缓存清单；没有才用代码里的内置名单
    const list = modelsFor(item);
    const freeForm = isFreeFormProvider();

    // 手填的时候没有下拉，标题也要跟着换
    panel.modelLabel.classList.toggle('llm-hidden', freeForm);
    panel.modelSel.classList.toggle('llm-hidden', freeForm);

    if (freeForm) {
      // 一点线索都没有，只能让人自己填
      panel.customInput.placeholder = '例如 gpt-4o-mini、openai/gpt-4o-mini';
      showCustomInput(true);
    } else {
      list.forEach((m) => {
        const opt = document.createElement('option');
        opt.value = m;
        opt.textContent = m;
        panel.modelSel.appendChild(opt);
      });
      const opt = document.createElement('option');
      opt.value = CUSTOM;
      opt.textContent = '自定义模型名…';
      panel.modelSel.appendChild(opt);

      panel.modelSel.value = list[0] || CUSTOM;
      panel.customInput.placeholder = '自定义模型名';
      showCustomInput(panel.modelSel.value === CUSTOM);
    }
  }

  /** 用平台返回的清单重填下拉（拉取列表成功后调用） */
  function renderModels(models) {
    writeModelCache(models);   // 存起来：刷新、切走再回来都还在

    panel.modelSel.innerHTML = '';
    models.forEach((m) => {
      const opt = document.createElement('option');
      opt.value = m;
      opt.textContent = m;
      panel.modelSel.appendChild(opt);
    });
    const opt = document.createElement('option');
    opt.value = CUSTOM;
    opt.textContent = '自定义模型名…';
    panel.modelSel.appendChild(opt);

    // 就算是「其他兼容接口」，拉到列表后也让人从下拉里选，比手打省事
    panel.modelLabel.classList.remove('llm-hidden');
    panel.modelSel.classList.remove('llm-hidden');
    showCustomInput(false);
    panel.customInput.value = '';
    panel.modelSel.value = models[0];
    save();
  }

  /** 根据当前选的来源，决定显示「免费提示」还是「填写区」 */
  function renderState() {
    const hasProvider = !!panel.provSel.value;
    panel.body.classList.toggle('llm-hidden', !hasProvider);
    panel.hint.classList.toggle('llm-hidden', hasProvider);
    if (hasProvider) fillModels();
  }

  function save() {
    const data = {
      provider: panel.provSel.value,
      model: selectedModel(),
      baseUrl: panel.baseInput.value.trim(),
      apiKey: panel.keyInput.value.trim(),
    };
    if (data.provider && data.apiKey) {
      localStorage.setItem(STORE, JSON.stringify(data));
    } else {
      localStorage.removeItem(STORE);
    }
  }

  function restore() {
    const d = readStore();
    if (!d || !d.provider) return;
    if (!catalog.providers[d.provider]) return;

    panel.provSel.value = d.provider;

    // 兼容旧数据：加标签之前，很多人把地址填进了「模型名」框（两个框长得一样）。
    // 这里发现模型名长得像网址、地址又是空的，就自动挪到地址框。
    if (!d.baseUrl && /^https?:\/\//i.test(d.model || '')) {
      d.baseUrl = d.model;
      d.model = '';
    }

    // 先填地址再渲染：拉取缓存的键是「来源@地址」，顺序反了就对不上
    panel.baseInput.value = d.baseUrl || '';
    renderState();

    if (d.model) {
      if (isFreeFormProvider()) {
        // 只能手填的情况，直接写进输入框
        panel.customInput.value = d.model;
        showCustomInput(true);
      } else {
        const hit = Array.from(panel.modelSel.options).some((o) => o.value === d.model);
        panel.modelSel.value = hit ? d.model : CUSTOM;
        panel.customInput.value = hit ? '' : d.model;
        showCustomInput(!hit);
      }
    }
    panel.keyInput.value = d.apiKey || '';
  }

  function setResult(text, kind) {
    panel.result.textContent = text;
    panel.result.className = 'llm-result' + (kind ? ' ' + kind : '');
  }

  function bindEvents() {
    panel.provSel.addEventListener('change', () => {
      renderState();
      setResult('');
      save();
    });

    panel.modelSel.addEventListener('change', () => {
      showCustomInput(panel.modelSel.value === CUSTOM);
      save();
    });

    [panel.customInput, panel.keyInput, panel.baseInput].forEach((node) => {
      node.addEventListener('input', save);
    });

    // Key 显隐：旁边有人或要截图时先藏起来
    panel.eyeBtn.addEventListener('click', () => {
      const shown = panel.keyInput.type === 'text';
      panel.keyInput.type = shown ? 'password' : 'text';
      panel.eyeBtn.textContent = shown ? '显示' : '隐藏';
    });

    panel.resetBtn.addEventListener('click', () => {
      localStorage.removeItem(STORE);
      localStorage.removeItem(MODEL_STORE);   // 连拉取到的清单一起清掉
      panel.provSel.value = '';
      panel.keyInput.value = '';
      panel.baseInput.value = '';
      panel.customInput.value = '';
      renderState();
      setResult('');
    });

    // 问平台要最新模型清单：拉不到就回落内置名单，不阻断用户
    panel.fetchBtn.addEventListener('click', async () => {
      const item = selectedProvider();
      const apiKey = panel.keyInput.value.trim();
      const base = panel.baseInput.value.trim();

      if (!item) return;
      // 平台默认来源由服务端代付，没填 key 也能拉；其他来源必须先填
      const isDefaultSource = catalog && panel.provSel.value === catalog.default_provider;
      if (!apiKey && !isDefaultSource) {
        setResult('先填 API Key 再拉取', 'fail');
        return;
      }
      if (item.allow_custom_base && !base) {
        setResult('先填接口地址再拉取', 'fail');
        return;
      }

      panel.fetchBtn.disabled = true;
      setResult('拉取中…');
      try {
        const resp = await fetch('/api/llm/models', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            provider: panel.provSel.value,
            api_key: apiKey,
            base_url: base,
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || '拉取失败');
        if (!data.ok || !(data.models || []).length) {
          setResult('✗ ' + (data.message || '没拉到，用「自定义模型名」自己填'), 'fail');
          return;
        }
        renderModels(data.models);
        setResult('✓ ' + data.message + '，已填进下拉', 'ok');
      } catch (err) {
        setResult('✗ ' + (err.message || '拉取失败'), 'fail');
      } finally {
        panel.fetchBtn.disabled = false;
      }
    });

    panel.testBtn.addEventListener('click', async () => {
      const item = selectedProvider();
      const apiKey = panel.keyInput.value.trim();
      const model = selectedModel();
      const base = panel.baseInput.value.trim();

      if (!item) return;
      // 先在前端拦一遍，别让人等一个注定 400 的请求
      if (!apiKey) {
        setResult('先填 API Key', 'fail');
        return;
      }
      if (!model) {
        setResult('先填模型名，例如 gpt-4o-mini', 'fail');
        return;
      }
      if (item.allow_custom_base && !base) {
        setResult('先填接口地址，例如 https://your-api.com/v1', 'fail');
        return;
      }

      panel.testBtn.disabled = true;
      setResult('测试中…');
      try {
        const resp = await fetch('/api/llm/test', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            provider: panel.provSel.value,
            model: model,
            api_key: apiKey,
            base_url: base,
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) throw new Error(data.detail || '测试失败');
        setResult((data.ok ? '✓ ' : '✗ ') + data.message, data.ok ? 'ok' : 'fail');
      } catch (err) {
        setResult('✗ ' + (err.message || '测试失败'), 'fail');
      } finally {
        panel.testBtn.disabled = false;
      }
    });
  }

  async function init() {
    const container = document.getElementById('llmPanel');
    if (!container) return;          // 页面没放容器就不渲染面板
    injectStyle();
    buildPanel(container);
    bindEvents();

    try {
      const resp = await fetch('/api/llm/catalog');
      if (!resp.ok) throw new Error('catalog failed');
      catalog = await resp.json();
    } catch (e) {
      panel.provSel.disabled = true;
      panel.hint.textContent = '模型清单加载失败，将使用平台默认模型。';
      return;
    }
    fillProviders();
    restore();
  }

  window.LLM = { appendTo, current };
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
