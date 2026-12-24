"""Render the two "how it works" figures of the README:

    docs/assets/readme/pipeline.webp     subtitles -> story graph -> an answer
    docs/assets/readme/simulation.webp   one round of the multi-character simulator

The numbers come from the code, so a changed constant shows up on the next run; the steps are
words, so re-read them against ``capture_service``, ``companion.build_request`` and
``simulation.engine`` when those change:

    python docs/assets/readme/src/flow.py
"""
from pathlib import Path
from typing import get_args

from render import ROOT, UI, avatar, shoot

from astral_agents import companion
from astral_agents.companion_models import CaptureProfile
from astral_agents.domain.models import StateChange

OUT = ROOT / "docs" / "assets" / "readme"
HERE = Path(__file__).parent  # the strips on top of the cards are real: see overlay.py for where they come from
EVERY = CaptureProfile.model_fields["interval"].default
CHANGES = len(get_args(StateChange.model_fields["kind"].annotation))

BASE = """
* { box-sizing: border-box; }
html, body { margin: 0; overflow: hidden; }
body { position: relative; font-family: "HarmonyOS Sans SC", "MiSans", "Microsoft YaHei UI", sans-serif; color: #1b1d3a;
  background: radial-gradient(700px 320px at 88% -40px, rgba(255, 61, 139, .12), transparent 70%),
              radial-gradient(700px 320px at 12% -40px, rgba(0, 180, 239, .12), transparent 70%), #f5f4fa; }
h1, h2, h3, p { margin: 0; }
header { position: absolute; left: 44px; right: 44px; top: 32px; display: flex; align-items: baseline; gap: 22px; }
h1 { font-size: 36px; font-weight: 900; line-height: 1.1; letter-spacing: .02em; white-space: nowrap;
  background: linear-gradient(100deg, #ffad14 0%, #ff3d8b 36%, #7b5cff 68%, #00b4ef 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent; }
header p { font-size: 17px; color: #474c70; }
.card { position: absolute; border-radius: 22px; padding: 20px 20px 18px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--light) 20%, #fff) 0, #fff 120px);
  box-shadow: 0 1px 2px rgba(27, 29, 58, .05), 0 10px 26px rgba(27, 29, 58, .07); }
.head { display: flex; align-items: center; gap: 12px; margin-bottom: 14px; }
.num { flex: none; width: 36px; height: 36px; border-radius: 50%; display: grid; place-items: center; color: #fff; font-size: 19px;
  font-weight: 900; background: var(--light); box-shadow: 0 0 0 3px #fff, 0 5px 14px color-mix(in srgb, var(--light) 50%, transparent); }
h2 { font-size: 23px; font-weight: 900; line-height: 1.15; }
.head p { font-size: 15px; color: #5c6183; margin-top: 3px; }
.lane { border-radius: 16px; padding: 12px 14px; background: color-mix(in srgb, var(--light) 9%, #fff);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--light) 26%, transparent); }
.lane > b { display: block; font-size: 15px; font-weight: 800; color: color-mix(in srgb, var(--light) 62%, #1b1d3a); margin-bottom: 8px; }
.step { position: relative; padding-left: 20px; font-size: 15.5px; line-height: 1.42; color: #474c70; }
.step + .step { margin-top: 8px; }
.step::before { content: ""; position: absolute; left: 1px; top: 7px; width: 8px; height: 8px; rotate: 45deg; border-radius: 2px; background: var(--light); }
.step b { color: #1b1d3a; font-weight: 800; }
.down { display: flex; align-items: center; justify-content: center; gap: 8px; height: 34px; font-size: 14.5px; font-weight: 700; color: #5c6183; }
.go { position: absolute; }
svg { display: block; overflow: visible; }
"""


def arrow(x, y, width, color):
    return (f'<svg class="go" style="left:{x}px;top:{y}px" width="{width}" height="20" fill="none" stroke="{color}" stroke-width="3" '
            f'stroke-linecap="round" stroke-linejoin="round"><path d="M2 10h{width - 6}M{width - 13} 2l9 8-9 8"/></svg>')


