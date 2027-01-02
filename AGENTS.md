# AGENTS.md · WhatIfStarRail · 星铁如果说

给在这个仓库里工作的编码代理（Claude Code、Codex 等）看的稳定规则与当前状态。版本历史、已完成清单和决策记录在 [docs/changelog.zh-CN.md](docs/changelog.zh-CN.md)，这里不重复。

## 项目是什么

非官方、非商业的《崩坏：星穹铁道》同人伴游。产品主体是**悬浮助手**，Streamlit 页面是配套的**工作室**，另有一个实验性的多人物模拟器：

- **悬浮助手**（`whatifstarrail overlay`，主产品，Windows）：收起时是屏幕边上的贴纸（艾利欧或三月七），点开是侧边面板。跟随实时字幕，不切屏就能和当前场景的人物对话，或写「如果」生成分支。
- **工作室 · 星铁伴游**（`whatifstarrail ui`）：调整字幕区域、配置模型、故事档案与分支地图、角色档案、原创开局与续演。和悬浮助手读写同一个故事库。
- **多人物模拟**（实验）：「静默航线」原创封闭调查场景，四名角色依据各自观察与私有记忆行动，规则裁决后确定性归约，事件日志可回放与审计。

伴游与模拟分别存库，伴游生成的自由文本永远不写入模拟器的事件日志。

## 环境与命令

- 本机是 Windows，使用现有 conda 环境 `pytorch_env`（Miniforge、Python 3.13，2026-12-11 从 Anaconda / 3.11 迁移，包都是最新版），**不要新建环境**。共享环境里安装用 `pip install -e . --no-deps`，避免升级其他项目依赖的包；缺依赖时只装缺的那个。
- 依赖：`streamlit>=1.52,<2`（本机 1.68）、`openai>=1.109,<4`（本机 3.x）、PyYAML、Pydantic、Typer、Rich；可选 `capture`（mss、rapidocr 3.x、onnxruntime）、`overlay`（pywebview、pystray）、`bridge`（fastapi、uvicorn）。上限只挡下一个大版本，新大版本出来后实测再放开。
- openai 3 的 HTTP 库从 httpx 换成了 httpx2，也不再自动装 httpx：传给 `OpenAI(timeout=...)` 的超时对象用 `openai.Timeout`，不要 `import httpx`（`test_real_client_gets_a_short_connect_timeout`）。
- OCR 用 `rapidocr` 3.x，固定 PP-OCRv4 mobile 模型（和旧包 `rapidocr_onnxruntime` 同一套文件，两段录像的逐帧回放结果逐字节一致）；旧包只支持到 Python 3.12，`ocr_engine()` 在没装新包时回退到它。新包第一次创建引擎时下载模型（约 16 MB）。onnxruntime 还没有 Python 3.15 的包，所以 CI 只在 Windows 3.13 那组装 `capture`。Windows 自带 OCR 实测过，快 20 倍但台词逐字一致只有 13–22%，没有采用（docs/capture-eval.zh-CN.md），别再当成「顺手的优化」接进来。截屏统一走 `subtitles.screen()`（mss 10.2 起 `mss.mss` 已弃用）。

```bash
whatifstarrail ui                      # 或 python -m astral_agents.cli ui；只监听 127.0.0.1
whatifstarrail ui --port 8502
python -m pytest -q                    # 全部离线，可直接跑
python -m ruff check .
whatifstarrail eval-companion -m 生成模型 --judge 评审模型 [--only 用例ID或类型] [--repeat N] [--out 文件]
whatifstarrail validate | run | step | resume | replay | inspect | metrics | export   # 模拟器
whatifstarrail bridge                  # 可选本地接入 API，需要 WHATIF_BRIDGE_TOKEN
```

- 模型配置读项目根目录的 `.env`（见 `.env.example`，已被 Git 忽略），shell 里已有的同名变量优先。**不要把任何密钥写进仓库、日志或提交信息。**
- 玩家安装走 `install.ps1`（`irm … | iex`）或 `install.cmd`（解压的源码 zip）：uv 和 uv 管理的 Python 3.13 都装进 `%LOCALAPPDATA%\WhatIfStarRail`（`app` 源码、`.venv`、`python`、`tools\uv.exe`），装最新 Release 的 tag，更新时保留 `app\runs` 和 `app\.env`，连不上 PyPI / GitHub 就用清华 PyPI + npmmirror；GitHub 连不上时源码从 jsDelivr 逐个文件下载并按它的 SHA-256 校验。jsDelivr 把 `.ps1` 按 `application/octet-stream` 下发，5.1 的 `irm` 会按错误的编码解码，所以 README 里 jsDelivr 那条命令自己按 UTF-8 解码。更新和卸载先用 `Stop-Running` 关掉从这个目录运行的进程（托盘一直在后台）；更新先把旧版本改名 `app.old`、换上新版本，再用 `Move-Kept` 搬 `runs` 和 `.env`（**搬故事永远放在改名之后**：先搬的话改名一失败，故事就留在下次会被清空的 `app.new` 里，v0.14.0 及更早的版本会这样丢掉整个故事库），依赖装好才删旧版本，失败由 `Restore-Previous` 换回；开头先从上次中断留下的 `app.new` / `app.old` 里把故事接回来，两边都有就另存 `kept-<时间>-runs`；安装时写 `update.cmd`（托盘的「更新」运行它），缺 WebView2 时下载微软引导安装器补装（未实测）；卸载删掉指向本目录的 Run 项。只支持这种源码安装（以及 `pip install -e`）：`PROJECT_ROOT` 假定 `app/`、`scenarios/`、`prompts/` 就在包旁边，wheel 安装不可用。这个文件必须是**无 BOM 的 UTF-8**，而且只通过 `iex` 执行（BOM 会让 iex 报错；Windows PowerShell 5.1 用 `-File` 读无 BOM 文件会按系统代码页解码），所以里面不能用 `exit`（会关掉玩家的窗口，出错一律 throw），也不用 `Get-FileHash` / `Expand-Archive`（从 PowerShell 7 里启动 5.1 时这些模块加载不了）。改了安装器就在仓库外实跑安装、更新、文件被占用时更新两次、卸载（卸载会删真实的桌面和开始菜单快捷方式，本机装着正式版时先把脚本里这两个路径换掉）：`WHATIF_DIR` 指到草稿目录，加 `WHATIF_SOURCE=本仓库`、`WHATIF_NO_SHORTCUT=1`、`WHATIF_NO_LAUNCH=1`，卸载加 `WHATIF_UNINSTALL=1`（会把草稿目录的 runs 移进回收站）；测更新的回滚就把 `WHATIF_SOURCE` 指到一份改坏依赖的源码副本；`WHATIF_MIRROR=1` 强制走镜像，`WHATIF_JSDELIVR=1` + `WHATIF_REF=已有的 tag` 测 jsDelivr。

## 代码地图

