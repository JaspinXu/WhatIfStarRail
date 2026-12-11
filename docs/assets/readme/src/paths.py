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
PATHS = [("destruction", "#ff4d5e"), ("the-hunt", "#19b8e6"), ("erudition", "#5b7cff"),
         ("harmony", "#ff5fb8"), ("nihility", "#8b5cf6"), ("preservation", "#ffa41b"),
         ("abundance", "#2fc874"), ("remembrance", "#a77bff"), ("elation", "#ff6a3d")]

PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
html, body { margin: 0; width: 1280px; height: 520px; overflow: hidden; }
body { font-family: "HarmonyOS Sans SC", "MiSans", "Microsoft YaHei UI", sans-serif; color: #1b1d3a;
  background: radial-gradient(700px 320px at 88% -40px, rgba(255, 61, 139, .12), transparent 70%),
              radial-gradient(700px 320px at 12% -40px, rgba(0, 180, 239, .12), transparent 70%), #f5f4fa; }
header { position: absolute; left: 48px; right: 48px; top: 36px; display: flex; align-items: baseline; gap: 22px; }
h1 { margin: 0; font-size: 38px; font-weight: 900; line-height: 1.1; letter-spacing: .02em;
  background: linear-gradient(100deg, #ffad14 0%, #ff3d8b 36%, #7b5cff 68%, #00b4ef 100%);
  -webkit-background-clip: text; background-clip: text; color: transparent; }
header p { margin: 0; font-size: 15px; color: #474c70; }
header p b { color: #1b1d3a; font-weight: 800; }
.map { position: absolute; left: 40px; right: 40px; top: 112px; bottom: 36px; display: grid; grid-template-columns: repeat(9, 1fr); gap: 10px; }
/* each path a white card, washed at the top with the light of its Aeon's sign */
.path { display: flex; flex-direction: column; align-items: center; padding: 18px 4px 14px; border-radius: 20px;
  background: linear-gradient(180deg, color-mix(in srgb, var(--light) 22%, #fff) 0, #fff 130px);
  box-shadow: 0 1px 2px rgba(27, 29, 58, .05), 0 10px 26px rgba(27, 29, 58, .06); }
.medal { width: 52px; height: 52px; border-radius: 50%; display: grid; place-items: center; color: #fff;
  background: var(--light); box-shadow: 0 0 0 4px #fff, 0 6px 16px color-mix(in srgb, var(--light) 55%, transparent); }
.medal svg { width: 30px; height: 30px; fill: none; stroke: currentColor; stroke-width: 1.8; stroke-linecap: round; stroke-linejoin: round; }
.path h2 { margin: 14px 0 0; font-size: 20px; font-weight: 900; line-height: 1; letter-spacing: .08em; }
.aeon { margin: 7px 0 0; font-size: 12px; color: #868aa8; }
.count { margin: 3px 0 12px; font-size: 12px; font-weight: 800; color: #474c70; }
.people { display: grid; grid-template-columns: repeat(3, 34px); gap: 6px; }
.people img { width: 34px; height: 34px; border-radius: 50%; background: #efeef8; box-shadow: 0 0 0 2px #fff, 0 2px 6px rgba(27, 29, 58, .12); }
</style></head><body>
{GLYPHS}
<header><h1>命途星图</h1><p>设定库里有官方头像的 <b>{PEOPLE} 位人物</b>，按各自行于的命途排列。每一位都可以在你看过的剧情里被问一个「如果」。</p></header>
<div class="map">{COLUMNS}</div>
</body></html>"""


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
    page = (PAGE.replace("{GLYPHS}", glyphs())
            .replace("{PEOPLE}", str(sum(len(walkers[p]) for p, _ in PATHS))).replace("{COLUMNS}", "".join(columns)))
    shoot(page, (1280, 520), OUT)


if __name__ == "__main__":
    main()