DOWN = ('<svg width="14" height="18" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M7 1v14M2 10.5l5 5 5-5"/></svg>')


def step(title, text):
    return f'<p class="step"><b>{title}</b>　{text}</p>'


def head(number, title, text):
    return f'<div class="head"><span class="num">{number}</span><div><h2>{title}</h2><p>{text}</p></div></div>'


def art(name):
    return f'<img class="art" src="flow-{name}.webp" alt="">'


def subtitle_strip():
    """The name and line in the recorded frame, boxed the way capture reads them."""
    left, top, scale = 542, 754, .45  # of the frame's own pixels
    boxes = "".join(f'<i style="left:{(x - left) * scale:g}px;top:{(y - top) * scale:g}px;width:{w * scale:g}px;height:{h * scale:g}px"></i>'
                    for x, y, w, h in [(896, 794, 128, 52), (556, 852, 810, 46)])
    return (f'<div class="art seen" style="background-image:url(game.webp);background-size:{1856 * scale}px auto;'
            f'background-position:{-left * scale:g}px {-top * scale:g}px">{boxes}</div>')


def page(size, css, body):
    return (f'<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>{BASE}'
            f'html, body {{ width: {size[0]}px; height: {size[1]}px; }}{css}</style></head><body>{body}</body></html>')


GRAPH_CSS = """
.graph { position: absolute; left: 0; top: 158px; }
.art { display: block; width: calc(100% + 40px); height: 92px; margin: -20px -20px 8px; border-radius: 22px 22px 0 0;
  object-fit: cover; }
.seen { position: relative; overflow: hidden; }
.seen i { position: absolute; border: 2px solid #00c2ff; border-radius: 6px; box-shadow: 0 0 10px rgba(0, 194, 255, .6); }
.graph text { font-size: 15px; fill: #474c70; }
.graph .say { font-weight: 800; fill: #1b1d3a; }
.graph .if { font-weight: 800; fill: #b3208f; }
.rules { position: absolute; left: 20px; right: 20px; bottom: 18px; }
.sees { display: grid; gap: 7px; }
.sees p { display: flex; justify-content: space-between; align-items: baseline; gap: 10px; font-size: 15.5px; font-weight: 800; }
.sees span { font-size: 14.5px; font-weight: 400; color: #5c6183; text-align: right; }
.model { padding: 11px 14px; border-radius: 16px; color: #fff; background: linear-gradient(100deg, #ff3d8b, #7b5cff); text-align: center;
  box-shadow: 0 8px 20px rgba(123, 92, 255, .3); font-size: 16.5px; font-weight: 800; }
.model span { display: block; font-size: 14.5px; font-weight: 400; margin-top: 2px; }
.outs { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 8px; }
.outs p { border-radius: 14px; padding: 9px 4px; text-align: center; font-size: 16px; font-weight: 800; background: #fff; box-shadow: inset 0 0 0 1.5px rgba(123, 92, 255, .35); }
.outs span { display: block; font-size: 13.5px; font-weight: 400; color: #5c6183; margin-top: 1px; }
.outs .new { box-shadow: inset 0 0 0 1.5px #ff3d8b; }
.doors { position: absolute; left: 40px; right: 40px; bottom: 32px; height: 104px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; }
.door { position: relative; border-radius: 22px; background: #fff; box-shadow: 0 1px 2px rgba(27, 29, 58, .05), 0 10px 26px rgba(27, 29, 58, .07); padding: 0 18px 0 104px; display: grid; align-content: center; }
.door h3 { font-size: 19px; font-weight: 900; } .door p { font-size: 15px; color: #474c70; margin-top: 4px; line-height: 1.4; }
.door img { position: absolute; left: 14px; bottom: 6px; height: 104px; }
.door .plug { position: absolute; left: 26px; top: 24px; width: 56px; height: 56px; border-radius: 18px; display: grid; place-items: center; background: linear-gradient(135deg, #00b4ef, #7b5cff); color: #fff; font-size: 21px; font-weight: 900; }
"""