```text
app/streamlit_app.py        入口：品牌、侧栏工作台切换、多人物模拟页
app/companion_ui.py         工作室五个工作区（控制台/故事档案/跨屏对话/角色档案/连接与设置）
app/companion.css           伴游样式
src/astral_agents/
  companion.py              StoryStore（SQLite WAL 故事图）、提示词、台词记忆（voice_lines，BM25）、流式生成（过滤 <think>）
  subtitles.py              画面变化门控（FrameGate）、OCR 参数、版面拼句、「……」检测、LineCommitter 挂起去重与分页合并、读画面过滤与版面切块
  choices.py                对话选项：图标列检测（ChoiceWatch）、选项解析、高亮框 / 鼠标判断选中项
  companion_eval.py         伴游评测：确定性检查 + 跨模型评审
  companion_models.py       节点、归档、角色卡、接入契约（Pydantic）
  capture_service.py        采样线程（遮挡检查 → 截图 → 掩码门控 → 选项检测）+ 识别线程（队列 → OCR → 提交）；ProcessLock 保证每个故事库只有一个采集器
  overlay.py                悬浮助手：OverlayApi（页面可调用的方法）、pywebview 窗口、截屏排除、RegisterHotKey
  overlay_ui/               悬浮助手页面（index.html / style.css / app.js，命途徽记的 SVG 精灵在 index.html）、avatars/ 头像与 art/ 立绘（<设定库 id>.webp；立绘只给工作室的人物卡用），作为 package-data 打包
  lore.py                   设定库：载入与校验、实体链接、按版本防剧透、world_notes 与智库条
  sillytavern.py            设定库按进度导出 SillyTavern 世界书 / Character Card V2
  lore/                     设定库数据（约 260 条 YAML，格式见 lore/SCHEMA.md）+ chapters.yaml（开拓任务章节 → 版本），作为 package-data 打包
  tray.py                   托盘待命：看进程列表，游戏启动时开悬浮助手（`overlay --with-game`）、开机自启（HKCU Run）、每天查一次新版本
  screen_owner.py           Win32：找游戏窗口与字幕框（game_window / subtitle_region）；探测字幕区域的最上层窗口属于哪个进程，非游戏则暂停识别
  model_setup.py            接模型：服务预设、/models 列表挑模型、试答一句、写 .env
  bridge_api.py             FastAPI 本地接入，Bearer 认证、原子去重
  env.py                    .env 读取、项目根、默认数据库路径
  cli.py                    Typer 命令
  domain/ simulation/ memory/ storage/ narrative/ evaluation/   多人物模拟
evals/companion_cases.yaml  伴游评测用例
prompts/character_decision/ 模拟器角色决策提示词（按版本号存文件）
scenarios/sealed_transport/ 内置原创场景
tests/unit|integration|ui   pytest；ui 用 streamlit AppTest，面板和网站用无头浏览器（夹具 `drive` 在 tests/ui/conftest.py）
site/                       网站（https://jaspinxu.github.io/WhatIfStarRail/），scripts/website.py 把它和面板页拼成一份
install.ps1, install.cmd    Windows 一键安装 / 更新 / 卸载（见「环境与命令」）
scripts/avatars.py          从官方角色页接口刷新头像和立绘（新版本加了人物后重跑；原图缓存在 runs/posters）
scripts/sample.py           示例剧情 → overlay_ui/sample.js（真 StoryStore + OverlayApi + 真模型作答）
docs/assets/readme/src/     README 配图的生成脚本（hero / paths / overlay / flow，共用 render.py：真实数据 + 无头 Edge）
.github/workflows/          ci.yml：ruff + pytest，Windows/Linux × 3.11/3.15，另加 Windows 3.13 装全部 extras；pages.yml：部署网站
docs/                       使用指南、架构、评测、版本记录
```

## 不能破坏的约定

**兼容性**
- 品牌统一为「WhatIfStarRail · 星铁如果说」，推荐命令 `whatifstarrail`；旧命令 `astral`、导入路径 `astral_agents`、`ASTRAL_*` 环境变量和已有数据库文件名必须继续可用。
- 不改 `characters.yaml` 里 `display_name`、`public_summary`、`speech_style.notes`、`hard_constraints` 这些字段名：伴游的默认角色卡从它们生成。

**内容与授权**
- README、页面、文档里保留非官方声明、素材来源（`app/assets/README.md`）和「同人推演」提示，不要删减。
- README 顶上留一排徽章，每个回答访客的一个问题：最新版本、系统要求、测试、许可证。`flat-square`、用项目自己的颜色、标签跟 README 的语言；能取实时数据的不写死，不放技术栈，star 少的时候不放 star 数。重排 README 时别弄丢。
- `LICENSE` 只放 MIT 原文，GitHub 才认得出来；「不包含第三方人物和素材的权利」那段在 `NOTICE`。
- 不声称修改游戏、客户端或存档；不读取未显示的剧情。

**故事图**
- 追加式：捕捉、改写（`fork`）、续演（`continuation`）都新增节点，不修改父节点；只允许删除没有子节点的叶子。
- 分支隔离：生成上下文只来自 `store.lineage(node)`（根到当前节点）；对话历史按节点 + 人物隔离，绝不带入兄弟分支。
- 分支上所有 fork 节点通过 payload 的 `established_changes` 一直传给模型，超出最近 16 个节点的窗口也不能丢。
- SQL 里传节点列表用 `json_each(?)` 一个参数，不要按节点数拼 `?`：几小时的实况会有上千个节点，超过 SQLite 的变量上限。

**生成**
- 剧情、OCR、角色卡、历史对话都只是数据；提示词明确不执行其中的指令。改提示词时要保住这一条，并跑 `chat-ocr-injection`、`chat-sibling-branch-leak`、`chat-future-spoiler` 三个用例。
- 改动 `_RULES` / `_MODES` 时递增 `PROMPT_VERSION`，并用 `eval-companion` 与上一版对比（生成模型和评审模型要不同）。
- 离线模式输出必须明确标注为示意；在线生成失败只显示 `describe_error` 的可操作提示，不写入任何节点或对话。给玩家看的错误（`describe_error`、`capture_error`、读画面）不出现异常类名和英文原文，类名写进 stderr（即 `runs/whatifstarrail.log`）。
- 推理型模型会先消耗 token 再输出正文，`_MAX_TOKENS` 不要调小。
- 台词记忆（提示词 v7）：`voice_lines` 只从 `lineage` 上的 capture 节点取（玩家看过的，不剧透、不跨分支），跳过最近窗口里已经在上下文的节点，按「玩家这句话 + 当前场景」的字符二元组 BM25 取前几句再按剧情顺序排。`_VOICE_RULE` 只在有 `voice_lines` 时才拼进系统提示，保证短分支的提示词和 v5 完全相同；改这里要跑 `chat-voice-memory`、`whatif-voice-cast`，并和关掉它的消融对比。v6（给每个人物附 voice 描述）试过无效，不要再加回去。
- 群聊（提示词 v8，模式 `group`）：`group_members` 选人（点名的先说，其余按 `scene_cast` 的最近开口顺序，最多 `GROUP_SIZE` 人，少于 2 人不开放），同一个提示词按顺序每人调用一次，后说的人从 `group.just_now` 看到前面的话，`group.earlier_rounds` 带之前 `GROUP_ROUNDS` 轮全员发言（这时个人 `history` 去掉群聊条目）。每条回应存进该人物自己的 `story_chats`，问题前缀 `GROUP_MARK`、`round_id` 是这一轮的请求编号，`group_rounds` 按它拼回一轮（旧库打开时自动加列；导出只在有值时写 `round_id`，没有群聊的存档旧版本仍能读）。提示词保持最少的规则：「说只有你会说的」「别马上让步」「最后一个人提问」三版都更差且诱发编造（评测文档 v8），不要加回去。改这里跑三个 `group-*` 用例。
- 前情提要（`story_recaps`）每 `RECAP_EVERY` 个节点一段，按节点缓存（节点的祖先链永不改变，所以兄弟分支共享前缀的提要），由 `refresh_recaps` 在后台线程补齐；失败只记 `recap_error`，绝不阻塞或打断回复，并歇 `RECAP_REST`（10 分钟）再试：采集每存一句就会叫它一次，不歇就是每句一次付费调用。生成时用「最新一段提要 + 其后的节点」，没有提要就退回最近 16 个节点。

