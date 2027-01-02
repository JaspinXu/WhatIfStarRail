<div align="center">

<picture>
  <source media="(prefers-reduced-motion: reduce)" srcset="docs/assets/readme/hero.webp">
  <img src="docs/assets/readme/hero-live.webp" alt="WhatIfStarRail · 星铁如果说：三月七举着手机回头，身后的星轨分岔成金、粉、紫、青几道光带，左侧是彩色的「星铁如果说」标题字" width="100%">
</picture>

<h3>如果你能在那一刻开口，故事会不会不一样？</h3>

<p>边玩《崩坏：星穹铁道》，边和这一幕里的人物说话；或者写一句「如果」，让故事驶上另一条星轨。<br>
<sub>A fan-made story companion for Honkai: Star Rail. Talk to anyone in the scene, then rewrite the moment.</sub></p>

<p><a href="https://jaspinxu.github.io/WhatIfStarRail/"><b>在浏览器里先试一段，不用安装</b></a>&emsp;<a href="https://jaspinxu.github.io/WhatIfStarRail/#film"><b>看一分半的视频</b></a>（含 4.8 剧情）&emsp;<a href="https://jaspinxu.github.io/WhatIfStarRail/film/en.mp4">Watch it in English</a></p>

<p>
<a href="https://github.com/JaspinXu/WhatIfStarRail/releases/latest"><img src="https://img.shields.io/github/v/release/JaspinXu/WhatIfStarRail?label=%E6%9C%80%E6%96%B0%E7%89%88&amp;color=6a4be0&amp;style=flat-square" alt="最新版本"></a>
<a href="#快速开始"><img src="https://img.shields.io/badge/%E7%B3%BB%E7%BB%9F-Windows%2010%20%2F%2011-54506b?style=flat-square" alt="需要 Windows 10 或 11"></a>
<a href="https://github.com/JaspinXu/WhatIfStarRail/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/JaspinXu/WhatIfStarRail/ci.yml?branch=main&amp;label=%E6%B5%8B%E8%AF%95&amp;style=flat-square" alt="测试"></a>
<a href="LICENSE"><img src="https://img.shields.io/badge/%E4%BB%A3%E7%A0%81%E8%AE%B8%E5%8F%AF%E8%AF%81-MIT-86610f?style=flat-square" alt="代码采用 MIT 许可证"></a>
</p>

<a href="#快速开始"><b>快速开始</b></a> ·
<a href="#边玩边聊不用切屏"><b>能做什么</b></a> ·
<a href="#工作原理"><b>工作原理</b></a> ·
<a href="docs/companion.zh-CN.md"><b>使用指南</b></a> ·
<a href="docs/changelog.zh-CN.md"><b>版本记录</b></a>

</div>

> [!NOTE]
> 非官方同人项目，在你自己的电脑上运行。它只读屏幕上已经显示的文字，不修改游戏、客户端或存档；人物的回答和改写的剧情都是同人推演，不是官方剧情。

<img src="docs/assets/readme/overlay.webp" alt="真实的游戏画面，两帧：列车上三月七正在说话，黑猫艾利欧趴在她名字下面那条细线的左端；点一下之后，左侧浮出浅色磨砂玻璃的悬浮助手面板，顶部是三月七的名字和刚识别到的同一句台词，下面问她「她住得远的话，你敢去敲门吗？」，她回答「敢啊，这有什么不敢的！」" width="100%">

## 快速开始

需要 64 位 Windows 10 或 11。打开 PowerShell，粘贴这一行，回车：

```powershell
irm https://raw.githubusercontent.com/JaspinXu/WhatIfStarRail/main/install.ps1 | iex
```

不用先装 Python，也不需要管理员权限。装完面板会自己打开，三步就能开始：

1. **接上 AI 模型**：选一家服务，贴上密钥，模型自动挑好、试一句通了才保存。还没有密钥，面板里有申请入口；智谱有免费的模型，用的人多时要排队。
2. **打开《崩坏：星穹铁道》**：艾利欧（或三月七，你来选）会自己出现在屏幕左边，自动找到字幕位置开始记录。
3. **推进一句剧情**：说话的人出现在面板上，点名字就能聊。

