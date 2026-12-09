# AI 求职助手

上传简历和职位描述，判断匹配度并指出缺口；也能做模拟面试、按能力推荐岗位。

一个面向求职场景的 LLM 应用：三块功能共用一个模型接入层，支持智谱 / DeepSeek / Kimi / 通义 / 任意 OpenAI 兼容接口。默认 `glm-4.7-flash`（智谱免费模型，不消耗付费额度）。

<p align="center">
  <img src="docs/screenshots/match.png" alt="简历匹配：80 分，逐条列出已满足与待补齐的要求" width="880">
</p>

第三条「良好的沟通能力」被打上「未核实」标记：模型判了满足，但这句话在简历里找不到原文，代码核对发现后标灰。这是本项目刻意保留的行为，不替模型圆谎。

## 功能

| 模块 | 做什么 |
|---|---|
| 简历匹配 | 逐条比对 JD 要求，判断满足/缺失，给出分数与投递建议。支持 PDF / DOCX 解析 |
| 模拟面试 | 开场按 JD 和简历列 5 个考察点，逐题针对未覆盖的考察点提问；答完即评分点评，得分低追问一次；报告里标出哪些考察点没考到。支持语音作答（录音转文字） |
| 岗位推荐 | 简历向量化后在岗位库中检索，再由模型排序，给出推荐理由和能力缺口 |
| 会话持久化 | 面试会话存 SQLite，服务重启后能接着答，历史记录可回看 |
| 模型可切换 | 页面里选来源、填 key、测连通，支持自定义 `base_url` 接任意兼容接口 |

模拟面试页：左边是历史会话，右边逐题评分、点评，答得不好会追加一次追问（带「追问」标签）。

<p align="center">
  <img src="docs/screenshots/interview.png" alt="模拟面试：逐题评分、点评与追问" width="880">
</p>

## 技术栈

- **后端**：FastAPI + Pydantic v2，分层结构（routers / schemas / services）
- **模型接入**：统一封装 5 类来源，自定义 `base_url` 即可接入任意 OpenAI 兼容接口
- **向量检索**：Chroma 本地持久化 + 智谱 `embedding-3`（2048 维）
- **语音**：`edge-tts` 朗读题目，智谱 `glm-asr-2512` 把回答转成文字（浏览器录 16k WAV，后端只过一遍内存）
- **存储**：SQLite（面试会话）、JSON（岗位画像）
- **前端**：原生 HTML/CSS/JS，无构建步骤，由 FastAPI 直接托管
- **工具链**：uv 管理依赖，ruff 做代码检查

## 快速开始

### 1. 准备环境