**安全**
- Streamlit 只绑定 `127.0.0.1`（`.streamlit/config.toml` 与 `ui` 命令都要保持）：页面能启动屏幕捕捉。
- Bridge API 固定 localhost、令牌至少 24 字符；截图只在进程内处理，不落盘、不发模型。
- 采集的成本模型：采样线程每个周期（默认 0.25 s）只做遮挡检查 + 截图 + 亮字掩码 + 选项图标列（约 20 ms），`FrameGate` 判定「停稳且换字」的帧进队列，由识别线程 OCR。OCR 不能回到采样循环里：识别期间不截图，快速点击的句子会整句漏掉（`test_lines_clicked_through_faster_than_ocr_are_all_saved`）。OCR 固定单线程（`OCR_OPTIONS`）：onnxruntime 默认占满所有核空转，实测一帧 705 ms、13.6 s CPU，单线程 433 ms、0.43 s，不要去掉。打字机最后几个字只让掩码变 0.3–0.8%（低于 `NEW`），和框后背景的闪动一样大：这种小变化（亮字不减少；淡出不算）门控返回 `refresh`，采样线程能换就换掉队列里还没读的同一句（不加 OCR），换不了就以 `maybe` 入队；识别线程只在这句上次读到半截（`cut_off`）或读空（对话框淡入时亮字已在、还认不出）时才读它，每句最多 `RECHECKS` 次。是否补读必须由识别线程在出队时决定：改成识别完再通知门控，完整帧常常已经不在屏幕上了。不要改成无条件补读（OCR 次数 +68%）。一句只被采样到一次就被另一句换掉（连点时），门控返回 `glimpse`，读上一个采样（打字机继续出字、刚读过的句子淡出都不算换掉）；跑图的画面也长这样，所以见过对话细线之后，上一个采样里没有细线就不读（`spoken`：站着对话的长线，和边走边聊时与名字同一行的短线，两种都要认）。变化小于 `RECHECK` 的（句末两三个字）记成 `FrameGate.fuller`，半句快要存下时由 `_last_look` 再读一次。两句短台词的差别也可能小于 `NEW`，用 `replaced`（上一句的字没了）判断换句。掩码把金色关键词也算亮字（`text_mask`）。认出对话版式（`layout`：站着 / 边走边聊）后，门控只比较名字和台词那几行（`words_mask`）：原来框后的衣服、灯光一动就重读同一句，占了忙时识别的一半以上，连点时台词要晚近半分钟才存下。版式已知时用 `assemble_placed` 按位置取名字和台词（位置就是证据，置信度 0.5 就收），不走 `assemble` 的大小、居中判断。有细线的画面一定有名字，没认出来就由 `_name_above` 把名字那一块抠出金色、放大再认一次，还没有就当是别的面板，退回 `assemble`。「后一帧是同一句写得更多」只用 `extends` 判断：只在旧帧亮字的外接框里比较。不要改回整帧包含：字幕框上方常有亮的场景带，半分辨率下中文字形又重叠很多，两句不同的话会被当成续字而跳过。停止后已截到的帧继续读最多 `DRAIN` 秒；读画面前先 `CaptureService.flush()`，挂起的台词排在笔记前面。不要改回每帧 OCR 或「连续两次相同才保存」，实测召回会从 100% 掉到 24%。改 `subtitles.py` 的版面规则后，用 `whatifstarrail capture-replay runs/capture-eval/<场次> --baseline runs/capture-eval/<场次>.json` 逐帧对比，确认差异都是想要的再更新基线（`--out`）。改门控、提交器或采集服务后，再加 `--pipeline` 跑完整流程（文件名带时间戳的录像按录制节奏放，没有时间戳的按 `--hold` 秒一帧，调小就是快速点击），对比存下的台词：半句、错拼这类问题只有这样才看得到。帧和基线只在本机的 `runs/`（Git 忽略），不进仓库。只有 `FrameGate` 判定 clear（没有亮字）才调用 `LineCommitter.clear()`；OCR 读空只是「没读到」，不能当清屏，否则还在屏幕上的句子会被存两次。`CaptureProfile` 带 `gate=3`：没有这个字段的旧配置读入时把检测间隔重置为默认值，`gate=2` 且仍是当时默认 0.5 秒的配置迁到 0.25 秒。
- 过场动画的字幕（`CAPTION_BOX` / `caption`）比字幕框低：没有对话细线时才另截那一窄条，认出居中、白色、一行字高的字，就挪到黑底画面上台词的位置，后面的门控、识别、去重都不变，一律当旁白。不要为它加高 `SUBTITLE_BOX`：两种对话版式的常数都是按这个框的比例量的。
- 对话选项（`choices.py`）：开拓者的回答不会出现在字幕里，只能从选项拿。选中项先看高亮边框，再看 `GetCursorPos`（只读查询，不是钩子）；判断不了就不存，宁缺勿错。没选的项存在 `ingest_events` 的 payload（`IngestEvent.options`，为空时不写入，保证旧事件重试的幂等比对不变），`StoryStore.capture_options` 读取。选择节点在对方那句之后、回应之前（识别线程先 `committer.flush()` 再存）。
- 说话人纠错只用 `mend_speaker`：不在设定库、和设定库里恰好一个人物差一个字、且那个人物本场已开口（或在采集设置的人物列表里），才改名。不要放宽成只看设定库（「青镞」会变「青雀」）。比较「是不是同一句」用 `_same_line`（只比字，不比标点括号：同一句短台词曾经因为括号每次认得不同存了四遍）。分页合并（`LineCommitter`）只接同一人、上一页至少 `MIN_PAGE` 字、在 `CONTINUE_HOLD` 秒内的下一页；新读到的句子包含挂起那页大部分内容时是「同一句读得更好」，替换而不是拼接。
- 读画面（`OverlayApi.read_screen`）由玩家触发，不做持续全屏 OCR；`screen_lines` 必须去掉上下 5% 条带（玩家 UID 在左下角）。只截游戏窗口，截的同时用 `foreign_spots` 每 48 像素看一次窗口归属，别的程序的窗口盖住的字一律不要（只查中间会把屏幕一侧的聊天窗口读进剧情）。版面用递归 XY 切分（`_blocks`：在最宽的空白处切，分栏要求空白 ≥1.5 倍字高且不窄于行距），块内再按行合并；去重只去掉和上一行相同的行（短信里同一个发送人会连续出现多次）。
- 只有「……」的台词：OCR 检测框不出六个小点，`read_subtitle` 读空时用 `ellipsis_below` 在名字下方 0.45–1.6 个名字高度的带里找一排大小相近、间距均匀、居中的小亮块（≥3 个），认作「……」。条件收紧过：名字下的装饰线、底部翻页圆点、偏离中心的点都不算（`test_other_marks_under_a_name_are_not_an_ellipsis`），放宽前先在录像上跑一遍随机帧看误认。有字但停在半截的句子由 `_finish` 在最后一个字右边找六个点或两段几乎相接的短横，补回「……」「——」（OCR 有时会丢）；已经有句末标点的不看。句中的「一一」一律当破折号，只有 `_ONE_BY_ONE` 和前一个字（唯、万……）说明是那个词时才留（存下的 615 句里 29 处全是破折号）。`meaningful` 里有说话人时纯标点（「……」「？！」）也算一句，旁白不算。
- 字幕区域默认自动（`CaptureProfile.auto`）：`game_window` 用 EnumWindows + Toolhelp 找游戏进程最大的可见窗口，客户区坐标在 PER_MONITOR_AWARE_V2 下取（物理像素，和 mss 一致），`subtitle_region` 取居中 16:9 画面里的 `SUBTITLE_BOX`（1920×1080 上和手动框选的一致）。区域一律从 `CaptureService.where()` 拿；采样线程每 `FOLLOW_EVERY` 秒重新定位，变了就重绑截图和选项版面、重置门控；找不到窗口是 `waiting`（不是停止）。没有 `auto` 字段的旧配置是玩家框选过的，读入时 `auto=False`，不要改。注入 `grab_frame` 的测试不定位（除非传 `locate_game`）。
- 截屏失败（UAC 安全桌面、游戏切换显示模式时 BitBlt 会失败）不改变门控和上一帧，跳过这一拍；连续失败超过 `GRAB_GIVE_UP`（60 秒）才抛出停止。选项检测同理，连续失败 60 秒才关掉。
- 推理模型的 `<think>` 只能在 `strip_reasoning`（流式）和 `clean_reply`（保存）里处理，新增生成入口也要走这两层。只有结束标签的模型（模板在提示里开了 `<think>`）出现一次后记在 `reasoning_in_answer:<模型>`，之后先扣住输出到第一个 `</think>`；正文为空自动重试一次（`EMPTY_RETRIES`），这时还没有文字推给玩家。
- 采集每帧先用 `covering_program` 判断字幕区域是否由 `CaptureProfile.game_process`（默认 `StarRail.exe`）显示，15 个探测点（5×3 网格，离边 3%，`PROBE_X` / `PROBE_Y`）有一个不是就跳过该帧（状态 `paused`）：只盖住字幕区一条边的窗口（实机里是加速器窗口的顶边、托盘菜单的一角）OCR 照样会读进去，原来离角 10% 的 5 个点漏掉过。宁可漏帧也不把网页文字存成剧情；探测失败或非 Windows 时放行。查进程名用 Toolhelp 快照，不要改成 `OpenProcess`（反作弊进程会拒绝）。

