"""Render docs/assets/readme/hero.webp: the title over the star-rail art, with people from each world.

The background (app/assets/ui/star-rail-paths.webp, also the studio's banner) was painted with an image model for this
project: the Express on a rail of starlight past nine signs of the paths. People are the
official avatars the overlay ships (scripts/avatars.py). Re-run after changing either:

    python docs/assets/readme/src/hero.py
"""
from render import ROOT, avatar, shoot

ART = ROOT / "app" / "assets" / "ui" / "star-rail-paths.webp"
OUT = ROOT / "docs" / "assets" / "readme" / "hero.webp"
# One stop per world the story has reached so far, with a few of the people met there.
STOPS = [
    ("星穹列车", ["三月七", "丹恒", "姬子", "瓦尔特"]),
    ("雅利洛-VI", ["布洛妮娅", "希儿", "杰帕德"]),
    ("仙舟「罗浮」", ["景元", "镜流", "符玄"]),
    ("匹诺康尼", ["知更鸟", "黄泉", "砂金"]),
    ("翁法罗斯", ["阿格莱雅", "遐蝶", "白厄"]),
]

PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
html, body { margin: 0; width: 1280px; height: 640px; overflow: hidden; background: #0a0e20; }
body { position: relative; font-family: "Noto Sans SC", "Microsoft YaHei UI", sans-serif; color: #eef0f7; }
.art { position: absolute; right: 0; top: 0; height: 640px; }
.veil { position: absolute; inset: 0;
  background: linear-gradient(90deg, #0a0e20 0, #0a0e20 300px, rgba(10, 14, 32, .86) 420px, rgba(10, 14, 32, 0) 700px),
              linear-gradient(0deg, rgba(10, 14, 32, .7) 0, rgba(10, 14, 32, 0) 120px); }
.copy { position: absolute; left: 64px; top: 66px; width: 620px; }
.label { margin: 0; font-size: 14px; color: #dcc293; letter-spacing: .12em; }
h1 { margin: 14px 0 0; font: 800 72px/1 "Noto Serif SC", Georgia, serif; letter-spacing: -.01em; color: #f6efe0; }
h2 { margin: 12px 0 0; font: 700 34px/1.1 "Noto Serif SC", serif; letter-spacing: .32em; color: #dcc293; }
.lede { margin: 26px 0 0; font-size: 20px; line-height: 1.6; color: #e6e9f3; }
.sub { margin: 4px 0 0; font: italic 15px/1.6 Georgia, serif; color: #8f98b8; }
.route { position: absolute; left: 64px; top: 404px; width: 640px; }
.route p { margin: 0 0 16px; font-size: 13px; color: #8f98b8; letter-spacing: .06em; }
.route p b { color: #dcc293; font-weight: 600; }
.stops { position: relative; display: flex; justify-content: space-between; }
/* the rail the stops sit on */
.stops::before { content: ""; position: absolute; left: 18px; right: -40px; top: 58px; height: 2px;
  background: linear-gradient(90deg, #dcc293, rgba(220, 194, 147, .5) 80%, rgba(220, 194, 147, 0)); }
.stop { position: relative; display: flex; flex-direction: column; align-items: center; width: 120px; }
.faces { display: flex; height: 40px; }
.faces img { width: 40px; height: 40px; border-radius: 50%; margin-left: -12px; border: 2px solid #0a0e20;
  box-shadow: 0 0 0 1px rgba(220, 194, 147, .45); background: #121a33; }
.faces img:first-child { margin-left: 0; }
.dot { width: 10px; height: 10px; margin-top: 12px; border-radius: 50%; background: #0a0e20; border: 2px solid #dcc293; }
.stop:first-child .dot { background: #dcc293; }
.name { margin-top: 10px; font-size: 14px; color: #eef0f7; white-space: nowrap; }
</style></head><body>
<img class="art" src="star-rail-paths.webp" alt="">
<div class="veil"></div>
<div class="copy">
  <p class="label">崩坏：星穹铁道 · 非官方同人伴游</p>
  <h1>WhatIfStarRail</h1>
  <h2>星铁如果说</h2>
  <p class="lede">如果你能在那一刻开口，故事会不会不一样？</p>
  <p class="sub">Talk to anyone in the scene, then rewrite the moment.</p>
</div>
<div class="route">
  <p>跟着游戏字幕，<b>和这一幕里的人说话</b>：只用你已经看过的剧情</p>
  <div class="stops">{STOPS}</div>
</div>
</body></html>"""


def main():
    stops = "".join(
        '<div class="stop"><div class="faces">' + "".join(f'<img src="{avatar(n)}" alt="{n}">' for n in people)
        + f'</div><i class="dot"></i><span class="name">{world}</span></div>'
        for world, people in STOPS)
    shoot(PAGE.replace("{STOPS}", stops), (1280, 640), OUT, files=[ART])


if __name__ == "__main__":
    main()