def node(x, y, color, *, hollow=False):
    fill = "#fff" if hollow else color
    dash = ' stroke-dasharray="3 3"' if hollow else ""
    return f'<rect x="{x - 9}" y="{y - 9}" width="18" height="18" rx="4" transform="rotate(45 {x} {y})" fill="{fill}" stroke="{color if hollow else "#fff"}" stroke-width="2.5"{dash}/>'


def face(name, x, y, ring):
    r = 21
    return (f'<clipPath id="c{x}{y}"><circle cx="{x}" cy="{y}" r="{r}"/></clipPath><circle cx="{x}" cy="{y}" r="{r + 3}" fill="{ring}"/>'
            f'<image href="{avatar(name)}" x="{x - r}" y="{y - r}" width="{2 * r}" height="{2 * r}" clip-path="url(#c{x}{y})"/>')


def graph():
    """The story graph as it grows: the game's own line in amber, a "what if" beside it in pink-violet."""
    gold, pink, violet = "#f5a11a", "#ff3d8b", "#7b5cff"
    return f"""<svg class="graph" width="384" height="352">
<defs><linearGradient id="if" x1="0" y1="0" x2="0" y2="1"><stop stop-color="{pink}"/><stop offset="1" stop-color="{violet}"/></linearGradient></defs>
<path d="M50 26V318" stroke="{gold}" stroke-width="4" stroke-linecap="round"/>
<path d="M50 186C50 226 214 196 214 236V318" stroke="url(#if)" stroke-width="4" fill="none" stroke-linecap="round"/>
{node(50, 34, gold)}{node(50, 104, gold)}{node(50, 176, gold)}{node(50, 250, gold)}{node(50, 316, gold)}
{node(214, 244, pink)}{node(214, 316, violet)}
{face("丹恒", 98, 34, "#ffe2ad")}<text class="say" x="130" y="30">游戏里的一句台词</text><text x="130" y="50">一句一个节点</text>
{face("三月七", 98, 104, "#ffe2ad")}<text class="say" x="130" y="100">下一句接在后面</text><text x="130" y="120">说话人一起记下</text>
<text class="say" x="78" y="166">你在选项里选的那句</text><text x="78" y="186">没选的也留着，能拿来问「如果」</text>
<text x="72" y="255">原剧情继续</text><text x="72" y="321">一字不改</text>
<text class="if" x="236" y="239">如果……</text><text x="236" y="259">你改写的那一步</text>
<text class="if" x="236" y="311">续演</text><text x="236" y="331">故事接着往下走</text></svg>"""