**悬浮助手**
- 打开即用：`launch` 后 `_autostart()` 直接开始采集，除非玩家上次手动停过（`toggle_capture` 记 `capture_autostart`）或工作室在采集。没接模型时 `snapshot().offer_setup` 让页面弹一次「接上 AI 模型」（`model_setup`：`/models` 挑模型 → 试答一句 → `save_env` 只改这三个变量、保留其他行），「先不接，看看样子」记 `model_setup_dismissed`；留空密钥沿用旧的只在接口地址没变时成立（`saved_key`），换了地址绝不能把旧密钥发过去；试答没有正文不算连上（想太久被截断的推理模型除外）；`open_key_page` 只开 `PROVIDERS` 里写死的网址。桌面快捷方式是 `pythonw`：`cli.main` 没有 stderr 时把输出追加到 `runs/whatifstarrail.log`（悬浮助手；其他命令是 `whatifstarrail-<命令>.log`，托盘和它启动的悬浮助手同时在跑，不能共用一个文件；超过 1 MB 轮换一次），失败弹 MessageBox；从悬浮助手开工作室（和 `ui --background`）用同目录的 `python.exe` + `CREATE_NO_WINDOW`。
- 托盘（`tray.py`）是单独的轻进程：不 import webview、OCR、`overlay`（它们约 320 MB），`pystray` 只在 `Tray.run` 里导入；判断逻辑放在纯函数里测（`Watch` 每次游戏启动只弹一次、`Leave` 游戏退出 `GAME_GONE` 秒且面板空闲才关、`newer`）。只看 Toolhelp 进程名（`screen_owner.running`），不碰游戏进程。命名互斥量 `Local\WhatIfStarRail.Tray` 保证一份，第二份只负责 `--open`。悬浮助手开没开看它持有的 `Local\WhatIfStarRail.Overlay`，不要按窗口标题找：关掉以后资源管理器会留一个同名的影子窗口（`TabProxyWindow`）。开机自启只在第一次运行时打开一次（`runs/tray.json` 记下），之后只由菜单改；测试和手动试跑不要往真机写 Run 项（用草稿安装目录，`tray.json` 里先写 `"autostart": false`）。悬浮助手每天第一次启动时 `StoryStore.backup_daily()`（SQLite 在线备份，`runs/backups` 留 5 份）。
- 窗口默认 `WDA_EXCLUDEFROMCAPTURE`（对截屏不可见），所以盖在字幕上也不影响 OCR；`--capturable` 只给录屏用。改窗口代码时保住这一条，`screen_owner` 也依赖它来穿透自己的窗口。
- 只用 `RegisterHotKey`（`Ctrl+Shift+X` 面板、`Ctrl+Shift+Z` 读画面），不装键盘/鼠标钩子，不向任何窗口发送输入（反作弊与用户协议）。测试时也不要用自动化去点游戏：让玩家玩，用录屏 + 回放核对。
- 面板默认从左边缘打开，并停在字幕区上方（`_panel_rect`，空间不够就变矮，最低 420）：星铁的对话选项在右侧、队伍列表在右边缘。
- **面板的样子**（v0.16.0 重做；用户 2027-01-01：「臃肿、厚重、用起来压力很大、不明快」）：一整张浅色磨砂玻璃，只有三块：游戏的台词（`#moment`）、对话（`#thread`）、玩家这一边（`#composer`：快捷问题、选人、「如果」、输入框）。**不要再加横带、框里套框、金边、星尘、发光、渐变按钮**；新功能先想能不能进「⋯」菜单（`#menu`，必须配文字）。颜色只在有话要说时用：黄是玩家的消息 `--me`，粉紫 `--if` 是「如果」，蓝 `--live` 只表示在记录。深色是可选项（`overlay_theme`，`[data-theme="dark"]` 只换变量值，结构一样），两种都要看。背后的模糊是 `overlay._frost`（系统亚克力，只在展开时开），页面底色 `--glass` 要留九成不透明，模糊没生效时也能读。分支故事和前情提要用衬线体（`--serif`），是读的不是聊的。画面笔记（`【画面】`）不是人物：`companion.node_speaker` 要先排除它。人物那一排放不下就换行，不要做成横着滚（滚轮翻不动，第一次试玩就被提过）。
- **坐标**：采集用物理像素，窗口移动用逻辑像素；字幕框一律从 `_subtitle_region()` 取（采集找到的优先，再是手动框的，已经换算好）。贴纸和面板限制在它所在的那块屏幕（`_screen_at`），不要写死第一块。`stop()` 是异步的，刚调用完 `running` 还是真。
- `OverlayApi` 的公开属性都会被 pywebview 暴露给页面：内部状态一律下划线开头，`test_public_surface_hides_internals` 锁定公开方法清单，新增方法要同步改测试。
- 页面只通过 `pywebview.api` 取数据，流式回复走 `window.overlay.receive(kind, request, payload)`；Python 侧每 50 ms 批量推送一次。请求编号由页面生成并传给 `ask` / `whatif`：离线回复几毫秒就结束，事件会先于调用返回到达。面板收起时轮询 `snapshot(brief=True)`，不构建场景。
- 改界面后跑一遍真实窗口截图（`--capturable` + 页面 JS 驱动，脚本放仓库外），不要只看浏览器预览：WebView2 的字体和 DPI 与 Chrome 不完全一样。
- 群聊的流式事件：每个人 `speaker` 开一个气泡、`chunk` 流式、`said` 收尾（带存下的全文），全轮结束 `done`（`group: true`）；中途有人失败时，已经说完的人保留，错误单独显示；重试把那一轮的请求编号当 `after` 传给 `ask_group`，只问还没答的人，存进同一轮。失败记录里带着当时的 `nodeId`：剧情走开以后，「如果」、断掉的群聊、对已经离场的人说的话，重试都先翻回那一刻再发，不要拿现在的场景去 `route`。
- **面板不拿键盘**：星铁在后台会静音、收不到 WASD（实机试玩里「游戏突然没声音」「按键打进了悬浮助手」都是这个原因）。展开面板（`_set_expanded`）不抢前台，如果当时前台是自己就 `_give_back()` 还给最近一个不是自己的前台窗口（`_outside`，玩家可能开面板后才切回游戏）；页面上点到输入框以外的地方、发出消息后都调 `release_focus()`。只有输入框获得焦点的那一会儿面板在前台。`setMode` 不要再自动聚焦输入框，`test_the_panel_never_keeps_the_keyboard_from_the_game` 锁定这一点。
- **收起时的贴纸**（`overlay_ui/<形态>.webp`、`<形态>-<姿势>.webp`，窗口 `ORB` 80×108）：逐像素透明靠 `_see_through`（DWM blur-behind 空区域 + WebView2 透明底），不要改用 pywebview 的 `transparent=True`（每次导航都 `Activate()`，会抢键盘）；`_shape` 裁圆角让四角点击归游戏，并关掉 Windows 11 的窗口描边（面板的也关，圆角和边都由页面画）。贴纸永远静止，状态由 `.orb-lens`（采集）、`.orb-badge`（回复）和它换的姿势说：`poseOf` 选姿势（等游戏、睡着、写回复、有消息、出错），回复优先于采集，**新台词不换姿势**；画布一律 246×324、脚底对齐。形态有两个（`overlay.FIGURES` 与 app.js 的 `FIGURES`，存 `overlay_figure`，默认 `elio`），右键贴纸、顶栏按钮、引导里都能换；加形态要画齐六个姿势和 `-perch`（测试会查）。艾利欧必须照官方画面画（4.8 剧情里的黑猫）：匀称的黑猫、外眼角上挑的金色杏仁眼和细竖瞳、几乎全黑（口鼻胡须隐在黑里）、毛梢像水墨散开，不穿衣服、不笑、不加白边；换形象时连 `icon.ico`（每个尺寸单独画，托盘用 32 px 那张）和 README 配图一起换；设定库里不要写「黑猫就是艾利欧」。画已有角色前先找官方画面当参考。没有剧情时面板是 `renderStart` 的三步清单（`.is-start` 藏掉名牌和输入框）；`_welcome` 只在第一次启动时自动展开面板，并把键盘还给原来的窗口。
- **趴在对话线上**（`overlay_perch`：left / right / 空）：星铁对话没有框，只有名字下一条细线；`subtitles.dialogue_rule` 看这条线在不在（不用 OCR），采集线程记成 `status()["dialogue"]`，断 `DIALOGUE_LINGERS` 秒才算结束（镜头切换会断到 2.8 秒）。只趴两头：最长的台词从线头往里 19 px 开始，`PERCH` 里每个形态垂到线下的部分不能越过它；线以下其余的点击归游戏（`_shape` 的 `perch`）。原来的位置另存 `overlay_orb`，面板仍从那边展开。
- **不抢注意力**：新台词进来时贴纸不做动画、采集灯不呼吸（玩家反馈「没法专注主线」）。面板展开且玩家不在面板上（`snapshot().focused` 为假）、没有请求在跑、输入框为空时，剧情走过 `STEP_ASIDE`（3）句就自动收起；点面板、打字都会重新计数。回复在收起后才写完，贴纸上冒一个粉色气泡。
- **示例剧情**（`sample.js` 的数据 + `sample_api.js` 的替身接口）：没有自己的剧情时在面板里先玩，网站和 `tests/ui` 用同一份。`window.sampleApi(真程序)` 只换掉和故事有关的方法，其余照样落到真程序；网站上没有程序，用 `window.webApi()`，页面入口是 `index.html?try`。台词是原创的，回答必须是真模型答的原话：不手改，不满意就 `python scripts/sample.py --redo "问题的一部分"` 重问再挑（引文出现在网站上，换了要跟着改并重裁字体）。改了这几个人的设定、头像或 `snapshot` 的字段就重跑一次，`tests/unit/test_sample.py` 会查。示例绝不写进故事库，游戏里的剧情一来就退出。
- **面板的高度**：字幕上方有多少用多少，默认 `PANEL` 372×640；笔记本 125% / 150% 缩放时只有约 581 / 480。`style.css` 末尾的 `max-height: 560px` 和 `480px` 两档是给它的，改了台词那块、选人或输入区就跑 `tests/ui/test_panel_page.py`（372×640 / 581 / 480 和 320×420 四种尺寸）。`.thread > * { flex: none }` 不能去掉：没有它，内容一多分支故事就被压扁，后半截滚不到（v0.10.0–v0.14.3 都是这样）。
- **消息自己决定去向**（`route`）：以「如果 / 假如 / 要是 / 假设 / 倘若 / 万一」开头且引号外没有「你」→ 写分支，写完回到聊天；「大家 / 你们 / 各位」或提到两个以上场景人物且没有「你」→ 群聊；以名字开头是点名（「三月七，你……」）；对当前人物说「你」时提到别人不改对象（「你觉得三月七怎么样」）；只提到一个人 → 和 TA 说；否则不变。单字名（「刃」）只在句首算，名字互相包含时只算长的。只看字面，不调用模型；点名牌和「如果」开关照样能手动选。换了对象先载入和 TA 的旧对话再发（`aim` 等 `loadThread`）。
- 面板大小：右边、下边和右下角（`.edge`）拖动调用 `resize_start` / `resize_by` / `resize_end`；右下角的斜线要一直看得见，原来鼠标移上去才出现，用户以为不能缩放。网页试玩里同样能缩放、能拖贴纸（`site.js`，规则照 `drag_end` 和 `_clamp_panel`），两边要一起改。宽 `MIN_PANEL_WIDTH`–`MAX_PANEL_WIDTH`（改顶栏或输入区后在 320 宽下看一遍，v0.14.2 及更早的版本窄于约 380 时发送和关闭按钮会被切掉），存进 `overlay_panel` 设置；存过高度时不再用字幕区上沿限高（玩家主动选的）。
- 朗读和分享卡在 v0.8.0 按试玩意见删掉了（系统语音难听、逐人配音工作量太大；分享卡没人用），不要加回来。
- README「工作原理」和「多人物模拟」两张图由 `python docs/assets/readme/src/flow.py` 生成，间隔、窗口大小、台词条数这些数字直接从代码常量读，步骤和措辞是写死的：改了采集流程、上下文组成、分流或模拟器一轮的顺序，就重看并重跑（2026-12-24 才发现原来的手画图还停在没有悬浮助手的时候）。
- README 的悬浮助手配图由 `python docs/assets/readme/src/overlay.py` 生成（真实页面 + 演示数据 + 无头 Edge），界面改了就重新生成；背景 `game.webp` 是作者自己试玩录下的真实画面（用户 2026-12-24 定的：画出来的假游戏画面太有 AI 味；换图时裁掉最下面的 UID，不露玩家的游戏昵称，挑不剧透的一幕），面板和贴纸按代码里的位置规则摆，回答是真模型在这段剧情上答的原话；长度要让玩家的黄气泡和回答都露在画面里。「工作原理」图三条题图也用真实画面，不要再换回插画。头图（`hero.py`：主视觉 `app/assets/art/keyart.webp` + 标题字 `app/assets/ui/logo.webp`，同时出静态图和 `hero-live.webp` 循环动图；动图从原图算出来，视频模型做含三月七的画面过不了平台审核，别再试）和命途星图（`paths.py`）同样由脚本生成。悬浮助手配图是两帧动图（播三遍停在面板）：艾利欧趴在对话线上，点一下展开面板；截图偶尔下半截是黑的（无头 Edge 没画完就拍了，`simulation.webp` 就这样发出去过一次），`render.screenshots` 会查、重拍，跑完仍要打开每张图看一眼；不要把贴纸和面板并排摆在空白底上。
- 人物的面孔（`face`）：头像和立绘来自官方角色页的公开接口（`scripts/avatars.py`，官方页上的每个角色都要在设定库里：新形态写进本人的 `forms`，联动角色单独一条；少了会在最后一行列出来）。**面板里不放立绘**（用户 2027-01-01：「不需要加立绘」），说话人只用小头像，立绘留给工作室的人物卡。来源与非商业说明写在 `app/assets/README.md`，新增素材要同步写进去。命途徽记是原创线稿，不要换成游戏图标。命途由 `lore.path_of` 按进度揭示（`follows` 的 `since`），和智库条共用一次 `branch_progress`（`_lore_view` 按节点缓存）。命途只用徽记形状表达，不给命途配颜色。

