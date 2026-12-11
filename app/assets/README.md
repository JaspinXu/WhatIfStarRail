# UI 素材说明

本目录中的四张角色立绘与四段中文角色语音来自《崩坏：星穹铁道》官方角色页公开使用的 HoYoverse CDN 资源：

- 官方角色页：https://hsr.hoyoverse.com/zh-cn/character
- 角色：三月七、丹恒、姬子、瓦尔特
- 获取日期：2026-07-28

素材仅用于本项目的非商业研究演示界面。角色、立绘、语音及相关知识产权归 HoYoverse / 相应权利人所有；本项目与 HoYoverse 无隶属或授权关系。

`ui/logo.webp`（「星铁如果说 / WhatIfStarRail」标题字）由图像模型为本项目绘制（2026-12-11），黑底转成透明。`ui/studio-banner.webp`（工作室横幅）和 README 头图是八位角色的官方立绘斜切拼接（三月七、景元、卡芙卡、流萤、白厄、黄泉、昔涟、爻光），由 `docs/assets/readme/src/hero.py` 生成；立绘原图只缓存在本机 Git 忽略的 `runs/posters`，不进仓库。它们替换了之前由图像模型绘制的 `ui/star-rail-paths.webp`（星轨与命途意象，没有人物）。

## 角色头像与立绘（悬浮助手、工作室、README 配图）

`src/astral_agents/overlay_ui/avatars/<设定库 id>.webp` 是官方角色页（https://hsr.hoyoverse.com/zh-cn/character）角色列表接口里的头像缩略图：裁去外框，缩成 96 像素。由 `scripts/avatars.py` 生成，获取日期 2026-12-11。只收设定库里有的人物；联动角色、同一人物的其他形态不收。`overlay_ui/art/<设定库 id>.webp` 是同一条目的完整立绘（同一接口的 `posterPC`），去掉最下面五分之一、缩到 560 像素宽，用作悬浮助手「此刻」卡片顶部的横幅，同样由 `scripts/avatars.py` 生成。版权归 HoYoverse 所有，仅用于本项目的非商业界面与说明。

命途徽记（`overlay_ui/index.html` 里的 `path-*` 符号）是本项目原创的线稿，不是游戏里的图标。
