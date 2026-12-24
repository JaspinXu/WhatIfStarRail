# 星铁开源生态调研与本轮实现

> 这是 2026-09-14 的调研记录，之后没有更新；项目现在的样子见 [README](../README.md) 和[版本记录](changelog.zh-CN.md)。

调研日期：2026-09-14。星数来自当日 GitHub API 快照，不是固定排名。筛选优先考虑可运行工具、实际界面和接口文档；搜索结果中的同名或错误匹配项目（例如网络代理内核 mihomo）未纳入。

| 项目 | 星数 | 核实内容 | 对本项目的启发 |
| --- | ---: | --- | --- |
| [March7thAssistant](https://github.com/moesnow/March7thAssistant) | 11,452 | README 界面截图、`app/home_interface.py`、示例配置；GPL-3.0 | 常用任务卡片、独立设置页、设备与运行状态 |
| [StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot) | 4,195 | README 仪表盘、配置与框架说明；GPL-3.0 | UI 与运行器分离、持续运行状态、结构化配置 |
| [star-rail-warp-export](https://github.com/biuuu/star-rail-warp-export) | 1,643 | README 数据读取、导出和多账号流程；MIT | 数据要能导入、验证、保存和恢复，而不只是显示 |
| [StarRailOneDragon](https://github.com/OneDragon-Anything/StarRailOneDragon) | 1,515 | README、`src/one_dragon/base/config/basic_game_config.py`；GPL-3.0 | 分辨率、显示器与窗口模式应当是显式配置 |
| [Fribbels HSR Optimizer](https://github.com/fribbels/hsr-optimizer) | 671 | 实际网站导航、角色与 Import / Save 入口、`docs/guides/en/live-import.md`；MIT | 以人物和数据为中心组织工作台，提供独立接入通道 |
| [StarRailRes](https://github.com/Mar-7th/StarRailRes) | 515 | README 多语言角色与素材索引；AGPL-3.0 | 角色数据采用明确结构，与运行场景分开 |

## 调研判断

这些项目中的大多数解决自动化、养成或记录管理问题。它们提供的跃迁记录接口、Enka 展柜数据和静态角色索引，都不是实时剧情接口，不能直接用来恢复任务现场或人物真实内心。

WhatIfStarRail 应借鉴其产品结构和接入方式，把重点放在「剧情数据进入系统后，如何可靠地记录、选择、修改和继续」。继续堆更多没有状态、没有保存能力的按钮，或者移植与叙事无关的日常自动化功能，都无法解决当前问题。

## 已落地

1. **后台采集服务**：独立线程持有 OCR 生命周期，页面仅观察状态。支持启动、停止、错误状态、帧数、保存条数、延迟和最新识别文本；停止后不提交仍在识别的帧。
2. **可恢复配置**：采样区域、人物、间隔、置信度、模型名称和协议保存在 SQLite。主屏底部字幕与中央对话提供比例预设，仍需预览校准。
3. **剧情桥接接口**：可选 FastAPI 服务，固定 localhost、Bearer 认证、Pydantic 输入契约、8 MB 请求上限、分页查询、时间线自动衔接和原子事件去重。
4. **故事档案**：按标题、人物、正文检索，来源筛选，祖先时间轴，父子节点对照与文本差异，v1 JSON 校验导入。导入使用全新 ID 并在事务内完成，不覆盖旧故事。
5. **角色档案**：内置公开角色概述，可编辑身份、语气与行为边界，添加原创人物；生成时仅传入当前人物或当前在场人物的卡片。
6. **上下文连续性**：当前分支最近 16 个节点内的同角色聊天可以承接到后续节点，兄弟分支仍被隔离。模型支持 Responses 与 Chat Completions 两种协议。
7. **工作台布局**：角色视觉横幅、紧凑状态卡、控制台与快捷开局并列、五个明确工作区。内容使用现有已注明来源的本地素材。

## 接口边界与来源

本轮没有调用上述项目的私有服务，也没有复制它们的 GPL / AGPL 源码或新增第三方美术素材。借鉴的是功能组织与交互方式，实现代码为本仓库独立编写。现有美术来源见 [素材说明](../app/assets/README.md)。

新接口是 **WhatIfStarRail 自己的接入协议**，并不代表已兼容上述工具的原生导出格式。外部工具须显式转换成 `/v1/ingest` 或故事归档 schema。跃迁记录、账号 Cookie、authKey 均不参与本项目的剧情采集。

## 仍需后续验证（截至 2026-09-14）

真实游戏下不同分辨率、HDR、动态背景、字幕速度和窗口遮挡的识别效果；实际模型的角色还原和长篇连续性；游戏内悬浮窗、按游戏窗口跟随采集、自动人物识别与流式模型输出仍未实现。后台线程随 Python 服务退出而停止，不是操作系统常驻服务。

本轮检查使用模拟字幕、离线 / mocked 模型、API TestClient 和真实浏览器 UI，不把这些结果宣传为真实游戏实测。

## 第二轮：同类 AI 伴游项目（2026-12-11）

这一轮找的是想法相同的项目：读游戏画面上的文字、和游戏角色聊天、给 AI 喂世界设定。星数来自当日 GitHub API。没有找到把「实时字幕 + 和当前场景的人物对话 + 按揭示版本防剧透的『如果』分支」做在一起的项目，各部分分散在下面几类里。

| 项目 | 星数 | 做什么 | 借鉴 / 结论 |
| --- | ---: | --- | --- |
| [N.E.K.O.](https://github.com/Project-N-E-K-O/N.E.K.O) | 3,339 | 开源陪伴智能体（Steam 上架），有原神、星铁的陪玩插件读游戏状态 | 最直接的竞品，但对话对象是它自己的角色，不是剧情里的人物 |
| [LunaTranslator](https://github.com/HIllya51/LunaTranslator) | 14,597 | 视觉小说翻译器，HOOK 为主、OCR 兜底 | 星铁是带反作弊的 3D 游戏，只能走 OCR，不能 HOOK |
| [game-live-translator](https://github.com/yuntoxic/game-live-translator) | 4 | 画面变了才 OCR，不注入、不读内存，用 Windows 自带 OCR | 门控思路和本项目一致；Windows OCR 实测准确率不够，没有采用（见[采集评测](capture-eval.zh-CN.md)） |
| [OCR-Translator](https://github.com/tomkam1702/OCR-Translator) | 82 | 游戏字幕翻译，带滑动上下文和离线配音 | 借鉴「只听不看」：v0.6.0 加了系统语音朗读；v0.8.0 按实机试玩意见去掉（系统语音难听，逐个人物配音工作量太大） |
| [Chat-Haruhi-Suzumiya](https://github.com/LC1332/Chat-Haruhi-Suzumiya) | 2,123 | 用角色原台词做少样本，复刻动漫角色 | 借鉴核心做法：v7 从分支里玩家看过的台词中检索人物原话（见[生成评测](eval-companion.zh-CN.md)） |
| [SillyTavern](https://github.com/SillyTavern/SillyTavern) | 36,640 | LLM 角色扮演前端，角色卡 + 关键词触发的世界书 | 设定库可以按进度导出成它的世界书和角色卡（见[设定库](lore.zh-CN.md)）；悬浮助手的「大家」借鉴它的群聊：点名的人先开口，后说的人看得到前面的话（见[生成评测](eval-companion.zh-CN.md) v8） |
| [Cyrene-Agent](https://github.com/Playa-Cyrene/Cyrene-Agent) | 832 | 以昔涟为人设的 Live2D 桌面伴侣 | 固定人设，不跟剧情走 |
| [HSRChat](https://github.com/XCreeperPa/HSRChat) | 10 | 给智能体用的星铁剧情、世界观技能包 | 直接用 Wiki 原文，没有防剧透；本项目只写自己的话 |
| [generative_agents](https://github.com/joonspk-research/generative_agents) / [ai-town](https://github.com/a16z-infra/ai-town) | 22,475 / 10,916 | 多智能体小镇模拟 | 对应本项目的多人物模拟实验 |

没有采用的：用多模态模型持续看屏幕（贵，而且截图要发出本机）；Hugging Face 上社区训练的星铁角色语音模型（仅限非商用，而且模仿的是真人配音演员）；「主动搭话」（边玩边弹出的评论会打断剧情）。



## 第三轮：星铁相关项目（2026-12-12）

这一轮只看星铁本身的生态：游戏数据、资源、社区数据站、字幕和 OCR 工具、语音数据、设定类项目。星数、许可证、最近推送来自 2026-12-12 的 GitHub API 快照；站点是否可用来自当天实际请求。没有联网核实的内容会标明。

### 一、数据与资源仓库

| 项目 | 星数 / 最近推送 | 许可证 | 是什么 | 对本项目 |
| --- | --- | --- | --- | --- |
| [DimbreathBot/TurnBasedGameData](https://github.com/DimbreathBot/TurnBasedGameData) | 141 / 2026-12-01（提交信息是客户端构建号，如 `OSPRODWin4.7.0_…`） | 无（游戏数据本身归 HoYoverse） | 国服 / 国际服客户端的原始数据：`TextMap/`（多语言文本，用 xxhash 索引）、`ExcelOutput/`（`MainMission`、`MessageContactsConfig`、`TalkSentenceConfig` 等 2300 多张表）、`Story/Mission/`（331 个任务目录的剧情时间线） | 名字与版本的**参考来源**，不进仓库 |
| [Dimbreath/StarRailData](https://github.com/Dimbreath/StarRailData)（前身） | 已不可访问 | | 2024-10-10 被 HoYoverse 的 DMCA 通知封禁（HTTP 451，通知见 [github/dmca](https://github.com/github/dmca/blob/master/2024/10/2024-10-10-hoyoverse.md)）。通知称游戏数据有加密和签名检查，属于技术保护措施 | 说明厂商会主动追：任何镜像、再分发都有风险 |
| [Mar-7th/StarRailRes](https://github.com/Mar-7th/StarRailRes) | 545 / 2026-11-11（4.7 版） | AGPL-3.0 | 在上面那份数据之上整理出来的角色、技能、光锥、遗器索引（`index_min/cn/*.json`，99 个角色条目）、图标与立绘；`nickname.json` 收录社区外号（「卡妈」「冷面小青龙」） | 角色 id 与官方译名核对；外号可补 `aliases` |
| [theBowja/starrail-data](https://github.com/theBowja/starrail-data) | 32 / 2026-11-11 | MIT | 同样来自原始数据的整理 JSON | 和上面重复，不单独用 |
| [nathacks/HSR-Mapping-DATA](https://github.com/nathacks/HSR-Mapping-DATA) | 3 / 2026-07-17 | 无 | 把 ExcelOutput + TextMap 映射成按语言的 JSON，数据子模块指向 TurnBasedGameData | 只当「怎么解 TextMap」的参考 |
| [M1k0t0/StarRail_Dialogue_Browser](https://github.com/M1k0t0/StarRail_Dialogue_Browser) | 7 / 2026-04-11 | 无 | 用 TurnBasedGameData 建任务对话 SQLite 库，有 TUI，可按台词 / 角色 / `Act·Mission` 浏览，含选项分支 | 说话人名单与任务结构的**本机查询工具**，不要把它建出来的库放进仓库 |
| [Yatta（sr.yatta.moe）](https://sr.yatta.moe/) | 站点，实测 `/api/v2/cn/avatar` 返回 200 | 未找到公开的许可或使用条款 | 公开 JSON：`avatar` 列表每个角色带 `release`（Unix 时间戳，如三月七 1682460000 即 2023-04-26，卡芙卡 1689757200 即 2023-07-19）、`fetter.faction`、四语配音演员；`/book` 是游戏内书籍列表（按世界分类） | 角色**实装**日期，可换算成版本做 `since` 的下限校验（不等于剧情首次揭示） |
| [Hakush.in](https://hakush.in/) | 站点，本机 DNS 解析失败，没能核实 | 未核实 | [hakushin-py](https://github.com/seriaati/hakushin-py)（GPL-3.0，36 星）的 README 说它已改为跟随 nankoa.cc 上的新版本 | 没有核实就不采用；Yatta 够用 |
| [Enka.Network API-docs](https://github.com/EnkaNetwork/API-docs) | 279 / 2026-12-04 | 无 | 玩家展柜数据与角色映射（`store/`） | 属于玩家数据，和剧情无关，不用 |
| [HonkaiStarRailWikiDataParser](https://github.com/PaiGramTeam/HonkaiStarRailWikiDataParser) | 24 / 2026-11-12 | AGPL-3.0 | 解析官方 wiki 数据的库 | 对我们无新增价值 |

没有核实成功的：Prydwen、Honey Hunter World 对脚本请求返回 403；srs.wiki 本机解析失败；Mihomo 的公开接口按旧路径请求返回 404（接口是否改版没有核实，且它给的是玩家展柜数据，与本项目无关）。

### 二、字幕、OCR 与设定类项目

| 项目 | 星数 / 最近推送 | 许可证 | 是什么 | 对本项目 |
| --- | --- | --- | --- | --- |
| [Kaption](https://github.com/wojciechowskiapp/Kaption) | 8 / 2026-12-08 | AGPL-3.0 或商业双许可 | Windows 字幕翻译：只读屏幕、不碰游戏文件、不发输入；每个游戏一份 `games/*.json` 清单。**星铁清单里写着实测过的版面**（1920×1080，版本 1.0 / 3.7 / 4.5 的录像）：对话框 x 0.10 / y 0.725 / 宽 0.80 / 高 0.235，文字区 0.122 / 0.727 / 0.757 / 0.194，选项区 0.55 / 0.38 / 0.38 / 0.30；`sideRowFilter` 把起点在对话区 0.62 以右的行（提示、选项、手机面板）丢掉；稳定帧间隔 60 ms、连续 2 帧一致；16:10、4:3、21:9 作者自己也标了「没测」。它还用数据挖掘的 TextMap 把读到的行**匹配回游戏原句**再替换成波兰语 | 与我们的 `SUBTITLE_BOX = (0.12, 0.70, 0.76, 0.24)`（`screen_owner.py`）和选项区 `REGION = (0.62, 0.28, 0.37, 0.53)`（`choices.py`）**独立互证**：字幕框几乎一致；选项区它起点更靠左（0.55 对 0.62），可以在实机录像上看是否漏掉左缘 |
| [mumogit/hsr-lore-overlay](https://github.com/mumogit/hsr-lore-overlay) | 0 / 2026-12-10（2026-12-09 创建） | MIT | 日文的非官方术语解说悬浮层：热键截屏 → Windows OCR → 高亮术语 → 点开解说，**按玩家自报的进度（已完成的最新开拓任务）分阶段揭示**，超过进度要先确认「看剧透」；术语库联网更新；有「报告剧透」入口 | 目前见过的**最接近本项目「按进度防剧透设定库」的实现**。思路一致：进度分阶、超前需确认。它的进度靠玩家手填，我们靠字幕推断；它没有对话、没有分支。可借鉴「报告这条是剧透 / 错误」的反馈入口 |
| [Kaede0614/dsh-hsr-lore](https://github.com/Kaede0614/dsh-hsr-lore) | 0 / 2026-10-10 | 无许可证文件 | 给 DeepSeek Harness 的技能包：217 个主线任务（按 BWIKI「任务类型=开拓任务」全量）+ 247 条世界观释义，按章节分片，注明来源 | 217 这个数可以拿来和我们的主线章节记录对账；内容来自 BWIKI（**CC BY-NC-SA 4.0**，我已在 BWIKI 页面上看到该标注），原文不抄 |
| [woodPeckerAnos/hsr-bwiki-scraper](https://github.com/woodPeckerAnos/hsr-bwiki-scraper) | 0 / 2026-07-01 | 无 | Rust 写的 BWIKI 抓取器 | 我们的规则是 BWIKI 用已登录的 Chrome 核对，不抓取；不用 |
| [ebbyw/HoyoVoice](https://github.com/ebbyw/HoyoVoice) | 1 / 2026-11-29 | MIT | 给没配音的对话做实时本地 TTS（HDMI 采集 + RapidOCR + Silero VAD + Kokoro-82M 通用声音），声明不含游戏内容、不发输入 | 我们已在 v0.8.0 删掉朗读；它用通用声音不是克隆，合规，但不加回 |
| [yrefia/FaintOCR](https://github.com/yrefia/FaintOCR) | 2 / 2026-11-08 | 无 | 原神 / 星铁双语字幕插件，仓库是个人工作区 | 没有可借的东西 |
| [Vyrina/trailblaze-glyphs](https://github.com/Vyrina/trailblaze-glyphs) | 2 / 2026-12-03 | MIT | 把拉丁文转成雅利洛-Ⅵ、仙舟、匹诺康尼、翁法罗斯四种游戏内文字，字体和 CRNN 模型都在浏览器里跑 | 有趣但字体是游戏素材，不是本项目的需求 |
| [kel-z/HSR-Scanner](https://github.com/kel-z/HSR-Scanner) | 209 / 2026-11-17 | GPL-3.0 | 读屏扫描星铁的遗器、光锥、角色，导出给配队工具 | 它从 v1.5.0 起每个版本的发版说明都写着「HDR 要关掉才能保证识别准确」。我们的门控按亮度挑字，HDR 改变亮度曲线，很可能同样受影响，而我们还没在 HDR 下测过：先写进悬浮助手说明，实机遇到再测 |
| [qew21/Genshin-Subtitles](https://github.com/qew21/Genshin-Subtitles) | 103 / 2026-12-06 | Apache-2.0 | 原神 / 星铁双语字幕，Kaption 的前身思路：中文按每两个字建索引挑候选，再按编辑距离找最接近的原句替换读到的行 | 同 Kaption，用整本剧本校正识别结果：不采用（见下面「要避开」）。我们实测漏采不到 1%、说话人纠错 170/170，收益小，却要每个版本下载约 100 MB 来源有问题的拆包文本，还可能把玩家没看过的台词带进提示词 |
| [AI-Hobbyist/StarRail_Datasets](https://github.com/AI-Hobbyist/StarRail_Datasets) | 357 / 2025-07-27（3.4 版） | 无 | 星铁游戏配音的 SVC / SVS / TTS 训练数据集（中日英韩全量包） | 直接是游戏音频的再分发，用来做语音克隆：**避开** |

### 三、自动化工具（只记录它们做什么，不借代码）

- [March7thAssistant](https://github.com/moesnow/March7thAssistant)（13,465 星，GPL-3.0）、[StarRailCopilot](https://github.com/LmeSzinc/StarRailCopilot)（4,218，GPL-3.0）、[StarRailOneDragon](https://github.com/OneDragon-Anything/StarRailOneDragon)（1,552，GPL-3.0）都在 2026-12 仍在更新。StarRailCopilot 的剧情部分是一组模板图（`assets/share/base/daemon/STORY_NEXT / STORY_OPTION / STORY_SKIP`），识别后**点击**；这些工具的核心是向游戏发鼠标键盘输入，正是本项目规则禁止的方向。
- 星铁剧情跳过脚本（如 [Honkai-Star-Rail-Dialogue-Skipper](https://github.com/Miladiu/Honkai-Star-Rail-Dialogue-Skipper)，CC0，34 星，2025-01 后未更新；[HSRDialogueSkipper](https://github.com/sunw4ve/HSRDialogueSkipper) 的 README 写着在试探能否绕过 ACE 内核反作弊，标记为 WIP jail）：既发输入又碰反作弊，**避开**。
- 版面识别不借代码，只借数字：上面 Kaption 的测量值比这些工具的模板图更有用。

### 四、能放进仓库的、只能当参考的、要避开的

| 类别 | 内容 | 判断 |
| --- | --- | --- |
| **可以发布** | 我们自己写的设定条目（现有做法）；人物官方译名、英文名、公开的外号作为 `name` / `en` / `aliases`（专有名词，设定库规则本来就豁免）；Kaption 的版面比例（几个数字，是实测事实，不是代码；仍要在我们自己的录像上复测后再写进 `screen_owner.py`）；「报告剧透 / 错误」这类交互设计 | 低风险 |
| **只能当参考，不进仓库** | TurnBasedGameData 的 TextMap、`TalkSentenceConfig`、`Story/Mission`（台词与剧情时间线）；Yatta 的 `release`、`fetter.description`、书籍；StarRailRes 的角色表和外号；dsh-hsr-lore 的章节清单；BWIKI 页面 | 可以在本机用来核对名字、版本、章节顺序，之后自己写；不复制文本（12 字重合规则），也不把原始数据、转换后的库或脚本的输出提交。BWIKI 内容是 CC BY-NC-SA，我们的设定库是自己的话，但引用来源要写 |
| **要避开** | 任何发鼠标键盘的自动化；绕过反作弊的做法；游戏配音数据集与基于它的声音克隆；Kaption 那种「用整库 TextMap 匹配 OCR 结果再换成原句」的做法（会显示玩家屏幕上没出现过的文本，也要在客户端带上数据挖掘的整库，违反「不读游戏没显示的内容」）；镜像或转存 TurnBasedGameData（HoYoverse 已 DMCA 过它的前身）；AGPL / GPL 代码（Kaption、March7th 等，借了会传染） | 禁止 |

关于「用 `release` 推 `since`」的补充：Yatta 的 `release` 是角色卡池上线时间，不是剧情首次登场；星神、NPC、地点没有这个字段。它只能当下限检查（某人物的 `since` 不应早于 TA 的实装版本，除非 TA 在更早的剧情里以 NPC 身份出场），不能直接当值写进去。要得到「某个任务第一次出现在哪个版本」，更可靠的办法是在本机克隆 TurnBasedGameData，对 `Story/Mission/<任务号>` 或 `MainMission.json` 里某个任务号用 `git log --diff-filter=A` 找第一次出现的提交，提交信息里就是构建号对应的版本。提前下载的客户端可能早于正式上线几天，所以结果当「不会更早」用，仍然以 BWIKI 的章节版本为准。

### 五、优先级

1. **用本机克隆的 TurnBasedGameData 给设定库做一次「`since` 体检」（只出差异报告，不提交数据）**。做法：本机克隆数据；解析 `MainMission.json` 的章节与任务顺序，用 git 历史得到每个主线任务首次出现的版本；和 `story.yaml` 里的篇章 `since` 比对，把对不上的列出来，再去 BWIKI 核实后手改。预期收益：设定库里 1.1、2.4–2.6 的空档（见 AGENTS.md）有了可核对的第二来源，防剧透的准确度直接取决于这一项。工作量：中（半天到一天，脚本放仓库外）。风险：数据来自被 DMCA 过的同类来源，只能本机使用。
2. **用同一份数据做 `mend_speaker` 的候选名单检查**。`TalkSentenceConfig` 的名字字段 + `MessageContactsConfig` 的联系人名，能列出游戏里真正出现过的说话人（含大量 NPC）。预期收益：目前纠错只认设定库里的 86 名人物，NPC 的名字读错就纠不了；至少可以统计「设定库缺哪些高频说话人」，再决定补条目（名字本身是专有名词，补条目时写自己的话）。工作量：小到中；不改 `mend_speaker` 的保守规则。风险：不要把名单直接塞进代码，每个名字要在 BWIKI 或游戏里确认后再加。
3. **用 Kaption 的实测版面在我们的三段录像上复测选项区和字幕区**。预期收益：它的选项区左缘更靠左（0.55 对我们的 0.62），能确认我们有没有漏掉长选项的左端；它的 `sideRowFilter` 起点（0.62）也可以对照 `screen_lines` 的版面切块。工作量：小（用 `capture-replay` 跑，结果写进采集评测）。风险：几乎没有，只是读它的数字，不用它的代码。
4. **补外号别名**：从 StarRailRes 的 `nickname.json` 里挑玩家字幕和聊天里真会出现的外号（「卡妈」「小三月」），自己核对后补进 `aliases`。预期收益：智库条和路由识别（「卡妈，你……」）覆盖更多说法，但字幕里几乎不会出现外号，主要受益是玩家打字提问。工作量：小。风险：AGPL 仓库，只取事实（谁有什么外号），不取文件；单字外号要走 `GENERIC` 保守规则。
5. **加「这条设定有误 / 是剧透」的反馈入口**（借 hsr-lore-overlay 的设计）。预期收益：设定库覆盖 4.7 的 86 名人物，支线不全，玩家反馈是持续校对 `since` 的唯一低成本来源；工作量：中（需要决定反馈存在哪：本地文件还是 GitHub issue 链接，推荐先用预填的 issue 链接，不发送任何数据）。风险：要说明不会上传游戏内容。

没有采用的：用 TextMap 反查原句来「纠正」OCR（见上表，违反「只读显示过的内容」）；接任何自动化工具（发输入）；星铁角色的语音数据集与克隆模型；Hakush.in（没能核实可访问性与条款）。
