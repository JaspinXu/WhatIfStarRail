# UI 素材说明

本目录中的四张角色立绘与四段中文角色语音来自《崩坏：星穹铁道》官方角色页公开使用的 HoYoverse CDN 资源：

- 官方角色页：https://hsr.hoyoverse.com/zh-cn/character
- 角色：三月七、丹恒、姬子、瓦尔特
- 获取日期：2026-07-28
- 2026-12-24 立绘从 PNG 转成 WebP（质量 92，尺寸不变，透明通道无损），四张共 9.9 MB → 2.0 MB

素材仅用于本项目的非商业研究演示界面。角色、立绘、语音及相关知识产权归 HoYoverse / 相应权利人所有；本项目与 HoYoverse 无隶属或授权关系。

## 为本项目绘制的插画（`art/`、`ui/logo.webp`）

2026-12-12 用即梦（Dreamina）的图像模型为本项目绘制，生成后用 PIL 重新保存（去掉生成工具写入的元数据）：

- `art/keyart.webp`：主视觉。三月七收到屏幕外的消息，身后的星轨分岔成各色的「如果」。以本目录的三月七官方立绘为人物参考（保持初始形态）。工作室头图直接用它，README 头图和它的循环动图由它和标题字合成（`docs/assets/readme/src/hero.py`）。
- `ui/logo.webp`：「星铁如果说」标题字，即梦抠图后为透明底。
- `art/starter-departure.webp`、`starter-letter.webp`、`starter-signal.webp`：三段原创开局的插画，不含人物。
- `art/sim-thalassa.webp`：多人物模拟「静默航线」的场景（失联运输舰的指挥舱），不含人物。
- `art/sticker-march-7th.webp`：三月七的 Q 版贴纸，工作室没有剧情时的引导，以官方立绘为参考。`src/astral_agents/overlay_ui/march.webp` 是同一张贴纸补上白色贴纸边、缩到 324 像素高，悬浮助手选三月七形态时就是它。
- `overlay_ui/march-waiting.webp`、`march-asleep.webp`、`march-writing.webp`、`march-ready.webp`、`march-error.webp`（2026-12-23）：同一张贴纸的另外五个姿势，即梦的图像模型以 `sticker-march-7th.webp` 为参考画的，灰底上生成，本地抠图、补白边，缩到和 `march.webp` 一样的画布。
- `overlay_ui/elio.webp` 和 `elio-waiting.webp`、`elio-asleep.webp`、`elio-writing.webp`、`elio-ready.webp`、`elio-error.webp`（2026-12-23，2026-12-24 重画）：黑猫形态的艾利欧，悬浮助手的默认形态，用 Codex（gpt-image）绘制。长相参考 4.8 版本剧情里的黑猫（玩家自己录的游戏画面，不进仓库）和官方千星纪游 PV「故事之外：第8场」：匀称的黑猫，外眼角上挑的金色杏仁眼、细竖瞳，口鼻和胡须隐在黑里，毛梢像水墨一样散开；姿势和道具（剧本、信）是本项目的设计。灰底上生成，本地按明暗差抠出半透明的墨丝，不加贴纸白边，身后垫一层很淡的光。剧情没有说艾利欧就是这只猫，这里沿用玩家习惯的叫法。
- `overlay_ui/elio-perch.webp`、`march-perch.webp`（2026-12-24）：趴（坐）在游戏对话那条细线上的姿势，用 Codex（gpt-image）以各自现有的贴纸为参考画的（艾利欧那张随上面一起重画），同样在灰底上生成、本地抠图。线在画布高度的 228/324 处，线头对着 `overlay.PERCH`。

- `site/img/scene-1.webp`、`scene-2.webp`、`scene-3.webp`（2026-12-25）：网站第一屏的三幕，都不含人物。第一幕是 `starter-letter` 的 2560×1440 原图左右翻转；第二幕（拆开的信和划掉终点站的车票）用即梦里的 GPT Image 以它为参考改画，只把信和车票那一块合成回原图；第三幕（列车到站）同样由 GPT Image 把窗外改成夜里的站台。`site/img/share.jpg` 是网站自己的截图。

三月七和艾利欧是 HoYoverse 的角色，这些是非商业的同人插画。它们替换了之前用官方立绘斜切拼成的横幅（`ui/studio-banner.webp`）和官方世界图。

## README 配图里的游戏画面

`docs/assets/readme/src/game.webp`（README 悬浮助手配图的背景，也用在「工作原理」图里）和 `flow-branch.webp`（对话选项）是作者自己试玩时的游戏画面（2026-12-24，4.8 版本，去掉了最下面带 UID 的一条），版权归 HoYoverse 所有，只用来说明这个非商业同人工具怎么用。`flow-answer.webp` 是本项目面板的截图。

## 角色头像与立绘（悬浮助手、工作室、README 配图）

`src/astral_agents/overlay_ui/avatars/<设定库 id>.webp` 是官方角色页（https://hsr.hoyoverse.com/zh-cn/character）角色列表接口里的头像缩略图：裁去外框，缩成 96 像素。由 `scripts/avatars.py` 生成，获取日期 2026-12-24，共 91 张：官方角色页上的每个角色，包括同一人物的其他形态和联动角色。`overlay_ui/art/<设定库 id>.webp` 是同一条目的完整立绘（同一接口的 `posterPC`），去掉最下面五分之一、缩到 560 像素宽，用在工作室的人物卡上（v0.16.1 起悬浮助手里不再用），同样由 `scripts/avatars.py` 生成。版权归 HoYoverse 所有（联动角色另属各自作品的权利方），仅用于本项目的非商业界面与说明。

## 网站的字体

`site/serif.woff2` 是 Noto Serif SC（思源宋体，Adobe 与 Google，SIL Open Font License 1.1，许可全文见 `site/serif-LICENSE.txt`）裁到网页用到的一百多个字，由 `scripts/website.py --font` 生成。

## 徽记与图标

命途徽记（`overlay_ui/index.html` 里的 `path-*` 符号）是本项目原创的线稿，不是游戏里的图标。

程序图标（`ui/icon.ico`，托盘、桌面和开始菜单快捷方式、工作室的浏览器标签都用它；2026-12-24 换新）是本项目原创：淡金到淡紫的月盘前一个金眼黑猫头，用代码画。16–256 像素每个尺寸单独画，32 像素以下眼睛放大、不画竖瞳，缩到托盘的 16 像素仍认得出是猫。
