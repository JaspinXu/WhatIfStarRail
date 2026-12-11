"""Render docs/assets/readme/paths.webp: everyone the lore knows with an avatar, by the path they walk.

Read from the lore (``follows`` / ``aeon_of``, latest version), drawn with the overlay's own
avatars and path glyphs. Re-run after adding people to the lore or refreshing avatars:

    python docs/assets/readme/src/paths.py
"""
from collections import defaultdict

from render import ROOT, UI, glyphs, shoot

from astral_agents.lore import default_lore, path_of

OUT = ROOT / "docs" / "assets" / "readme" / "paths.webp"
EVERYTHING = "99.0"  # the README shows the whole map, not one player's progress
# The game's own order of the paths, with the light of each Aeon's sign in the hero art.
PATHS = [("destruction", "#ff6b6b"), ("the-hunt", "#5fd4f4"), ("erudition", "#7f9cff"),
         ("harmony", "#f59ee0"), ("nihility", "#b28cff"), ("preservation", "#ffb85c"),
         ("abundance", "#6fe3a0"), ("remembrance", "#c7a6ff"), ("elation", "#ff8a7a")]

PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
html, body { margin: 0; width: 1280px; height: 500px; overflow: hidden; }
body { font-family: "Noto Sans SC", "Microsoft YaHei UI", sans-serif; color: #eef0f7;
  background: radial-gradient(900px 420px at 50% -60px, #1c2550, transparent 70%), #0a0e20; }
.stars { position: absolute; inset: 0; background-image: {STARS}; }
header { position: absolute; left: 56px; right: 56px; top: 40px; display: flex; align-items: baseline; gap: 22px; }
h1 { margin: 0; font: 800 34px/1 "Noto Serif SC", serif; color: #f6efe0; letter-spacing: .04em; }
header p { margin: 0; font-size: 15px; color: #8f98b8; }
header p b { color: #dcc293; font-weight: 600; }
.map { position: absolute; left: 40px; right: 40px; top: 118px; display: grid; grid-template-columns: repeat(9, 1fr); }
.path { position: relative; display: flex; flex-direction: column; align-items: center; }
/* each path's column carries a faint light of its Aeon's colour, nothing more */
.path::before { content: ""; position: absolute; top: -18px; width: 120px; height: 140px; border-radius: 50%;
  background: radial-gradient(closest-side, color-mix(in srgb, var(--light) 26%, transparent), transparent); }
.medal { position: relative; width: 52px; height: 52px; border-radius: 50%; display: grid; place-items: center;
  background: #0d1430; color: #dcc293; box-shadow: 0 0 0 1px rgba(220, 194, 147, .6), 0 0 0 5px #0a0e20,
  0 0 0 6px color-mix(in srgb, var(--light) 45%, transparent); }
.medal svg { width: 30px; height: 30px; fill: none; stroke: currentColor; stroke-width: 1.6; stroke-linecap: round; stroke-linejoin: round; }
.path h2 { position: relative; margin: 14px 0 0; font: 700 20px/1 "Noto Serif SC", serif; color: #f1e3c4; letter-spacing: .12em; }
.aeon { position: relative; margin: 6px 0 0; font-size: 12px; color: #8f98b8; }
.count { position: relative; margin: 2px 0 12px; font-size: 12px; color: #dcc293; }
/* the people: a thin rail down the column, faces hung along it */
.people { position: relative; display: grid; grid-template-columns: repeat(3, 34px); gap: 6px; }
.people::before { content: ""; position: absolute; left: 50%; top: -8px; bottom: -4px; width: 1px;
  background: linear-gradient(rgba(220, 194, 147, .45), rgba(220, 194, 147, 0)); }
.people img { position: relative; width: 34px; height: 34px; border-radius: 50%; background: #121a33;
  box-shadow: 0 0 0 1.5px #0a0e20, 0 0 0 2.5px rgba(220, 194, 147, .4); }
footer { position: absolute; left: 56px; bottom: 20px; font-size: 12px; color: #626b8c; }
</style></head><body>
<div class="stars"></div>
{GLYPHS}
<header><h1>命途星图</h1><p>设定库里有官方头像的 <b>{PEOPLE} 位人物</b>，按各自行于的命途排列。每一位都可以在你看过的剧情里被问一个「如果」。</p></header>
<div class="map">{COLUMNS}</div>
<footer>头像来自《崩坏：星穹铁道》官方网站，版权归 HoYoverse 所有；命途徽记为本项目原创线稿。</footer>
</body></html>"""


def stars(n=70, seed=5):
    import random
    rng = random.Random(seed)
    return ", ".join(
        f"radial-gradient({rng.choice([1, 1, 1.5, 2])}px {rng.choice([1, 1, 1.5, 2])}px at "
        f"{rng.uniform(0, 100):.1f}% {rng.uniform(0, 100):.1f}%, rgba(232, 236, 255, {rng.uniform(.25, .7):.2f}), transparent)"
        for _ in range(n))


def main():
    lore = default_lore()
    avatars = {p.stem for p in (UI / "avatars").glob("*.webp")}
    walkers, rulers = defaultdict(list), {}
    for entity in lore.entities.values():
        entity_id, path = path_of(lore, entity.name, EVERYTHING)
        if entity.type == "aeon" and path:
            rulers[path] = entity.name
        elif entity.type == "character" and path and entity_id in avatars:
            walkers[path].append(entity)
    columns = []
    for path, light in PATHS:
        people = sorted(walkers[path], key=lambda e: (float(e.since), e.name))
        name = lore.find(f"path-{path}").name
        faces = "".join(f'<img src="avatars/{e.id}.webp" alt="{e.name}" title="{e.name}">' for e in people)
        columns.append(
            f'<section class="path" style="--light: {light}">'
            f'<div class="medal"><svg aria-hidden="true"><use href="#path-{path}"/></svg></div>'
            f'<h2>{name}</h2><p class="aeon">星神 · {rulers.get(path, "？")}</p>'
            f'<p class="count">{len(people)} 人</p><div class="people">{faces}</div></section>')
    page = (PAGE.replace("{STARS}", stars()).replace("{GLYPHS}", glyphs())
            .replace("{PEOPLE}", str(sum(len(walkers[p]) for p, _ in PATHS))).replace("{COLUMNS}", "".join(columns)))
    shoot(page, (1280, 500), OUT)


if __name__ == "__main__":
    main()