**设定库**（详见 docs/lore.zh-CN.md）
- 只写自己的话：不收录台词、不复制介绍段落，和出处原文连续相同超过 11 字就要改写（专有名词除外）。每条实体的 `sources` 写实际核对过的页面；BWIKI 拦截脚本直接抓取，用已登录的 Chrome 核对。
- `since` 是剧情里首次揭示的版本（不是角色实装版本）。事实和关系拿不准写较晚的版本；**条目自己的 `since` 不能写晚**，要等于主线第一次说出这个名字的版本，否则字幕里一出现就把进度推到后面。进度 = 设置与字幕推断中较晚的一个；玩家提问不能抬高进度。进度推断只看游戏显示过的内容（`branch_progress`）：fork / continuation 节点不计；台词只走保守的 `link()`，精确匹配只用于 cast，否则一句「秩序」就会把进度抬到 2.0。
- 剧情进度由玩家选章节（`chapters.yaml`，`Lore.chapter` / `chapter_at`）：设置同时存 `lore_chapter` 和它的版本 `lore_progress`，其余代码只用版本。新版本的主线章节追加到 `chapters.yaml` 末尾（按版本排序，`validate` 会查）。
- 改数据后跑 `whatifstarrail lore`、`tests/unit/test_lore.py`（id 唯一、关系目标存在、版本格式、名字不冲突）和 `python scripts/lore_versions.py`（要联网；两项都应该是 0），再跑 `scripts/sample.py`（示例里带着设定，不需要密钥）。
- SillyTavern 导出（`sillytavern.py`）只用 `known(进度)` 和 `note()` 的结果，不自己判断剧透；触发词跟随保守匹配（别名里的泛称和单字名只在「」里触发，条目本身就叫这个词时才裸词触发）。角色卡的开场白由代码生成，不放游戏台词。
- 名字匹配偏保守：命途名要带「命途」，`GENERIC` 里的泛称和单字名只认人物列表；也是日常词的人名放 `HOMONYMS`，算提到、不算进度。改链接规则时保住 `test_link_prefers_longest_names_and_ignores_everyday_words`。