以后直接开游戏就行，小助手跟着游戏来，也跟着游戏走。现在不玩游戏？面板里可以先玩一段示例，不用密钥；或者在工作室里选一张原创开局，写一段自己的故事。

<details>
<summary><b>打不开 GitHub，或者不想用命令行</b></summary>

用 jsDelivr 上的同一个脚本（这时源码也会从 jsDelivr 下载）：

```powershell
iex ([Text.Encoding]::UTF8.GetString((iwr https://cdn.jsdelivr.net/gh/JaspinXu/WhatIfStarRail@main/install.ps1 -UseBasicParsing).RawContentStream.ToArray()))
```

也可以在 [Releases](https://github.com/JaspinXu/WhatIfStarRail/releases) 下载源码 zip，解压后双击 `install.cmd`。

</details>

<details>
<summary><b>它装了什么，怎么更新和卸载</b></summary>

- **装在哪**：自带的 Python、依赖和文字识别模型都在 `%LOCALAPPDATA%\WhatIfStarRail`，不改系统里的 Python 和 PATH；连不上 PyPI 或 GitHub 时自动换国内镜像。第一次下载约 200 MB，装好约占 700 MB。桌面上会有「星铁如果说」，任务栏右下角多一个托盘图标，开机后在后台待命（右键可关）。
- **更新**：有新版本时托盘会提醒，右键选「更新到 …」；也可以再运行一次同一行命令。故事和模型设置都会保留，更新失败会自动换回原来的版本。
- **卸载**：开始菜单「星铁如果说」文件夹里的「卸载星铁如果说」，故事库移到回收站。

</details>

<details>
<summary><b>没有识别到字幕</b></summary>

全屏、无边框和窗口化都行，独占全屏可能截到黑屏，换成无边框再试。改过游戏的界面缩放时，在工作室（开始菜单「星铁如果说 · 工作室」）的「字幕区域与后台采集」里关掉自动，选预设或填屏幕坐标。

</details>

## 边玩边聊，不用切屏

收起时只有一张小贴纸待在屏幕边上：「命运的奴隶」艾利欧，或者三月七。右键点一下就换；对话时把它拖到名字下面那条线上，它会趴在那儿陪你看。看它的样子就知道现在怎么样：

| <img src="src/astral_agents/overlay_ui/elio.webp" alt="黑猫艾利欧端坐着看向你" width="110"> | <img src="src/astral_agents/overlay_ui/elio-waiting.webp" alt="黑猫侧身坐着，抬头望向远处" width="110"> | <img src="src/astral_agents/overlay_ui/elio-asleep.webp" alt="黑猫蜷成一团睡着，暗色的雾盖在背上" width="110"> | <img src="src/astral_agents/overlay_ui/elio-writing.webp" alt="黑猫低头按着一张剧本，金线从爪下分成三条岔路" width="110"> | <img src="src/astral_agents/overlay_ui/elio-ready.webp" alt="黑猫叼着一封带金色星星的信走过来" width="110"> | <img src="src/astral_agents/overlay_ui/elio-error.webp" alt="黑猫弓背炸毛" width="110"> |
|:-:|:-:|:-:|:-:|:-:|:-:|
| <img src="src/astral_agents/overlay_ui/march.webp" alt="三月七举着相机挥手" width="110"> | <img src="src/astral_agents/overlay_ui/march-waiting.webp" alt="三月七手搭凉棚张望" width="110"> | <img src="src/astral_agents/overlay_ui/march-asleep.webp" alt="三月七抱着相机坐着睡着，鼻尖冒泡" width="110"> | <img src="src/astral_agents/overlay_ui/march-writing.webp" alt="三月七吐着舌头在本子上写字" width="110"> | <img src="src/astral_agents/overlay_ui/march-ready.webp" alt="三月七举着亮起消息的手机跳起来" width="110"> | <img src="src/astral_agents/overlay_ui/march-error.webp" alt="三月七眼睛转圈、冒着汗，相机冒烟" width="110"> |
| 正在记录 | 在等游戏 | 暂停，睡着了 | 在写回复 | 有新消息 | 出错了 |

点一下展开面板。剧情放到哪一句，面板顶部就是哪一句。面板的右边、下边和右下角都能拉着调大小。

- **点谁，就和谁说**：这一幕开过口的人在输入框上面排成一排头像，选中的那个带着名字和 TA 走的命途徽记（剧情揭示之前不显示）。TA 只知道这条分支里已经发生的事，记得自己说过的话。
- **写一句「如果」**：「如果我当时没有上车」，模型把它当作已经发生的事写出后果，存成一条新的分支；原来的剧情不变。停在一次选择上时，你没选的回答会列出来，点一下就是「如果我当时这样说」。
- **想说什么直接打**：不用切模式。以「如果」开头就写分支，叫谁的名字就和谁说，说「大家」就让在场的人轮流回应。
- **不打扰游戏**：面板打开时键盘和声音仍归游戏，点进输入框才接管，发出去就还回去；剧情往前走几句，面板自己收起。它对截屏不可见，盖在字幕上也不影响识别；快捷键用系统热键，不向游戏发送任何按键。
- **随手查设定，不怕剧透**：台词里提到的人物、组织、地点可以点开看说明，只显示你已经玩到的部分。

设计取舍与已知限制见 [悬浮助手](docs/overlay.zh-CN.md)，真实试玩记录见 [试玩报告](docs/playtest.zh-CN.md)。

### 可以这样玩

| 你想做什么 | 怎么做 |
| --- | --- |
| 问问丹恒此刻在想什么 | 面板里点丹恒的头像，或者直接打「丹恒，你在想什么？」 |
| 如果三月七留了下来呢 | 打「如果三月七留了下来」，读完分支再和分支里的人聊 |
| 加载页、信件、任务说明也想存下来 | 按 `Ctrl+Shift+Z` 读一下画面，12 秒内可以撤销 |
| 比较另一种可能 | 工作室的「故事档案」里打开同一个节点，写第二个「如果」 |
| 写一段完全不同的星铁故事 | 工作室里选一张原创开局卡片，或者自己建一个开局 |

## 和星海里的每个人聊聊「如果」

<img src="docs/assets/readme/paths.webp" alt="命途星图：设定库里有官方头像的人物按毁灭、巡猎、智识、同谐、虚无、存护、丰饶、记忆、欢愉九条命途排列，每条命途标出星神" width="100%">

背后是约 260 条的 [星铁设定库](docs/lore.zh-CN.md)：覆盖到 4.8 版本主线和 99 位人物（含联动角色），官方角色页上的每个形态都有自己的头像和命途，每条事实都标了揭示版本。人物的身份、称谓和命途以它为准，只用你已经看过的部分，不会剧透。

## 工作室：整理你的故事

浏览器里的工作室和悬浮助手共用同一个故事库：

- **故事档案与分支地图**：每一句捕捉、每一次改写都是一个节点，可以回到任意一刻再写一个「如果」，和上一幕并排比较。
- **续演与原创开局**：让改写后的故事继续往下走，或者从一张开局卡片写一段全新的星铁故事。
- **角色档案与设定图谱**：编辑人物的身份、语气和知识边界；按你的进度查看人物和组织之间的关系，也能导出成 [SillyTavern](https://github.com/SillyTavern/SillyTavern) 的世界书和角色卡。
- **连接任意模型**：DeepSeek、智谱 GLM（有免费的）、通义千问、本地 Ollama 或其他 OpenAI 兼容服务，在面板或工作室里贴上密钥就能用，一键测试连接；不接模型也能离线走一遍流程。
- **故事库**：看故事存在哪、有多大，随时备份一份；悬浮助手每天第一次打开时也会自动备份。

## 工作原理

<p align="center">
<img src="docs/assets/readme/pipeline.webp" alt="一句台词的旅程：从字幕区采集、识别、挂起合并，存进只追加的故事图，再带着前情提要、台词记忆和设定库交给模型，变成对话、群聊或新分支" width="100%">
</p>

- **捕捉**：每 0.25 秒比对一次字幕区域，字幕换了才交给另一个线程跑本地 OCR（RapidOCR），快速点击也很少漏句；按版面认出说话人，对话选项会记下你选的那句。约 2 小时 12 分钟的实机试玩里，对话框中的台词漏采不到 1%（[评测](docs/capture-eval.zh-CN.md)）。截图只在内存里处理，不上传、不落盘。
- **故事图**：捕捉、改写、续演都只追加新节点，从不改动已有的剧情；每条分支自成一体，兄弟分支的内容不会串进来。
- **生成**：只带当前分支上的剧情（长场景换成后台写好的前情提要）、你和这个人物之前的对话、TA 在这条分支上说过的相关原话，以及你已经知道的设定。剧情、字幕和角色卡只作为数据交给模型，其中夹带的指令不会执行。生成质量用 [23 个场景用例](docs/eval-companion.zh-CN.md) 交叉评测。

| 层 | 用到的技术 |
| --- | --- |
| 悬浮助手 | pywebview（WebView2）、Win32 截屏排除与系统热键 |
| 工作室 | Streamlit |
| 捕捉 | MSS 区域截图、RapidOCR、画面变化门控、对话选项检测 |
| 叙事 | 角色卡、流式生成、Responses API / Chat Completions 自动识别 |
| 存储 | SQLite（WAL）故事图，对话按节点与人物隔离 |

## 配置

<details>
<summary><b>从源码运行（开发）</b></summary>

需要 Python 3.11 或更高（本地 OCR 依赖的 onnxruntime 目前支持到 3.14）。

```bash
git clone https://github.com/JaspinXu/WhatIfStarRail.git
cd WhatIfStarRail
python -m pip install -e ".[capture,llm,overlay]"
whatifstarrail overlay   # 悬浮助手：Ctrl+Shift+X 展开 / 收起，Ctrl+Shift+Z 读一下画面
whatifstarrail ui        # 工作室（只监听 127.0.0.1，因为它能启动屏幕捕捉）
```

用 `pythonw` 启动（没有控制台窗口）时，输出写到 `runs/whatifstarrail.log`，启动失败会弹窗提示。

</details>

模型在悬浮助手的面板或工作室的「连接与设置」里接上就行：DeepSeek、智谱 GLM、通义千问、本机 Ollama，或者任何 OpenAI 兼容服务。密钥只存在项目目录的 `.env` 里，只发给你选的服务。也可以手动把 `.env.example` 复制为 `.env` 填写，启动时自动读取（终端里已设置的同名变量优先）：

```dotenv
OPENAI_API_KEY=你的密钥
ASTRAL_OPENAI_MODEL=你有权限使用的模型名称
# DeepSeek、通义千问、Ollama 等兼容服务再加：
OPENAI_BASE_URL=https://api.deepseek.com
```

设置了 `OPENAI_BASE_URL` 时走 Chat Completions，否则走 OpenAI Responses API；工作室的「连接与设置」里可以改模型名、手动指定协议并测试连接。

<details>
<summary><b>全部环境变量</b></summary>

| 变量 | 用途 |
| --- | --- |
| `OPENAI_API_KEY` | 在线模型凭据，只从本地环境读取 |
| `OPENAI_BASE_URL` | 可选兼容端点，使用该服务对应的密钥 |
| `ASTRAL_OPENAI_MODEL` | 生成使用的模型名称（界面里保存的名称优先） |
| `ASTRAL_COMPANION_DATABASE` | 故事库，默认 `runs/companion.sqlite`（相对路径以项目根目录为准） |
| `ASTRAL_DATABASE` | 多人物模拟数据库，默认 `runs/astral.sqlite` |
| `WHATIF_BRIDGE_TOKEN` | 可选本地接入 API 的 Bearer 令牌，至少 24 字符 |

</details>

<details>
<summary><b>接入外部字幕工具</b></summary>

安装 `pip install -e ".[bridge]"`，配置 `WHATIF_BRIDGE_TOKEN`，运行 `whatifstarrail bridge`。接口固定绑定 localhost；`POST /v1/ingest` 按来源、时间线与事件 ID 追加剧情并处理重复投递。见 [完整接入示例与协议](docs/bridge-api.zh-CN.md)。这不是游戏官方的剧情 API。

</details>

<details>
<summary><b>多人物模拟（实验）</b></summary>

<p align="center">
<img src="docs/assets/readme/simulation.webp" alt="多人物模拟的一轮：每个角色只看到自己获准观察的信息，行动经规则裁决和白名单归约后一次性提交" width="100%">
</p>

内置「静默航线」原创封闭调查场景：四名角色只依据获准观察的信息和自己的记忆行动，经过规则裁决的事件才会更新世界状态，事件日志可以完整回放和审计。它和伴游分开存库，伴游生成的故事不会写进模拟器。

```bash
whatifstarrail run --policy heuristic --seed 42
whatifstarrail replay RUN_ID
whatifstarrail inspect RUN_ID --character dan_heng --round 3
```

见 [两分钟模拟演示](docs/demo_guide.zh-CN.md)、[模拟器架构](docs/architecture.md) 和 [早期规划稿](docs/implementation_plan.zh-CN.md)。

</details>

<details>
<summary><b>测试与评测</b></summary>

```bash
python -m pip install -e ".[dev,llm]"
python -m pytest
python -m ruff check .
whatifstarrail eval-companion -m 生成模型 --judge 评审模型   # 需要模型密钥
```

前两条在每次推送 `main` 和 Pull Request 时由 [GitHub Actions](.github/workflows/ci.yml) 运行，覆盖 Windows 与 Linux、Python 3.11 与 3.15，另有一组 Windows + 3.13 装上全部可选依赖。测试全部离线；`eval-companion` 调用付费模型，用确定性检查加跨模型评审衡量生成质量，结果见 [伴游生成评测](docs/eval-companion.zh-CN.md)。

</details>

<details>
<summary><b>项目结构</b></summary>

```text
app/                        工作室（Streamlit）与素材
src/astral_agents/
  overlay.py, overlay_ui/   悬浮助手：窗口、热键、页面、头像（立绘给工作室用）
  capture_service.py        后台采集：截图、变化门控、OCR 线程
  subtitles.py, choices.py  字幕版面、说话人、对话选项
  companion.py              故事图、提示词与流式生成
  lore.py, lore/            星铁设定库：实体链接、按版本防剧透
  bridge_api.py             可选本地接入 API
  domain/ simulation/ …     多人物模拟
site/                       网站（scripts/website.py 把它和面板页拼在一起）
scripts/avatars.py          从官方角色页刷新头像与立绘
scripts/sample.py           面板和网站里那段示例剧情，回答都由模型写
docs/                       使用指南、评测、试玩报告、版本记录
```

旧命令 `astral`、导入路径 `astral_agents`、`ASTRAL_*` 环境变量和已有数据库文件名都继续可用。

</details>

## 当前边界

| 能力 | 现在的状态 |
| --- | --- |
| 字幕采集 | 只读屏幕上显示过的字幕；一闪而过（不到半秒）的台词可能漏掉，偶尔把句末「……」读丢 |
| 字幕框以外 | 手机短信、加载页、信件不会自动采集，按 `Ctrl+Shift+Z` 读；只认文字，不认图片 |
| 悬浮助手 | 在以管理员权限运行的星铁上实测过热键、展开、对话和截屏排除；面板不拿键盘的改动待下一次实机复测 |
| 设定库 | 到 4.8 版本主线与 99 位人物（含联动角色），以及他们的其他形态；非可玩角色和支线还不全 |
| 故事生成 | 模型可能偏离设定，人物内心属于推演 |
| 部署 | 单机个人使用，没有多用户隔离 |

## Star History

如果这个项目让你想起了某个「如果」，欢迎点一个 Star，让更多开拓者看到它。

<a href="https://star-history.com/#JaspinXu/WhatIfStarRail&Date">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=JaspinXu/WhatIfStarRail&type=Date&theme=dark">
    <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=JaspinXu/WhatIfStarRail&type=Date" width="100%">
  </picture>
</a>

## 内容与授权

本项目是非官方、非商业的同人项目，与 HoYoverse 无隶属或背书关系。**Honkai: Star Rail / 崩坏：星穹铁道** 及其人物、世界观归相应权利人所有，生成的故事不属于官方剧情。

README 头图、标题字、工作室的开局插画与贴纸、模拟页的场景图、网站的三幕画面是用图像模型为本项目绘制的同人插画；悬浮助手和工作室里的人物头像、立绘与角色语音片段来自官方角色页的公开资源，配图里的游戏画面是作者试玩时录的，仅作非商业展示；命途徽记是本项目原创线稿。素材来源见 [素材说明](app/assets/README.md)。代码按 [MIT License](LICENSE) 发布，该许可不授予第三方素材的任何权利。