- Python 3.12
- [uv](https://docs.astral.sh/uv/)

### 2. 装依赖

```powershell
cd backend
uv sync
```

### 3. 配 key

```powershell
cd backend
copy .env.example .env
notepad .env          # 把 LLM_API_KEY 换成自己的智谱 key
```

key 只在后端进程内存里用，不写数据库、不进日志。`backend\.env` 启动时自动读取；如果系统里已经设过 `LLM_API_KEY` 环境变量，这步可以跳过。

### 4. 启动

```powershell
双击 backend\run.bat
```

脚本会先自检依赖（缺包自动 `uv sync`），等服务端口真正连通后才打开浏览器。

也可以命令行启动：

```powershell
cd backend
uv run python run_server.py
```

- 页面：<http://127.0.0.1:8000>
- 接口文档：<http://127.0.0.1:8000/docs>

### 5. 换模型

页面右上角「模型设置」：选来源 → 填 key → 测连通。配置只存在浏览器 `localStorage`，不落库，请求时随表单一起带上。

要改默认模型（命令行、评测脚本用），改 `backend/app/config.py` 里的 `LLM_MODEL`。

### 6. 用 Docker 跑（可选）

前提：装了 Docker Desktop，并且**它正在运行**（Windows 上还需要启用 WSL2）。

```powershell
cd backend
docker compose up -d --build
```

- 地址同上：<http://127.0.0.1:8000>
- key 从同目录 `.env` 读，或启动前设 `$env:LLM_API_KEY="..."`；不填也能跑，只是模型调用会报缺 key
- 国内直连 Docker Hub 常常解析失败，构建时换加速源即可：
  ```powershell
  $env:PYTHON_IMAGE="docker.1panel.live/library/python:3.12-slim"
  docker compose up -d --build
  ```
- 数据放在 Docker 命名卷 `appdata` 里，重建容器不丢；想取出数据库：
  ```powershell
  docker cp backend-app-1:/app/data/interview.db .\interview.db
  ```
- 停止：`docker compose down`（加 `-v` 会连数据卷一起删，慎用）
- 镜像里只内置了 `positions.json`，**不会**把你的面试记录和向量索引打进镜像

## 测试

```powershell
cd backend
uv run pytest
```

当前 81 条用例，覆盖的是「改坏了会静默出错」的部分：

| 测试文件 | 覆盖什么 |
|---|---|
| `test_match_rules.py` | 档位边界（84/85、39/40）、证据核对（空白差异算命中、改写算编造） |
| `test_interview_plan.py` | 考察点规范化（去重/截断/兜底）、模型给错编号时的回退 |
| `test_store.py` | UPSERT、保留 50 场后清理最旧、**key 不落库** |
| `test_cache.py` | 缓存键不串、过期当没有、满了先扔最早那条 |
| `test_streaming.py` | SSE 帧格式、半截 JSON 取字段、流式事件顺序、匹配任务单飞与断连后继续跑（用假模型，不花钱） |
| `test_llm_guards.py` | 免费模型白名单、关思考只对免费推理模型生效、报错翻译 |
| `test_catalog.py` | `base_url` 规范化、自定义来源缺参报错、默认模型必须是免费的 |

数据库相关测试全部跑在临时目录，不会碰 `backend/data/interview.db`。

## 目录结构

```
AI求职助手/
├── backend/
│   ├── app/
│   │   ├── main.py              # FastAPI 入口：路由 + 静态托管 + 缓存头
│   │   ├── config.py            # 读 .env、默认模型
│   │   ├── llm_catalog.py       # 各平台来源与模型清单
│   │   ├── routers/             # match / interview / recommend / llm
│   │   ├── schemas/             # Pydantic 请求响应模型
│   │   ├── services/            # 解析、匹配、面试、推荐、存储、TTS
│   │   └── static/              # 原生 HTML/CSS/JS，无构建步骤
│   ├── data/
│   │   ├── positions.json       # 岗位画像库（50 条 / 15 个行业）
│   │   ├── chroma/              # 向量索引（自动生成）
│   │   └── interview.db         # 面试会话（自动生成）
│   ├── tests/                   # pytest：规则、存储、模型判定
│   ├── Dockerfile               # 依赖和代码分层拷，改代码不用重装依赖
│   ├── docker-compose.yml       # 一键起服务，数据放 Docker 命名卷
│   ├── run.bat                  # 双击启动
│   ├── run_server.py            # 启动器：查端口、等服务就绪再开浏览器
│   └── pyproject.toml
├── eval/
│   ├── run_match_eval.py        # 批量跑匹配，算 MAE / 档位命中率 / evidence 违规
│   ├── compare_evals.py         # 多模型横评汇总
│   ├── collect_jds.py           # 把粘贴来的 JD 整理成文件，接续编号
│   ├── make_ground_truth.py     # 按 JD 文件给标注表补行，人只管填分
│   ├── jds/                     # 最早那 20 条真实 JD
│   ├── jds_extra/               # 后来扩充的 JD（导入时自动生成）
│   ├── ground_truth.csv         # 人工标注的参考分
│   └── resume_snapshot.txt      # 评测用的简历快照
└── docs/                        # 各模块设计与使用说明
```

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/match` | 简历 + JD 匹配打分 |
| POST | `/api/match/stream` | 同上，SSE 推送阶段、判定进度和最终结果 |
| POST | `/api/recommend` | 按简历推荐岗位（向量召回 → 模型精排） |
| POST | `/api/recommend/index` | 重建岗位向量索引 |
| POST | `/api/interview/start` | 开始一场模拟面试 |
| POST | `/api/interview/reply` | 提交一轮回答（支持前端重传模型配置） |
| POST | `/api/interview/reply/stream` | 同上，SSE 把面试官下一题逐字推回来 |
| GET | `/api/interview/report` | 面试报告（优先读缓存） |
| GET | `/api/interview/history` | 历史面试列表 |
| GET | `/api/interview/detail` | 面试详情，用于恢复答题 |
| GET | `/api/interview/tts` | 文字转语音（edge-tts） |
| POST | `/api/interview/asr` | 录音转文字（WAV / mp3，转完即丢，不落盘） |
| GET | `/api/llm/catalog` | 可选模型来源与模型清单 |
| POST | `/api/llm/test` | 测试模型配置是否可用 |
| POST | `/api/llm/models` | 拉取该平台当前可用模型 |
| GET | `/health` | 健康检查 |

## 评测

20 条真实 JD + 人工标注参考分，同一套 prompt 换不同模型，比较三件事：MAE（分数平均误差）、档位命中率（"建议投递 / 谨慎 / 不建议"判对的比例）、evidence 违规（引用的依据在原文里找不到的次数）。

```powershell
cd backend
.venv\Scripts\python.exe ..\eval\run_match_eval.py --model glm-5.3-flashx
.venv\Scripts\python.exe ..\eval\run_match_eval.py --provider deepseek --model deepseek-flash --api-key sk-你的key
.venv\Scripts\python.exe ..\eval\compare_evals.py --md
```

要扩数据集，三步。招聘站的列表页要么 WAF 拦爬、要么纯 JS 渲染，抓取不稳定，人工复制 + 脚本整理更省事：

1. **导入 JD**：`collect_jds.py` 把粘贴来的 JD 批量整理成 `jds_extra/jd_XX.txt`（自动切分、去重、接续编号，太短的和重复的会丢掉）
2. **补标注行**：`make_ground_truth.py` 按文件名往 `ground_truth.csv` 追加空行，岗位名自动填好
3. **打分**：用 Excel 打开 `ground_truth.csv`，只填「匹配分」列（0-100 整数）

```powershell
cd eval
..\backend\.venv\Scripts\python.exe collect_jds.py --src 我的JD合集.txt
..\backend\.venv\Scripts\python.exe make_ground_truth.py
```

还没打分的 JD 会被评测脚本跳过并提示条数，标完再跑即可；打了分却找不到对应 JD 文件的，脚本会在调用模型之前就报错并列出编号。

当前结果：

| 模型 | 档位命中率 | MAE（分） | evidence 违规 | 有效样本 |
|---|---|---|---|---|
| glm-4.6 | 64%（7/11） | 11.0 | 7 | 11/20 |
| glm-5.3-flashx | 60%（12/20） | 10.2 | 9 | 20/20 |
| glm-5.3-flash | 60%（12/20） | 11.3 | 11 | 20/20 |

读法：`flashx` 和 `flash` 档位命中率一样，但 MAE 更低、单条 28 秒左右。这两组结果是在**付费模型**上跑的历史数据；项目现在的默认模型是免费的 `glm-4.7-flash`（本身是推理模型，调用层统一关掉 thinking，实测单条几十秒、波动较大；高峰期可能撞 1305 拥堵，已配 6 次退避重试），要对比就用 `--model glm-4.7-flash` 重跑一遍；`glm-4.6` 只跑完 11 条，样本不齐不参与排名。

## 性能

单次匹配二三十秒，时间基本都花在模型排队和生成上，代码能动的只有两头：

| 做法 | 效果 |
|---|---|
| 重依赖改成函数里导入（chromadb / edge-tts / pymupdf） | 冷启动 **2.0s → 0.9s** |
| 按「来源 + 地址 + key」复用 HTTP 客户端 | 省掉每次调用的 TLS 握手，批量评测时更明显 |
| 结果缓存（同一份简历 + 同一 JD + 同一模型） | 第二次请求 **0 秒**返回，进程内最多 32 条 |
| 匹配任务跑在独立线程，请求只当观察者 | 页面跳走、刷新、断开都不影响，回来自动接上 |
| SSE 流式输出 | 匹配页能看到「已写出 3 条判定」，面试页下一题逐字出现；首字节 0.1~1 秒 |

前三样都能量化，最后一样是体验：总耗时没变，但等待从「干等一整段」变成「一直有东西动」。

## 设计取舍

**岗位库存"画像"而不是 JD 原文。** 画像只记 title、行业、方向、级别、能力关键词，不存 JD 全文和城市。JD 三个月就过期，画像不会；代价是推荐粒度到"岗位类型"，不到某个在招的具体职位。

**推荐走两段式，不把整库塞进 prompt。** 先用 embedding 召回 5 条候选，再让模型在候选里排序、打分、写理由。全量塞进去也能跑，但输入翻十倍、延迟和成本都上去，模型还容易挑花眼。

**每条依据都回原文核对。** 模型给出的"命中依据"要在简历原文里逐字找到，找不到就标「未核实」显示为灰色。这是对幻觉最便宜的一道防线——不指望模型不编，只让编造看得见。

**面试按考察点出题，不让模型自由发挥。** 开场先按 JD 和简历列 5 个考察点（JD 要求但简历没体现的优先），之后每题从「还没问过」的点里挑一个，追问不换点。这样 5 道题不会全砸在项目经历上，报告也能直接回答"哪些要求真考了、哪些没考到"。

**语音只负责录入，不负责判断。** 录音转成文字后先填进输入框，用户自己看过、改过再提交，评分仍然走原来的文字链路。识别错一个技术名词不会悄悄影响分数——把判断权留给人，比追求"全自动"更实用。

**推理模型的「思考」是关着的。** 智谱 GLM-4.5/4.6/4.7 默认先输出一大段 `reasoning_content` 再给答案，但这里要的只是一个 JSON——实测同一条匹配开思考 70 秒、关思考 20 秒，JSON 完整度没区别。所以在调用层对这几个模型统一带 `thinking: disabled`，网关不认这个参数时自动降级重发。

**匹配任务和页面解耦。** 点开始匹配后，模型调用跑在服务端的独立线程里，页面只是「看着」它。
所以跳到面试页、刷新、甚至把请求断掉，任务照样跑完并进缓存；回来打开匹配页会自动接上，不用重等一遍。
秒表用的是服务端报的真实耗时（不是页面自己的计时器），所以「切走再回来」是从 20 秒接着数，而不是变回 0。
页面上填的 JD、选的简历文件、上次结果也顺手存在本机（`sessionStorage` + `IndexedDB`）。

**key 不进数据库。** 面试会话表只存 provider / model / base_url，key 由前端每次请求带上。这样库文件可以随便备份、分享，不会漏 key。

**先建评测集再调 prompt。** 20 条 JD 的人工分在写 prompt 之前定好，改 prompt 只认评测分数，不靠"感觉这次答得更像样"。

## 已知局限

- 岗位库是 50 条手写画像，不是实时招聘数据，也不含薪资、城市
- evidence 校验是字符串包含匹配，模型把原句改写了就会被判「未核实」
- SQLite 单机存储，没做多用户隔离和并发控制
- 面试会话本机只保留最近 50 场，超出自动删最旧的（每场都含简历原文和 JD，属于个人信息，不适合长期堆着）
- 自动化测试只覆盖纯逻辑（评分规则、存储、模型判定、流式事件），没有接口层测试，页面交互靠手动验证
- 结果缓存只在本进程、重启就没了，多进程部署要换成 Redis 这类共享缓存
- 流式输出依赖浏览器的 `ReadableStream`，不支持时前端会自动退回整块接口（`/api/match`、`/api/interview/reply`）
- 匹配页的草稿只存在当前标签页（`sessionStorage`），关掉标签页就没了；浏览器隐私模式下可能存不住文件
- 匹配任务的状态也在内存里，服务重启会中断正在跑的那一次（结果缓存同样会清空）
- 语音输入要求页面在 `localhost` 或 HTTPS 下（浏览器限制），局域网 http 访问时麦克风按钮会被禁用
- 首次跑岗位推荐要建索引（50 条向量，约 10 秒），之后复用 `backend/data/chroma/`

## 文档

- `docs/自定义模型调用-改动说明.md` — 多来源模型接入怎么做的
- `docs/会话持久化-说明.md` — SQLite 表结构与会话恢复流程
- `docs/岗位推荐-RAG-说明.md` — 向量库选型、画像字段、召回与排序
- `docs/评测对比实验-使用说明.md` — 评测集、指标定义、跑法与结论判据
- `docs/踩坑记录.md` — 各类问题的现象、原因和最后怎么解决的

## 许可证

MIT，见 [LICENSE](LICENSE)。