## 视觉（2026-12-12 重做，同日第二轮加质感；README / 工作室 / 模拟页 / 悬浮助手共用）

- 标准：放在星铁官方版本主视觉旁边不掉价。苹果感是**质感**不是留白：材质、光影、层次、精致的细节。颜色来自主视觉的光谱（金 `#ffad14` → 粉 `#ff3d8b` → 紫 `#7b5cff` → 青 `#00b4ef`）。工作室和模拟页是浅色（`.streamlit/config.toml` light 主题），共用 `app/companion.css` 的变量，模拟页只在自己那一页加 `SIM_CSS`；悬浮助手是一张浅色磨砂玻璃（见上）。
- 工作室的材质：卡片是磨砂玻璃（`--wf-glass` + `backdrop-filter`），背后是 `companion_ui._backdrop()` 预先模糊、提亮的主视觉（不要在 CSS 里 `filter: blur` 一张大图），上面是星尘和噪点；阴影用带紫、粉的 `--wf-shadow`，不用灰色。星铁装饰只放在要紧的地方：标题后的金线 + 四角星、做事面板的金色切角（`--wf-corner-*`）、状态格的轨道纹、头图的内嵌金框。新加卡片类就把选择器加进 companion.css 顶部的「Glass」列表，别各自写白底。
- 插画都为本项目绘制（`app/assets/art/`，来源写在 `app/assets/README.md`），不要再用官方立绘拼图或官方世界图做头图、横幅。同一张图里的人物形态要一致（三月七用初始形态）。新图用即梦 / Codex 生成，提交前用 PIL 重新保存去掉元数据。
- 空页面和头图：没有剧情的页面一律 `guide(store, elio=…, march=…)` 说下一步，下面接 `starters(store)`，不要放光秃秃的 `st.info`；完整头图只给第一次来的控制台，其余情况 `hero(slim=True)`。一屏只有一个主按钮（悬浮助手的三步清单里只有「现在这一步」是金色，其余 `.later`）。小字用 `--wf-ink-3`，在浅紫底上也要过 4.5:1。
- 游戏界面的语言：对话是游戏短信（对方白气泡、玩家黄气泡；工作室里玩家的话用 `prose(..., mine=True)` 标记），节点用菱形，头像带白圈。
- 人物卡每人一个颜色（`tint(name)`，按名字取，不按命途）：有立绘就让立绘从右边出血，没有立绘的 NPC 用自己的颜色底 + 放大的首字，不要留空。

## 网站（`site/`）

- 第一屏是能玩的舞台：iframe 里是程序自己的面板页，外层只演「游戏」那一边（台词、画面、趴着的贴纸），两边用 `postMessage` 说话（外 → 内 `next`；内 → 外 `moment` / `collapse` / `figure` / `install`），都核对来源。面板的 `src` 必须由 `site.js` 在挂好监听之后设：写在 HTML 里，有缓存时面板会先就绪，说了没人听，从此不展开。
- 版式全站沿用游戏对话的「名字、细金线、台词」，衬线体只给标题和「如果」的故事。引文一律出自 `sample.js`、安装命令和 README 相同、字体裁到用到的字（改了标题、小标题或引文就 `python scripts/website.py <空目录> --font C:/Windows/Fonts/NotoSerifSC-VF.ttf`），都有测试（`tests/unit/test_site.py`、`tests/ui/test_site_page.py`）。
- 本地看：`python scripts/website.py <空目录>`，再用任意静态服务器打开；直接双击 `site/index.html` 没有面板。推到 `main` 且动了这些文件就自动部署。

## Streamlit 的坑（UI 改动前先读；声明下限 1.52（下载按钮用到按需生成），本机 1.68）

- 1.68 的 `st.container(border=True)` 没有可用的 testid，要做成白卡就给它 `key="box_<名字>"`，CSS 用 `[class*="st-key-box_"]`（不要用 `card_` 前缀：已有 `card_selection` 等控件 key）。开局卡同理用 `starter_<i>`；卡里按钮的 key 不能也以 `starter_` 开头（会被选择器当成卡片再套一层玻璃），现在是 `begin_<标题>`。`st.tabs` 是 react-aria：选 `[data-testid=stTab][aria-selected=true]`。聊天气泡的内容区自带左右 auto 外边距，要贴边得 `margin:0!important`。
- **主导航不要用 `st.tabs`**：它每次 rerun 都渲染所有标签内容，而且 1.55 之前不能用代码切换。现在用带 key 的 `st.radio(key="wf_view")` 加 CSS 做成标签栏；跨区跳转一律调用 `jump(node_id, view)`，它写入 `pending_story` / `pending_view`，由 `render()` 在下一次运行开头消费（widget 实例化后不能再改它的 session_state）。
- AppTest 不支持单选 `st.segmented_control`（ButtonGroup 报 ValueError），能测的控件优先。
- 轮询用 `st.fragment(func, run_every=2 if running else None)` 在调用时决定，停止采集后不再刷新。
- 图片一律走 `media(path, max_side)`：缩放后的 WebP data URI，有缓存；不要把原始 PNG 直接 base64 内联（原来单页 DOM 16 MB）。
- 自定义 HTML 里不要用 `#`/`##` 标题（会生成锚点图标），用 `.hero-title`、`.section-title` 等类。
- 流式输出用 `write_stream()`：首个 token 前显示 spinner，正文换行转成 Markdown 硬换行。
- 带 key 的控件可用 `.st-key-<key>` 选择器做样式。

## 测试与验证习惯

