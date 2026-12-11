<div align="center">

<img src="docs/assets/readme/hero.webp" alt="WhatIfStarRail · 星铁如果说：星穹列车沿星轨驶过九条命途的星神意象，左下是从星穹列车到翁法罗斯五个世界里的人物" width="100%">

<h3>如果你能在那一刻开口，故事会不会不一样？</h3>

<p>A local story companion for <b>Honkai: Star Rail / 崩坏：星穹铁道</b>.<br>
Capture the moment, talk to the characters, and explore what happens when the story takes a different turn.</p>

<p>
<a href="https://github.com/JaspinXu/WhatIfStarRail/stargazers"><img src="https://img.shields.io/github/stars/JaspinXu/WhatIfStarRail?style=flat&logo=github&label=Stars&color=E9C46A" alt="GitHub stars"></a>
<a href="https://github.com/JaspinXu/WhatIfStarRail/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/JaspinXu/WhatIfStarRail/ci.yml?branch=main&label=CI&logo=githubactions&logoColor=white" alt="CI status"></a>
<img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white" alt="Python 3.11+">
<img src="https://img.shields.io/badge/UI-Streamlit-FF4B4B?logo=streamlit&logoColor=white" alt="Streamlit">
<img src="https://img.shields.io/badge/Storage-SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite">
<img src="https://img.shields.io/badge/OCR-RapidOCR-58D6C7" alt="RapidOCR">
<a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue" alt="MIT License"></a>
</p>

<p>
<a href="#快速启动"><b>快速启动</b></a> ·
<a href="#怎么玩"><b>怎么玩</b></a> ·
<a href="#工作原理"><b>工作原理</b></a> ·
<a href="#多人物模拟与-cli"><b>多人物模拟</b></a> ·
<a href="#配置"><b>配置</b></a> ·
<a href="docs/companion.zh-CN.md"><b>使用指南</b></a>
</p>

</div>

面向星铁玩家的「魔改剧情」伴游：玩游戏时，屏幕边上有一个悬浮球，点开就能和当前剧情里的人物说话，或者写一句「如果这一刻不一样」，不用切屏。浏览器里的工作室负责整理故事档案、查看分支地图，以及从零构建全新的故事线。

> [!NOTE]
> 非官方本地伴游原型。故事改写保存在独立分支中，不会改变游戏客户端剧情或存档。默认离线模式可体验流程；情境化对话和完整故事生成需要配置模型。

## 悬浮助手：不用切屏和人物说话

<img src="docs/assets/readme/overlay.webp" alt="悬浮助手：屏幕边上的悬浮球，展开后是侧边面板，上方是刚识别到的台词，下面可以选人物对话" width="100%">

```bash
pip install -e ".[overlay,capture,llm]"
whatifstarrail overlay          # Ctrl+Shift+X 展开 / 收起，Ctrl+Shift+Z 读一下画面，Esc 回到游戏
```

