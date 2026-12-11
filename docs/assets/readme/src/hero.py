"""Render docs/assets/readme/hero.webp, a key visual of featured characters with the title logo,
and app/assets/ui/studio-banner.webp, the same slices without it for the studio's banner.

Each slice is an official splash art from the character pages (``render.poster``, cached
under the Git-ignored runs/posters; nothing official is committed for this figure). The
logo is app/assets/ui/logo.webp, drawn for this project. Re-run after changing either:

    python docs/assets/readme/src/hero.py
"""
import math
import random

from render import ROOT, poster, shoot

LOGO = ROOT / "app" / "assets" / "ui" / "logo.webp"
OUT = ROOT / "docs" / "assets" / "readme" / "hero.webp"
BANNER = ROOT / "app" / "assets" / "ui" / "studio-banner.webp"
W, H, SKEW, GAP = 1280, 640, 70, 2
FACE_Y = 150  # where each face sits in its slice
BANNER_H, BANNER_FACE_Y = 360, 120
# (name, face x, face y in the 1683×1441 splash art, scale): faces line up across the slices.
CAST = [
    ("三月七", 650, 500, .52),
    ("景元", 930, 500, .62),
    ("卡芙卡", 930, 500, .58),
    ("流萤", 880, 560, .55),
    ("白厄", 850, 465, .55),
    ("黄泉", 870, 330, .58),
    ("昔涟", 850, 320, .52),
    ("爻光", 900, 470, .55),
]

PAGE = """<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><style>
html, body { margin: 0; width: {W}px; height: {H}px; overflow: hidden; background: #070a18; }
body.banner .floor, body.banner .stars { display: none; }
body { position: relative; font-family: "Noto Serif SC", "Source Han Serif SC", "SimSun", serif; }
.slice { position: absolute; inset: 0; overflow: hidden; }
.slice img { position: absolute; }
.slice::after { content: ""; position: absolute; inset: 0;  /* each slice darkens a little toward its edges */
  background: linear-gradient(90deg, rgba(7, 10, 24, .3), rgba(7, 10, 24, 0) 30%, rgba(7, 10, 24, 0) 70%, rgba(7, 10, 24, .3)); }
.seam { position: absolute; top: 0; width: 1px; height: {H}px; transform-origin: top left;
  background: linear-gradient(180deg, rgba(255, 236, 196, .85), rgba(255, 236, 196, .12) 60%, rgba(255, 236, 196, 0)); }
.floor { position: absolute; inset: 0;
  background: linear-gradient(180deg, rgba(7, 10, 24, 0) 0, rgba(7, 10, 24, 0) 40%, rgba(7, 10, 24, .8) 64%, #070a18 86%); }
.stars { position: absolute; inset: 0; background-image: {STARS}; }
.logo { position: absolute; left: 50%; top: 338px; width: 572px; transform: translateX(-50%); mix-blend-mode: screen; }
.title { position: absolute; left: 0; right: 0; top: 420px; text-align: center; color: #f4e7c8;
  font-size: 76px; font-weight: 900; letter-spacing: .12em; text-shadow: 0 0 24px rgba(255, 214, 150, .45); }
</style></head><body>
{SLICES}
<div class="floor"></div>
<div class="stars"></div>
{TITLE}
</body></html>"""


def stars(count=90, seed=7) -> str:
    """A faint star field over the dark floor, as a data-URI SVG."""
    rng = random.Random(seed)
    dots = "".join(
        f'<circle cx="{rng.uniform(0, W):.0f}" cy="{rng.uniform(H * .55, H):.0f}" r="{rng.choice((.6, .8, 1.1, 1.5))}" '
        f'fill="white" opacity="{rng.uniform(.25, .8):.2f}"/>' for _ in range(count))
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}">{dots}</svg>'
    return "url(\"data:image/svg+xml," + svg.replace("#", "%23").replace('"', "'") + "\")"


def slices(H=H, FACE_Y=FACE_Y) -> tuple[str, list]:  # noqa: N803 (the page's own constants)
    """Slanted slices, one person each, faces on one line; a hairline of light on every seam."""
    step = (W + SKEW) / len(CAST)
    lean = math.degrees(math.atan(SKEW / H))
    parts, files = [], []
    for i, (name, fx, fy, scale) in enumerate(CAST):
        art = poster(name)
        files.append(art)
        left, right = i * step, (i + 1) * step
        polygon = f"{left + GAP}px 0, {right - GAP}px 0, {right - SKEW - GAP}px {H}px, {left - SKEW + GAP}px {H}px"
        centre = left + step / 2 - SKEW * FACE_Y / H  # the slice's middle at the height of the faces
        x, y = centre - fx * scale, FACE_Y - fy * scale
        parts.append(f'<div class="slice" style="clip-path: polygon({polygon})">'
                     f'<img src="{art.name}" style="left:{x:.0f}px; top:{y:.0f}px; width:{1683 * scale:.0f}px"></div>')
        if i:
            parts.append(f'<div class="seam" style="left:{left:.0f}px; transform: skewX({-lean:.2f}deg)"></div>')
    return "\n".join(parts), files


def main():
    html_slices, files = slices()
    if LOGO.is_file():
        files.append(LOGO)
        title = f'<img class="logo" src="{LOGO.name}">'
    else:
        title = '<div class="title">星铁如果说</div>'
    page = (PAGE.replace("{W}", str(W)).replace("{H}", str(H)).replace("{STARS}", stars())
            .replace("{SLICES}", html_slices).replace("{TITLE}", title))
    shoot(page, (W, H), OUT, files=files, quality=86)
    # The studio's banner: the same people, shorter, no logo (the page sets its own title).
    html_slices, files = slices(BANNER_H, BANNER_FACE_Y)
    page = (PAGE.replace("{W}", str(W)).replace("{H}", str(BANNER_H)).replace("{STARS}", "none")
            .replace("{SLICES}", html_slices).replace("{TITLE}", "").replace("<body>", '<body class="banner">'))
    shoot(page, (W, BANNER_H), BANNER, files=files, scale=1.5, quality=80)


if __name__ == "__main__":
    main()
