# 星铁知识库数据格式

`lore/*.yaml`（`chapters.yaml` 除外，见最后）。每个文件：

```yaml
version: 1
entities:
  - id: march-7th              # 全库唯一，小写 ASCII + 连字符
    type: character            # character | aeon | path | faction | world | location | term | arc
    name: 三月七               # 简体中文官方译名（游戏内显示的名字）
    en: March 7th              # 官方英文名，可省略
    aliases: [三月]            # 字幕/对白里可能出现的其他叫法，不含 name 本身
    since: "1.0"               # 主线剧情最早在哪个版本说出这个名字（防剧透用，见下）
    summary: >-                # 用我们自己的话写，≤120 字，只写 since 版本时已知的信息
      ……
    facts:                     # 可选：之后揭示的重要事实，每条 ≤60 字，自己的话
      - {text: "……", since: "2.0"}
    relations:                 # 可选：指向其他实体的 id
      - {type: member_of, target: astral-express, since: "1.0"}
    forms:                     # 可选：同一个人的其他形态，各有自己的头像和命途
      - {id: march-7th-the-hunt, name: 三月七·巡猎, since: "2.4", path: path-the-hunt}
    sources: ["https://…"]     # 至少一个出处
```

关系类型：`member_of` 所属 · `follows` 行于某命途 · `aeon_of` 命途的星神 · `located_in` 位于 · `appears_in` 出场于剧情篇章 · `ally` 同伴 · `rival` 对立 · `family` 亲属 · `mentor` 师徒 · `created` 创造 · `leads` 领导。

规则：
- 不收录台词，不复制原文，只用自己的话概括；除了专有名词，和出处连续相同超过 11 个字就改写。
- 不确定的事实不写；事实、关系、形态的 `since` 拿不准时，写能确认的较晚版本，宁可晚揭示也不剧透。
- 条目自己的 `since` 不能写晚：程序靠字幕里出现的名字推断玩家玩到哪，名字在 1.0 说出口、条目却标 2.2，一听到就会把 2.2 以前的内容全放出来。它等于主线第一次说出这个名字（或别名）的版本，`summary` 只写那时知道的，之后才揭晓的拆进 `facts`。改完跑 `python scripts/lore_versions.py`。
- 形态的名字不用再写进 `aliases`；`follows` 只写本人初始形态的命途，形态的命途写在 `path`。形态的 `id` 用官方英文名，头像文件就叫这个名字。
- 联动角色的 `summary` 以「联动角色，来自《……》」开头，只写他们在星铁里的事。
- 剧情篇章（arc）的 `since` 是该篇章开始的版本，并用 `facts` 按版本记录关键转折。

`chapters.yaml` 是开拓任务的章节表，给工作室的「我已经玩到」用：`chapters` 里每条是 `act`（第几幕和地点）、`title`（游戏里显示的章节名）、`since`（所在版本），按游戏里的先后排，新版本追加在末尾，不写剧情。