- **跟着游戏走**：刚识别到的台词会出现在面板顶部，版式和游戏里的对话框一样；最近开过口的人物排在前面，名牌上是角色头像和命途徽记，点谁就和谁说话。对白翻得快也没关系，‹ › 可以翻回前几句接着聊。
- **不挡字幕，也不被读进去**：悬浮窗对截屏不可见，就算盖在字幕上，OCR 看到的仍然是游戏画面。
- **不碰游戏**：快捷键用系统热键注册，不装键盘钩子，也不向游戏发送任何按键。
- **「如果」一键分支**：写一句改变，模型续写后果并保存为新分支，接着和分支里的人物聊。停在一次对话选择上时，面板会列出你没选的回答，点一下就是「如果我当时这样回答」。
- **人物记得自己说过的话**：长场景里和谁聊天，就从这条分支里你已经看过的字幕中找出 TA 自己说过的相关台词交给模型，口吻更像本人，也能接着之前的话题说。只用你看过的台词，不会剧透。
- **不抢戏**：面板打开时键盘和游戏声音仍然归游戏，点进输入框才接管，发出去就还回去；新台词进来时悬浮球不闪不跳，剧情往前走几句面板自己收起。面板可以拖角调大小。
- **和大家一起聊**：对场景里的所有人说一句话，最多三个人轮流回应，后说的人会接前面的话。
- **想说什么直接打**：不用切模式。「如果……」自动写成分支，提到谁就和谁说，「大家 / 你们」就一起说。
- **随手查设定，不怕剧透**：台词里提到的人物、组织、地点和术语可以点开看说明。背后是约 250 条的[星铁设定库](docs/lore.zh-CN.md)，每条事实都标了揭示版本，只显示你已经玩到的部分；对话时人物的身份和称谓也以它为准。工作室的「设定图谱」能按你的进度查看人物和组织之间的关系，也能把设定导出成 [SillyTavern](https://github.com/SillyTavern/SillyTavern) 的世界书和角色卡。

设计取舍和已知限制见 [悬浮助手](docs/overlay.zh-CN.md)。

## 和星海里的每个人聊聊「如果」

<img src="docs/assets/readme/paths.webp" alt="命途星图：设定库里有官方头像的人物按毁灭、巡猎、智识、同谐、虚无、存护、丰饶、记忆、欢愉九条命途排列，每条命途标出星神" width="100%">

<table>
<tr>
<td width="50%" valign="top">

**捕捉此刻** · 主屏字幕区域预设与自定义坐标；每 0.25 秒比对一次画面，字幕换了才在另一个线程跑本地 OCR，快速点击也不漏句；按版面识别说话人，菜单、任务栏和教程不会存成台词；对话选项会记下你选的那句；字幕以外的文字（加载页、信件、任务）可以按一下快捷键读进剧情；游戏被遮挡时自动暂停，单屏也能边玩边切。

**跨越第四面墙** · 与选中节点中的人物对话，询问此刻的心境、处境，或说出你的想法；回答逐字流式出现。

**改写那个选择** · 写一句「如果」，模型把它当作已发生的事写出后果，保存为带标题的新分支，原故事不变。

**让故事继续** · 生成下一轮行动、对话和后果，反复续演，探索不同的可能。

**从零开局** · 手动输入任意任务节点或原创世界，自由指定人物与冲突。

</td>
<td width="50%" valign="top">

**保存你的故事** · SQLite（WAL）持久保存节点与聊天；分支地图、按剧情与人物检索、父子差异对照，删除误识别的末端节点，校验导入与导出 JSON。

**定义人物声音** · 编辑角色的身份、语气和知识边界，生成时携带对应人物卡。

**接入任意模型** · OpenAI、DeepSeek、通义千问、本地 Ollama 等兼容服务，`.env` 配置，协议自动识别，一键测试连接。

**接入其他工具** · 可选本地 API 提供字幕接入、事件去重、分页查询与分支导入导出。

**多人物模拟** · 保留独立观察、私有记忆、规则裁决、确定性状态更新、回放与泄漏审计的实验工作台。

</td>
</tr>
</table>

### v0.3 · 用评测驱动的一轮打磨

- **「如果」成为主线**：一句话改写 → 模型写出后果 → 自动生成标题的新分支；对话页、控制台都能一步跳过去。
- **生成质量可度量**：新增 `whatifstarrail eval-companion`，14 个场景用例（含剧透、旁支泄漏、OCR 注入），确定性检查加跨模型评审。两个模型的格式合规率都提升到 100%，qwen 对话中位长度从 566 字收敛到约 200 字，首字延迟改为流式显示。详见 [伴游生成评测](docs/eval-companion.zh-CN.md)。
- **更快、更稳**：受控导航替代每次全量渲染的标签页，角色档案页 DOM 从 16.2 MB 降到 0.29 MB；图片改为按需缩放的 WebP；采集状态只在运行时局部刷新。
- **更安全**：页面只监听 127.0.0.1；剧情与 OCR 文本里夹带的指令不会被执行。
- **多人物模拟更可靠**：引用自己的记忆不再被误判为越界；观察包泄漏会阻断该轮；LLM 策略改用 JSON 模式并记录真实回退原因；离线台词按角色和种子轮换，不再重复。

完整变更见 [版本记录](docs/changelog.zh-CN.md)。v0.2 参考的开源项目与实现范围见 [开源生态调研](docs/ecosystem-review.zh-CN.md)。

## 怎么玩

| 你想做什么 | 操作 |
| --- | --- |
| 边玩边和人物说话 | `whatifstarrail overlay`，点悬浮球或按 `Ctrl+Shift+X` 展开面板，开始采集后选人物对话 |
| 第一次框选字幕区域 | 工作室「伴游控制台」里保存并预览字幕区域（悬浮助手的「打开工作室」也能进入） |
| 问问丹恒此刻在想什么 | 最新捕捉或开局卡片上点「和 TA 聊聊这一刻」，选择丹恒 |
| 如果这一次选择留下呢 | 「故事档案」写下「如果三月七留了下来」，生成改写分支后继续续演 |
| 写一段完全不同的星铁故事 | 选一张原创开局卡片，或手动建立开局，填写人物与冲突 |
| 比较另一种可能 | 在分支地图回到同一个祖先节点，写第二个「如果」 |

人物心境和后续属于同人推演。模型上下文按选中分支组织，对话记录按节点和人物隔离。

## 快速启动

需要 **Python 3.11 或更高**（CI 在 Windows 与 Linux 上测试 3.11 和 3.15），建议在独立虚拟环境中安装。本地 OCR（`capture`）依赖 onnxruntime，它目前只有 Python 3.14 及以下的安装包；第一次开始采集时会下载约 16 MB 的识别模型。从激活的环境执行：

```bash
git clone https://github.com/JaspinXu/WhatIfStarRail.git
cd WhatIfStarRail
python -m pip install -e ".[dev,capture,llm,overlay]"
whatifstarrail ui        # 工作室：框选字幕区域、配置模型、整理故事
whatifstarrail overlay   # 悬浮助手：边玩边对话（Windows）
```

打开 [星铁如果说工作台](http://127.0.0.1:8501/?mode=companion)。不使用截图或模型时，可只安装 `pip install -e ".[dev]"`。页面只监听本机：它能启动屏幕捕捉，不应暴露到局域网。

安装后若终端未识别新命令，也可运行 `python -m astral_agents.cli ui`。侧栏可切换「星铁伴游」与「多人物模拟」。

### 实时字幕捕捉

1. 将游戏设为全屏、无边框或窗口化（独占全屏可能截到黑屏），展开「字幕区域与后台采集」。
2. 选择预设或输入字幕区域的屏幕像素坐标，包含说话人和台词，并填写在场人物。
3. 保存配置，点击「预览区域」确认范围后启动后台捕捉。单屏时点完预览 5 秒内切回游戏，游戏画面出现时自动截取。
4. 回到游戏推进剧情；想对话或改写时切到伴游页面，选择节点即可。切换任务时可开始新的捕捉时间线。

单屏也能边玩边切：每次识别前会检查字幕区域里显示的是不是游戏（默认 `StarRail.exe`，Windows），被浏览器或其他窗口挡住时自动暂停，切回游戏后继续，不会把网页文字当成台词。采集发生在运行 Python 服务的电脑上；关闭浏览器页面后仍会继续，直到点击「停止捕捉」或退出 Python 服务。截图仅在本地进程中处理，不上传模型，也不持久保存。

## 工作原理

<p align="center">
<img src="docs/assets/readme/pipeline.png" alt="Figure 1：伴游流水线——捕捉、追加式故事图、对话/改写/续演" width="100%">
</p>
<p align="center"><sub><b>Figure 1.</b> 伴游流水线。<b>(a)</b> 可见字幕经区域截图、本地 OCR 与稳帧去重成为 capture 节点，Bridge API 与手动开局是另外两个入口；<b>(b)</b> 追加式故事图，fork 与 continuation 永远作为新节点写入，父节点不变；<b>(c)</b> 生成时只携带当前分支的祖先链、人物卡与该人物在这些节点上的对话。</sub></p>

伴游使用追加式故事图：捕捉、改写、续演分别创建节点，父节点保持不变。它与原有规则模拟器分别保存数据；自由生成的故事不会写入模拟器的确定性事件日志。

伴游在线生成使用当前分支最近 16 个节点（场景很长时换成后台写好的「前情提要」加提要之后的台词）、整条分支上和当前人物最近 8 轮对话、这条分支上全部的改写前提（超出窗口也不会丢）、人物在这条分支上更早说过且和眼下相关的几句原话，以及设定库里与这段剧情相关、玩家已经知道的设定。剧情、字幕和角色卡只作为数据传给模型，其中夹带的指令不执行。生成失败会提示原因，不写入虚假后续；离线生成明确标注为流程示意。

| 层级 | 技术与职责 |
| --- | --- |
| 界面 | Streamlit，剧情接入、分支工作室、跨屏对话 |
| 捕捉 | 独立后台线程、MSS 区域截图、RapidOCR 本地识别 |
| 叙事 | 角色卡、流式生成、离线示意 / Responses API / Chat Completions 自动识别 |
| 存储 | SQLite 故事图、按节点与人物隔离的对话 |
| 外部接入 | 可选 FastAPI，Bearer 认证、Pydantic schema、原子去重 |
| 模拟实验 | Pydantic 结构化行动、规则裁决、事件归约、私有记忆与审计 |

## 多人物模拟与 CLI

<p align="center">
<img src="docs/assets/readme/simulation.png" alt="Figure 2：多人物模拟的一轮事务——信息防火墙、规则裁决、白名单归约与原子提交" width="100%">
</p>
<p align="center"><sub><b>Figure 2.</b> 一轮模拟事务。四名角色从同一个回合起始快照获得各自的 allow-list 观察，只能检索自己的记忆，产出不含状态补丁的 ActionIntent；裁决、白名单归约与连续性检查通过后才原子提交，事件日志可完整回放。</sub></p>

内置「静默航线」原创封闭调查场景，包含四名角色及完整的 10–12 轮流程。角色依据获准观察的信息和自身记忆行动，经过规则裁决的事件才会更新世界状态。

```bash
whatifstarrail validate
whatifstarrail run --policy heuristic --seed 42
whatifstarrail run --policy scripted --seed 42 --rounds 5
whatifstarrail step RUN_ID
whatifstarrail resume RUN_ID --rounds 3
whatifstarrail replay RUN_ID
whatifstarrail inspect RUN_ID --character dan_heng --round 3
whatifstarrail metrics RUN_ID
whatifstarrail export RUN_ID
```

模拟器支持暂停续跑、状态哈希验证、默认脱敏导出，以及显式选择的完整研究 trace 导出。`heuristic` 策略的台词、提问对象等由种子决定（同一种子可复现，换种子会得到不同对白），`scripted` 固定不受种子影响，作为基线；`llm` 策略走 JSON 模式并逐条校验，失败时退回离线行动，CLI 与页面会列出每类回退的次数和原因。见 [两分钟模拟演示](docs/demo_guide.zh-CN.md)、[架构](docs/architecture.md) 和 [实现记录](docs/implementation_plan.zh-CN.md)。

## 配置

把 `.env.example` 复制为 `.env` 并填写，启动时自动读取（终端里已设置的同名变量优先）：

```dotenv
OPENAI_API_KEY=你的密钥
ASTRAL_OPENAI_MODEL=你有权限使用的模型名称
# DeepSeek、通义千问、Ollama 等兼容服务再加：
OPENAI_BASE_URL=https://api.deepseek.com
```

协议默认自动：设置了 `OPENAI_BASE_URL` 走 Chat Completions，否则走 OpenAI Responses API。在「连接与设置」可以改模型名、手动指定协议，并「⚡ 测试连接」；界面保存的模型名称优先于环境变量。

| 变量 | 用途 |
| --- | --- |
| `OPENAI_API_KEY` | 在线模型凭据，仅从本地环境读取 |
| `OPENAI_BASE_URL` | 可选兼容端点，使用该服务对应的密钥 |
| `ASTRAL_OPENAI_MODEL` | 伴游生成与模拟策略使用的模型名称 |
| `ASTRAL_COMPANION_DATABASE` | 伴游数据库，默认 `runs/companion.sqlite`（相对路径以项目根目录为准） |
| `ASTRAL_DATABASE` | 多人物模拟数据库，默认 `runs/astral.sqlite` |
| `WHATIF_BRIDGE_TOKEN` | 可选桥接服务的 Bearer 令牌，至少 24 字符 |

### 接入外部字幕工具

安装 `pip install -e ".[bridge]"`，配置 `WHATIF_BRIDGE_TOKEN`，运行 `whatifstarrail bridge`。接口固定绑定 localhost；`POST /v1/ingest` 使用来源、时间线与事件 ID 追加剧情并处理重复投递。[完整接入示例与协议](docs/bridge-api.zh-CN.md)。这不是游戏官方剧情 API，也不直接兼容其他工具的原生数据格式。

## 验证

```bash
python -m pytest
python -m ruff check .
whatifstarrail eval-companion -m 生成模型 --judge 评审模型   # 需要模型密钥
```

前两条每次推送到 `main` 和每个 Pull Request 都由 [GitHub Actions](.github/workflows/ci.yml) 自动运行，覆盖 Windows 与 Linux、Python 3.11 与 3.15，安装依赖范围内的最新版本；另有一组 Windows + Python 3.13 装上全部可选依赖（OCR、悬浮助手），和实际使用的组合一致。`eval-companion` 要调用付费模型，不放进 CI。

`eval-companion` 用 [18 个场景用例](evals/companion_cases.yaml) 测伴游生成：长度、纯文本、标题、不泄露旁支与未来剧情、不执行 OCR 注入等确定性检查，加上由另一个模型按人物、扎根、文笔三项打分。结果与方法见 [伴游生成评测](docs/eval-companion.zh-CN.md)。

单元与页面测试覆盖分支隔离、对话持久化、字幕版面解析与去重提交、推理模型 `<think>` 过滤、后台采集停止与错误恢复边界、归档完整性、并发事件去重、API 认证、模型上下文边界、完整页面交互，以及模拟器回放一致性和导出行为。测试使用离线或模拟模型，不代表已验证真实游戏画面或在线模型质量。

## 当前边界

| 能力 | 当前状态 |
| --- | --- |
| 游戏剧情接入 | 读取可见字幕；不会读取隐藏任务状态或尚未显示的剧情 |
| OCR | 一闪而过（不到约 0.5 秒）的台词可能漏掉，偶尔把句末「……」读丢、和下一句拼成一句；「？？？」说话人识别为旁白；支持手动补录和创建校正分支。实测见 [真实游戏字幕采集评测](docs/capture-eval.zh-CN.md) |
| 悬浮助手 | 普通窗口上已验证；星铁客户端要求以管理员权限运行，它在前台时的全局热键与焦点切换待实机确认 |
| 设定库 | 覆盖到 4.7 版本主线与 86 名人物；非可玩角色和支线设定还不全，`since` 以能确认的较晚版本为准 |
| 故事生成 | 模型可能偏离设定或剧透，角色内心属于推演 |
| 导入导出 | 支持本项目 v1 归档，验证引用后以新 ID 导入；不覆盖已有节点 |
| 部署 | 面向单机个人使用，无多用户账户隔离 |

<details>
<summary><b>项目结构</b></summary>

```text
app/
  streamlit_app.py           品牌入口与多人物模拟台
  companion_ui.py           剧情接入、分支、角色对话
  companion.css             伴游工作台独立样式
  assets/                   角色素材与界面资源
src/astral_agents/
  companion.py              故事图、提示词与流式生成
  subtitles.py              画面变化检测、OCR 参数、按版面拼出说话人与台词、去重提交
  overlay.py                悬浮助手：pywebview 窗口、截屏排除、全局热键、页面可调用的 API
  overlay_ui/               悬浮助手的 HTML / CSS / JS
  lore.py, lore/            星铁设定库：实体链接、按版本防剧透、生成时的 world_notes
  companion_eval.py         伴游生成评测
  companion_models.py       节点、归档、角色卡与接入契约
  env.py                    .env 读取与默认数据库路径
  capture_service.py        后台采集生命周期与状态
  screen_owner.py           字幕区域里显示的是哪个程序（被遮挡时暂停识别）
  bridge_api.py             本地认证 API
  domain/                   数据模型与不变量
  simulation/               策略、规则裁决与确定性归约
  memory/                   私有记忆与检索
  storage/                  模拟事件与快照存储
  narrative/                已确认事件驱动的章节生成
  evaluation/               自动评估与审计
  cli.py                    命令行入口
evals/                      伴游评测用例
scenarios/sealed_transport/ 内置原创调查场景
tests/                      单元、集成与页面测试
docs/                       使用指南、架构与实现记录
  assets/readme/            README 配图
runs/                       本地数据库（Git 忽略）
exports/                    模拟导出文件（Git 忽略）
```

</details>

<details>
<summary><b>改名与已有工作区</b></summary>

仓库、安装包和页面统一使用 **WhatIfStarRail · 星铁如果说**。推荐命令为 `whatifstarrail`，旧命令 `astral` 仍然可用。

为兼容已有脚本和数据，Python 导入路径 `astral_agents`、`ASTRAL_*` 环境变量和现有数据库文件名继续保留，无需迁移记录。已有克隆更新远端并重新安装即可；本地文件夹不必改名：

```bash
git remote set-url origin https://github.com/JaspinXu/WhatIfStarRail.git
python -m pip install -e ".[dev,capture,llm]"
```

</details>

## Star History

如果这个项目让你想起了某个「如果」，欢迎点一个 Star，让更多开拓者看到它。

<a href="https://star-history.com/#JaspinXu/WhatIfStarRail&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=JaspinXu/WhatIfStarRail&type=Date&theme=dark">
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=JaspinXu/WhatIfStarRail&type=Date" width="100%">
  </picture>
</a>

## 内容与授权

本项目是非官方、非商业研究与同人原型，与 HoYoverse 无隶属或背书关系。**Honkai: Star Rail / 崩坏：星穹铁道** 及其人物、世界观归相应权利人所有，生成故事不属于官方剧情。

内置调查场景、异常、线索与私有目标为原创实验内容；公开角色素材及来源见 [素材说明](app/assets/README.md)。README 配图和悬浮助手名牌上的角色头像来自官方角色页的公开素材，仅作非商业展示；头图背景由图像模型为本项目绘制，命途徽记是本项目原创线稿。代码按 [MIT License](LICENSE) 发布，该许可不授予第三方角色素材的权利。