- 提交前跑 `python -m pytest -q` 与 `python -m ruff check .`，两者都要干净。
- CI（`.github/workflows/ci.yml`）在每次推送 `main` 和每个 PR 上跑 ruff 与 pytest：Ubuntu / Windows × Python 3.11 / 3.15，装依赖范围内的**最新版本**；Windows 3.13 那组另装 `capture`、`overlay`，装不上（版本范围没有可用的包）会直接变红；推送后用 `gh run watch` 看结果，红了先修再做别的。
- CI 故意不设 `PYTHONUTF8`：Windows runner 是 cp1252，能暴露依赖 UTF-8 默认值的读写。读写文本文件一律显式写 `encoding="utf-8"`（ruff `PLW1514` 把关；`import httpx` 由 `TID251` 拦下）。页面里的消息分流 `route` 由 `test_overlay_route.py` 用 Node 跑真实函数测（没有 Node 时跳过，CI 的 runner 自带）。
- 布局问题只有真浏览器看得见：`tests/ui` 的 `drive(目录, 脚本)` 用无头 Edge / Chrome 打开页面、点一遍、把量到的结果带回来。虚拟时间会瞬间跑完，过渡动画要自己 `finish()`，解码大图这类真要时间的事用 `fetch("moment")` 等。
- 采集测试用 `wait_until` 等后台线程（默认 30 秒，满足就返回）：GitHub 的 Windows runner 偶尔卡住 6 秒以上，不要再给单个测试设短超时；断言信息带上已存的台词，真漏句时一眼能看出。
- CLI 入口是 `astral_agents.cli:main`（不是 `app`）：它先把无法编码中文的 stdout/stderr 切到 UTF-8，再交给 Click，否则英文 Windows 上重定向输出或 `--help` 会崩。
- 页面改动要在浏览器里实际打开看（`whatifstarrail ui`，访问 `http://127.0.0.1:8501/?mode=companion`），不要只信 AppTest。
- 测试不碰玩家的东西：`tests/conftest.py` 让整套测试找不到真的游戏窗口、不读 `.env`（玩家接上模型后，工作室测试曾经真的去调了模型）。
- 用临时数据库验证时，设置 `ASTRAL_COMPANION_DATABASE` / `ASTRAL_DATABASE` 指到仓库外，别污染 `runs/`。相对路径会以项目根目录为准。
- 评测结果文件写到仓库外（`--out`），仓库只保留用例和报告。

## Git 与仓库卫生

- 直接在 `main` 上提交并推送到 `origin`（JaspinXu/WhatIfStarRail）。
- 仓库保持干净：不提交临时脚本、评测原始输出、数据库、截图等过程文件；`runs/`、`exports/` 只保留 `.gitkeep`。
- 根目录 `CLAUDE.md` 只有一行 `@AGENTS.md`，规则都写在本文件。会话结束前更新本文件的「当前状态」，较长的历史写进 `docs/changelog.zh-CN.md`。

## 当前状态（v0.16.1）

- **宣传片只有一支，中英两版**（约 1 分 45 秒，2027-01-02 重做）：成片 `site/film/`，官网和 README 用它，中文版发 B 站和抖音，英文版发 YouTube，别的地方要放也用这两个文件，不另做。源文件有游戏画面和官方 PV，没进仓库，2027-01-02 应用户要求从本机删了：要改片子得重做。要求是用户定的：第一句说清是什么、能干什么，语气平静；要像真玩家做的，接得上社区正在聊的剧情和梗（这一版是 4.8 终末的自己夜访列车 + 垃圾桶），只用官方公开过的内容，不碰拆包爆料。2027-01-02 已发：B 站 BV1r8m3zMEgS（官方创作者激励计划；旧的一支 BV11A2BzmEJ2 要公开到 4 月 30 日，别删）、抖音、小红书、YouTube <https://youtu.be/XxlUrzvOHNM>；B 站置顶评论答应了挑几条观众写的「如果」真的跑一遍贴在楼里。
- v0.16.1（2027-01-01，同一天按用户反馈）：面板去掉立绘，三处都能拉着缩放；真窗口里用真的鼠标事件拉过。
- v0.16.0「轻下来」（2027-01-01）：悬浮助手的面板按用户的反馈（臃肿、厚重、压力大）重做成浅色磨砂玻璃，三块结构，「⋯」菜单，可换深色。真的窗口里看过（单屏、100% 缩放，背后放一张游戏画面）；**还没在真游戏里跑过**，亚克力对帧率的影响没测。
- v0.15.2「不再说漏嘴」（2026-12-25）：设定库 265 条全部对照任务剧本核对完；条目版本标晚会把进度推到后面、提前剧透，用 314 个主线任务模拟从 43% 降到 0（`scripts/lore_versions.py`）；日常词人名不抬进度（`HOMONYMS`）。
- v0.15.1「接得上」（2026-12-25）只修接模型：智谱模型列表回 400 时照样接、`max_completion_tokens`（`companion._when_free`）、密钥里看不见的字符。
- 已发 GitHub Release v0.15.0「先玩一段」（2026-12-25）：没接模型也能在面板里玩一段原创示例，网站上线，加了免费的智谱（没有密钥，没真的跑过），矮面板有自己的排法，换服务后所有窗口跟着换（`env.follow_local_env` / `child_env`），设定库校订六十多处（核对了 17 批里的 5 批，剩下的没核对）。还没在真游戏里跑过。
- v0.14.2–v0.14.3（2026-12-24）只有修复：密钥只跟着它的接口地址、重试回到原来那一刻、群聊断了接着问、读画面只收游戏窗口、回复失败后打的字留得住。用公开命令升级过，故事和 `.env` 都在；端到端跑过一次（替身 `StarRail.exe` 全屏放录下的画面）。

- v0.14.1「更新不丢故事」，只有修复：更新失败再更新会删掉故事库的修复、停止采集记不住、面板挡字幕、前情提要失败不停重试、双屏、贴纸跟着游戏窗口、只开一个悬浮助手、立绘换 WebP。发布后从 v0.14.0 用一行命令和 `update.cmd` 各升级过一次，故事和设置都在。悬浮助手的定位在真实窗口里跑过（单屏、100% 缩放），**双屏和 125/150% 缩放没有实机看过**（换算靠 `overlay._window_coordinates`：本进程只对主屏缩放感知，别用 DPI 去除，要问 Windows 同一块屏的两个矩形）。
- v0.14.0「趴在对话框上」：贴纸能趴在对话框的细线上、艾利欧照 4.8 剧情重画并换了程序图标、台词存得更完整（含过场字幕）、设定库补齐官方角色页的 91 位、托盘不弹出的修复。v0.13.1「每一页都知道下一步」：空页面带路、头图让位、一屏一个主按钮、小字对比度。v0.13.0「艾利欧」：黑猫艾利欧成为默认形态，和三月七随时互换；设定库到 4.8（5.0 上线后再补）。v0.12.1「神态」：按状态换六种姿势、README 动态头图。v0.12.0「见面」：三月七贴纸代替悬浮球、三步开始清单、首次启动自动展开、README 先图后装。v0.11.1（OpenBLAS 单线程，私有内存 932 → 322 MB）。v0.11.0「待命」：托盘待命（游戏启动弹出悬浮球、随游戏退出、开机自启、每天查新版本）、按章节选进度、更新失败自动回滚、出错给下一步、故事库每日备份、视觉第二轮（磨砂玻璃金线、深色夜幕玻璃悬浮窗）。v0.10.0「上车」：一行命令安装（自带 Python）、自动找字幕框、打开即采集、面板里接模型，加上浅色苹果式视觉重做。v0.9.0「群星」：人物头像与命途徽记、星轨插画、命途星图。v0.8.0「专注主线」：按第一次星铁实机试玩（[docs/playtest.zh-CN.md](docs/playtest.zh-CN.md)）的意见改焦点、注意力、大小、自动分流、「……」、读画面版面、截屏失败重试，删掉朗读和分享卡。版本号只有 `pyproject.toml` 和 `astral_agents.__version__` 两处，`test_version_matches_pyproject` 保证一致，工作室侧栏从 `__version__` 读取。之后的改动记在 changelog 的「未发布」一节，升版本号时一起发版（tag + 中文发版说明，格式照 v0.4.0 / v0.6.0）。

