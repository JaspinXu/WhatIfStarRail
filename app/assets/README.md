# UI 素材说明

本目录中的四张角色立绘与四段中文角色语音来自《崩坏：星穹铁道》官方角色页公开使用的 HoYoverse CDN 资源：

- 官方角色页：https://hsr.hoyoverse.com/zh-cn/character
- 角色：三月七、丹恒、姬子、瓦尔特
- 获取日期：2026-07-28

素材仅用于本项目的非商业研究演示界面。角色、立绘、语音及相关知识产权归 HoYoverse / 相应权利人所有；本项目与 HoYoverse 无隶属或授权关系。

`ui/star-rail-paths.webp`（工作室横幅、README 头图背景）由图像模型为本项目绘制（2026-12-11）：一列列车沿星轨驶过九个象征命途的星神意象。画面里没有游戏素材、人物、文字和 Logo。它替换了 2026-07-28 以三月七官方立绘为参考生成的 `ui/march-comm-hero-v1.png`。

## 角色头像（悬浮助手名牌、README 配图）

`src/astral_agents/overlay_ui/avatars/<设定库 id>.webp` 是官方角色页（https://hsr.hoyoverse.com/zh-cn/character）角色列表接口里的头像缩略图：裁去外框，缩成 96 像素。由 `scripts/avatars.py` 生成，获取日期 2026-12-11。只收设定库里有的人物；联动角色、同一人物的其他形态不收。版权归 HoYoverse 所有，仅用于本项目的非商业界面与说明。

命途徽记（`overlay_ui/index.html` 里的 `path-*` 符号）是本项目原创的线稿，不是游戏里的图标。README 头图背景就是上面的 `ui/star-rail-paths.webp`。