def pipeline():
    size = (1280, 866)
    cyan, amber, violet = "#00a9e0", "#f5a11a", "#7b5cff"
    top, height = 100, 606
    body = f"""<header><h1>一句台词的旅程</h1><p>截图和故事库都留在你的电脑上；生成时，才把需要的文字发给你选的模型。</p></header>
<section class="card" style="--light:{cyan};left:40px;top:{top}px;width:376px;height:{height}px">
{subtitle_strip()}{head(1, "捕捉", "看见屏幕上的台词")}
<div class="lane"><b>采样线程 · 每 {EVERY:g} 秒看一眼</b>
{step("找到字幕", "跟着游戏窗口走；被别的窗口挡住就跳过")}
{step("等它停稳", "画面停住、又换了字，才算新的一句")}
{step("过场动画", "字幕更靠下，也一起看")}
{step("对话选项", "记下你选中的那一句")}</div>
<div class="down">{DOWN}画面排队，点得快也跟得上</div>
<div class="lane"><b>识别线程 · 截图不落盘</b>
{step("本地 OCR", "RapidOCR，按版面分出名字和台词")}
{step("整理成句", "同一句只存一次，翻页的长句接回一句，认错的名字改回来")}</div>
</section>
<section class="card" style="--light:{amber};left:448px;top:{top}px;width:384px;height:{height}px">
{art("branch")}{head(2, "故事图", "只往后加，从不改写")}
{graph()}
<div class="rules lane">{step("各走各的", "一条分支看不到旁边分支的事")}
{step("SQLite", f"每天自动备份，留最近 {companion.BACKUPS} 份")}</div>
</section>
<section class="card" style="--light:{violet};left:864px;top:{top}px;width:376px;height:{height}px">
{art("answer")}{head(3, "生成", "只给 TA 该知道的")}
<div class="lane sees"><b style="margin-bottom:1px">这次回复能看到的</b>
<p>最近的剧情<span>更早的换成前情提要</span></p>
<p>你们聊过的<span>最近 {companion.CONTEXT_CHATS} 轮</span></p>
<p>TA 说过的原话<span>按相关度挑，最多 {companion.VOICE_LINES} 句</span></p>
<p>角色卡<span>身份、语气、知识边界</span></p>
<p>设定库<span>按你的进度，不剧透</span></p>
<p>所有「如果」<span>改过的事一直算数</span></p></div>
<div class="down">{DOWN}</div>
<div class="model">你选的模型<span>边写边显示；没接模型时给离线示意</span></div>
<div class="down">{DOWN}</div>
<div class="outs"><p>对话<span>一个人，或</span><span>「大家」{companion.GROUP_SIZE} 人</span></p><p class="new">如果<span>改写一步</span><span>存成新节点</span></p><p class="new">续演<span>往下演一轮</span><span>存成新节点</span></p></div>
</section>
{arrow(419, 410, 27, cyan)}{arrow(835, 410, 27, amber)}
<div class="doors">
<div class="door"><img src="elio.webp" alt=""><h3>悬浮助手</h3><p>跟着字幕，直接和人物说话</p></div>
<div class="door"><img src="march.webp" alt=""><h3>工作室</h3><p>看分支地图、改角色、写开局</p></div>
<div class="door"><span class="plug">API</span><h3>本地接口</h3><p>别的字幕工具也能送台词进来</p></div>
</div>"""
    shoot(page(size, GRAPH_CSS, body), size, OUT / "pipeline.webp", files=[UI / "elio.webp", UI / "march.webp", HERE / "game.webp", *HERE.glob("flow-*.webp")])


SIM_CSS = """
.who { position: relative; display: grid; grid-template-columns: 78px 1fr 20px 1fr 20px 1fr 20px 74px; align-items: center; height: 82px; border-radius: 18px; padding: 0 12px 0 8px;
  background: color-mix(in srgb, var(--own) 9%, #fff); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--own) 28%, transparent); }
.who + .who { margin-top: 10px; }
.who figure { margin: 0; text-align: center; font-size: 13.5px; font-weight: 800; }
.who figure img { display: block; width: 46px; height: 46px; margin: 0 auto 3px; border-radius: 50%; box-shadow: 0 0 0 2px #fff, 0 0 0 4px var(--own); }
.who div { font-size: 16px; font-weight: 800; line-height: 1.3; } .who div span { display: block; font-size: 14px; font-weight: 400; color: #5c6183; }
.who svg { color: #868aa8; } .who strong { font-size: 16px; font-weight: 900; text-align: center; color: color-mix(in srgb, var(--own) 72%, #1b1d3a); }
.box { border-radius: 16px; padding: 9px 14px; background: color-mix(in srgb, var(--light) 9%, #fff); box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--light) 26%, transparent); font-size: 16.5px; font-weight: 800; }
.box span { display: block; font-size: 14.5px; font-weight: 400; color: #5c6183; margin-top: 2px; line-height: 1.4; }
.box + .box { margin-top: 8px; }
.stop { margin-top: 12px; border-radius: 14px; padding: 10px 14px; font-size: 15px; color: #8f1d45; background: #ffeef4; box-shadow: inset 0 0 0 1px rgba(255, 61, 139, .3); }
.commit { border-radius: 16px; padding: 12px 14px; color: #fff; font-size: 16.5px; font-weight: 800; background: linear-gradient(100deg, #12a876, #00a9e0); box-shadow: 0 8px 20px rgba(18, 168, 118, .28); }
.commit span { display: block; font-size: 14.5px; font-weight: 400; margin-top: 2px; }
.after { position: absolute; left: 40px; right: 40px; bottom: 32px; height: 84px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 20px; }
.after div { border-radius: 20px; background: #fff; box-shadow: 0 1px 2px rgba(27, 29, 58, .05), 0 10px 26px rgba(27, 29, 58, .07); padding: 0 20px; display: grid; align-content: center; font-size: 17px; font-weight: 900; }
.after span { font-size: 15px; font-weight: 400; color: #474c70; margin-top: 3px; }
.again { position: absolute; left: 0; top: 0; } .again text { font-size: 15.5px; font-weight: 800; fill: #0d8a60; }
"""