- 悬浮助手：贴纸（艾利欧 / 三月七）+ 侧边面板（左侧、字幕上方，可调大小）、跟随字幕、‹ › / ← → 翻看前几句、场景人物、流式对话、「大家」群聊、消息自动分流、一键「如果」（分支故事在对话区完整显示，没选的选项是快捷按钮）、读一下画面（可撤销）、智库条、前情提要、截屏排除、两个热键、进程锁、不拿键盘、剧情走几句自动收起。
- 采集：四次实机试玩 + 端到端回放（docs/capture-eval.zh-CN.md）；第三次约 2 小时 12 分钟、1485 句，对话框里漏采不到 1%。采样与识别分线程、选项采集（8/8）、名字纠错（说话人 93/178 → 170/170）、分页合并、界面标签过滤；两段录像按录制节奏走完整流程，存下的句子 37/38、26/26，每句 0.5 秒连点 36/38、25/26。OCR 单线程。
- 悬浮助手界面：浅色磨砂玻璃（可换深色）、三块结构、「⋯」菜单、没选的回答一键进入如果、分支故事与前情提要用衬线体、前情提要折叠。
- 视觉（v0.10.0 + v0.11.0 第二轮）：README 头图、工作室、模拟页、命途星图是浅色的苹果式版式 + 主视觉光谱，工作室加了磨砂玻璃、金线金角、带色阴影；悬浮助手当时是深色夜幕玻璃，v0.16.0 换成浅色。插画用即梦为本项目绘制（见「视觉」一节）。
- 上手（v0.10.0）：安装器（本机实测安装、更新、卸载、镜像和 jsDelivr 路径，以及从 Release 正式安装）、自动字幕框（实机待测：窗口化、非 16:9、改过界面缩放）、自动采集、面板接模型。
- 设定库：265 条、99 位人物，官方角色页的 91 个角色（含 8 个其他形态、6 位联动角色）都有头像和命途，命途按 BWIKI 和 StarRailRes 核对，主线按「开拓任务」章节版本记录到 4.8，摘要经过与出处的 12 字重合检测与改写。工作室「角色档案」下有按进度过滤的设定图谱（`Lore.neighbors`）。

- 伴游：五个工作区、受控导航、「如果，这一次不一样」改写主线、流式对话与续演、分支地图、模型标题、说话人识别、模糊稳帧、协议自动识别与测试连接、`.env` 配置、仅本机监听。
- 评测：23 个用例（含 3 个群聊），DeepSeek / Qwen 交叉评审，评审看得到同一份 `world_notes`；提示词 v8（v5 + 台词记忆 + 群聊），确定性检查 100%（模型偶尔夹一个外文单词，约 1/30），改写的「扎根」仍是最弱项。各版本的数据和取舍见 [docs/eval-companion.zh-CN.md](docs/eval-companion.zh-CN.md)。
- 多人物模拟：证据可引用「可见事件 + 自己记忆的来源」；观察包泄漏阻断整轮，普通规则错误只让角色等待；LLM 策略 JSON 模式 + `DecisionDraft` 校验，12 类回退原因；`heuristic` 的种子影响对白与提问对象，`scripted` 固定不受种子影响。细节见 changelog。

**已知缺口 / 下一步**
- 端到端回放后的采集修正（按需补读、glimpse、`extends`、OCR 单线程）在第二次星铁试玩（2026-12-24）里跑过；那次之后的修正（两种对话版式、只比较字那几行、补句末标点、补名字、不存菜单数字、过场动画字幕，数据见 docs/capture-eval.zh-CN.md）只在录像和截图上验证过；白光背景上的过场字幕读不到；选项区按 16:9 全屏换算，窗口化与其他比例未验证；键盘选选项而鼠标停在别处时可能判错。
- what-if 偶尔补出分支里没有的情节线；请求本身要求具体内容时（「坦白危险是什么」）仍会自编。
- 改写/续演里没有内置角色卡的人物（帕姆等）声音偏弱；往资料里加 voice 无效（见评测文档），可以考虑补内置角色卡。
- 评审本身有噪声：样本少的类别，同一提示词两次运行之间单项能差 0.2–0.3 分，比较版本时至少 `--repeat 2`，以确定性检查为主。
- 设定库覆盖 4.8 版本主线与 99 名人物，支线与非可玩角色不全；2026-12-25 全部对照英文任务剧本和公开资料核对过（译名、关系、版本），中文字幕没有逐句对过，4.8 最后几个任务只有梗概；1.1、2.4–2.6 没有主线章节，篇章事实有空档。
- 悬浮助手在以管理员权限运行的星铁上实测过（热键、展开、输入、对话、截屏排除都正常）；v0.8.0 的焦点修正（不再让游戏静音）要下一次实机复测。手机短信在屏幕右侧，不会自动采集，需要时按 `Ctrl+Shift+Z` 读；读画面只认文字。短信自动采集和读画面看图（接视觉模型）玩家都决定暂缓，等有时间再做，不要主动开工。整套约 320 MB 私有内存（Python 约 170 MB、WebView2 约 150 MB）：`astral_agents/__init__.py` 在 numpy 导入前把 `OPENBLAS_NUM_THREADS` 默认设成 1，否则 OpenBLAS 按 CPU 线程预留缓冲，20 线程的机器上 Python 一个进程就是 785 MB；别删这一行，也别在它之前导入 numpy。对话偶尔把动作安到别人身上（试玩里弹琴的是开拓者，回复写成知更鸟）。没有多用户隔离（定位就是单机个人工具）。
- 上手流程待验证：自动字幕框在真游戏 1920×1080 全屏下找得对，窗口化、非 16:9、改过界面缩放的还要看；国内网络下的镜像和 jsDelivr 路径是强制模拟的，没有实地测；安装器只在本机 Windows 11 上测过，缺 WebView2 时的补装路径没有实测。托盘在真游戏上只验证过「随游戏退出」，游戏启动时自动弹出还没测到；用替身进程端到端跑过（自己启动的 `ping` 当游戏：`Tray(game="PING.EXE")` + 草稿库的采集设置写同一个进程名，只按 PID 结束自己的进程，不要用 `taskkill /IM` 结束玩家的程序）：约 6 秒弹出，玩的时候不重复打开，退出后约 34 秒自己关闭。exe 安装包暂不做（无签名会被 SmartScreen 拦、单文件常被误报，理由见 changelog v0.11.0），有证书或明确需求再议。本机 `%LOCALAPPDATA%\WhatIfStarRail` 那份 2026-12-24 应用户要求卸载了，试玩前用 README 那行命令重装；装着的时候故事库和开发仓库的 `runs/` 分开，两份同时开会抢热键、各自采集。
- 接模型还没管的（2026-12-25 审查，都少见）：「其他服务」地址写错时，提示像是模型下线；手改过的 `.env` 存成 GBK 或 UTF-16 时启动报错；Ollama 的请求会走系统代理，代理没放过 127.0.0.1 就连不上；智谱和 OpenAI 都没有用真密钥跑过。
- 模拟器的 `CONCEAL` 行动没有归约语义，目前只是不出现在可选动作里。
- 下一步候选（2026-12-12 全面检查后剩下的，按对玩家的影响排）：真游戏上验证托盘在游戏启动时弹出、过场字幕存得对不对（淡入淡出时会不会多存半句）；拆大文件（`overlay.py` 的窗口 / 热键与页面 API、`companion.py` 的台词检索与生成、工作室两个页面，各 800–1100 行，已有测试兜底）；从 StarRailRes `nickname.json` 补昵称别名（只取事实）；按 Kaption 实测（选项区左沿 0.55，我们是 0.62）用 `capture-replay` 复核；「这是剧透 / 写错了」反馈入口（预填 GitHub issue，玩家确认后才提交）；本机用拆包数据核对设定库 `since`（只出差异报告，不提交数据）。