def simulation():
    size = (1280, 740)
    indigo, violet, green = "#5b7cff", "#7b5cff", "#12a876"
    top, height = 100, 466
    then = '<svg width="16" height="14" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M1 7h12M8 2l5 5-5 5"/></svg>'
    crew = "".join(
        f'<div class="who" style="--own:{own}"><figure><img src="{avatar(name)}" alt="">{name}</figure>'
        f'<div>看到的<span>在场的和公开的</span></div>{then}<div>记得的<span>只搜自己的记忆</span></div>{then}'
        f'<div>怎么决定<span>规则策略或模型</span></div>{then}<strong>想做<br>什么</strong></div>'
        for name, own in [("三月七", "#ff5fb8"), ("丹恒", "#12a876"), ("姬子", "#ff5a3d"), ("瓦尔特", "#c98a12")])
    body = f"""<header><h1>模拟的一轮</h1><p>四个人先各看各的、各想各的；过了规则的事件，才会改变世界。</p></header>
<section class="card" style="--light:{indigo};left:40px;top:{top}px;width:252px;height:{height}px">
{head(1, "世界", "这一轮开始时")}
<div class="box">开始快照<span>四个人都从这一份出发</span></div>
<div class="box">世界状态<span>地点、资源、线索、关系，只能由事件改变</span></div>
<div class="box">事件日志<span>每条接着上一条算校验值，改一处就对不上</span></div>
<div class="box">各人的秘密<span>只写进本人的记忆，别人的观察里不会出现</span></div>
</section>
<section class="card" style="--light:{violet};left:324px;top:{top}px;width:596px;height:{height}px">
{head(2, "四个人", "同一份快照，四个视角；观察全部做好，才开始行动")}
{crew}
</section>
<section class="card" style="--light:{green};left:952px;top:{top}px;width:288px;height:{height}px">
{head(3, "裁决", "想做的，不等于发生的")}
<div class="box">泄密检查<span>谁说出别人的秘密，整轮不生效</span></div>
<div class="box">规则裁决<span>不合规则的行动改成等待</span></div>
<div class="box">改变世界<span>只认 {CHANGES} 种变更，逐项校验</span></div>
<div class="box">连续性检查<span>前后对不上，整轮不生效</span></div>
<div class="commit" style="margin-top:10px">一次提交<span>事件、记忆、状态同时写入</span></div>
</section>
{arrow(295, 312, 27, indigo)}{arrow(923, 312, 27, violet)}
<svg class="again" width="1280" height="740" fill="none"><path d="M1096 570v14a14 14 0 0 1-14 14H180a14 14 0 0 1-14-14v-8" stroke="#12a876" stroke-width="3" stroke-dasharray="7 6"/>
<path d="M158 581l8-10 8 10" stroke="#12a876" stroke-width="3" stroke-linecap="round" stroke-linejoin="round"/>
<rect x="566" y="584" width="112" height="28" rx="14" fill="#f5f4fa"/><text x="622" y="604" text-anchor="middle">下一轮</text></svg>
<div class="after"><div>能重放<span>从空白状态重跑日志，结果必须一样</span></div>
<div>能审计<span>每个人看到、想起、决定了什么都有记录</span></div>
<div>能分享<span>导出默认去掉私密记忆和推理过程</span></div></div>"""
    shoot(page(size, SIM_CSS, body), size, OUT / "simulation.webp")


if __name__ == "__main__":
    pipeline()
    simulation()
