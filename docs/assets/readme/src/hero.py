"""Render docs/assets/readme/hero.webp and hero-live.webp: the key art with the title logo over
its open left side, as a still and as a five-second loop.

Both pieces are drawn for this project (credits in app/assets/README.md):
app/assets/art/keyart.webp is the key art, app/assets/ui/logo.webp the title lettering. The
studio and the simulation page use the key art directly. Re-run after changing either:

    python docs/assets/readme/src/hero.py            # both
    python docs/assets/readme/src/hero.py sheet.png  # also a contact sheet of the loop, to look at

The loop is computed from the still, not generated, so her face stays as drawn and the last frame
meets the first. It tells what the project does: light runs up the one track the story took,
reaches the fork, and splits into every colour of "if". Everything else only breathes: pieces of
the picture are pushed a few pixels by a smooth displacement field (no cut-outs, so there are no
holes behind them). Positions below are in the key art's own pixels (2560 x 1097).
"""
import sys

import cv2
import numpy as np
from PIL import Image, ImageFilter
from render import ROOT

KEYART = ROOT / "app" / "assets" / "art" / "keyart.webp"
LOGO = ROOT / "app" / "assets" / "ui" / "logo.webp"
OUT = ROOT / "docs" / "assets" / "readme" / "hero.webp"
LIVE = ROOT / "docs" / "assets" / "readme" / "hero-live.webp"
LOGO_WIDTH, LOGO_LEFT, LOGO_MIDDLE = .44, .035, .52  # of the key art's width / height

LIVE_WIDTH, FRAMES, FRAME_MS, QUALITY = 1280, 48, 100, 58  # about 2 MB: it is the first thing the README loads
FORK = .36  # when the light reaches the fork, as a share of the loop
MAIN = [(2040, 1130), (1900, 1035), (1750, 930), (1560, 800), (1400, 690), (1250, 590), (1150, 510)]
BRANCHES = [
    [(1110, 480), (1030, 420), (900, 355), (760, 310), (600, 275), (430, 245), (310, 180), (230, 90), (200, 0)],
    [(1090, 455), (1000, 375), (910, 300), (850, 220), (810, 140), (740, 60), (640, 0)],
    [(1130, 500), (1060, 440), (950, 410), (800, 395), (600, 410), (400, 440), (200, 445), (60, 400), (0, 350)],
    [(1150, 480), (1120, 410), (1100, 340), (1130, 270), (1230, 190), (1270, 110), (1240, 60), (1130, 0)],
    [(1100, 550), (1000, 610), (850, 690), (700, 760), (550, 820), (350, 880), (150, 880), (0, 850)],
    [(1130, 560), (1040, 620), (900, 710), (780, 800), (650, 900), (500, 990), (300, 1060), (60, 1080)],
]
# What stands in front of the main track and must not light up with it.
IN_FRONT = [[(1205, 695), (1420, 585), (1510, 735), (1335, 905)],
            [(1700, 680), (1960, 680), (2000, 1097), (1830, 1097), (1790, 860)]]
# (outline, soft edge, sideways, up-down, phase): the snapshots, the crystals, and March 7th herself.
FLOAT = [
    ([(1208, 210), (1375, 95), (1455, 240), (1335, 365)], 45, 5, 9, .10),
    ([(1205, 695), (1420, 585), (1510, 735), (1335, 905)], 45, -5, 8, .45),
    ([(2200, 103), (2380, 110), (2315, 335), (2110, 285)], 60, 6, 9, .70),
    ([(2180, 660), (2503, 675), (2365, 985), (2055, 830)], 60, -6, 10, .25),
    ([(1405, 1040), (1520, 965), (1650, 990), (1560, 1060)], 40, 8, 6, .60),
    ([(2340, 380), (2400, 325), (2440, 330), (2380, 385)], 40, -5, 8, .90),
    ([(2010, 850), (2035, 850), (2050, 900), (2035, 945)], 40, 4, 9, .35),
    ([(1470, 170), (1880, 100), (2090, 270), (2110, 480), (1980, 700), (1960, 1075), (1850, 1060),
      (1720, 800), (1600, 620), (1480, 420)], 90, 2, 7, 0),
]
# (centre, reach, sideways, up-down, phase): hair tips, ribbons and hem trail a little behind her.
SWAY = [((1745, 240), 75, 9, 3, .15), ((2010, 215), 70, 8, 3, .30), ((1495, 490), 80, 6, 11, .20),
        ((1530, 430), 60, 5, 9, .35), ((2125, 365), 60, 7, 6, .40), ((1640, 590), 80, 6, 4, .25),
        ((1950, 610), 70, 6, 4, .45), ((1845, 1010), 45, 5, 3, .50)]
GLINTS = [(440, 150, 1), (160, 335, 1), (1480, 110, 2), (1395, 393, 2.2), (1290, 485, 1.2), (1530, 800, 2),
          (690, 950, 1.8), (620, 882, 1), (2125, 75, 1.4), (2160, 490, 1.4), (2480, 590, 1.6), (2110, 985, 2.4),
          (2270, 398, .9), (370, 883, .9), (828, 183, 1)]
PHONE = (1562, 285)
DOTS = [(1544, 277), (1561, 273), (1578, 269)]


def compose():
    art = Image.open(KEYART).convert("RGBA")
    logo = Image.open(LOGO).convert("RGBA")
    width = round(art.width * LOGO_WIDTH)
    logo = logo.resize((width, round(width * logo.height / logo.width)), Image.LANCZOS)
    at = (round(art.width * LOGO_LEFT), round(art.height * LOGO_MIDDLE - logo.height / 2))
    # A soft dark halo the shape of the lettering keeps it readable over the bright rails.
    shade = Image.new("RGBA", logo.size, (8, 10, 32, 0))
    shade.putalpha(logo.getchannel("A").point(lambda v: 150 if v > 20 else 0))
    title = Image.new("RGBA", art.size, (8, 10, 32, 0))
    title.alpha_composite(shade, at)
    title = title.filter(ImageFilter.GaussianBlur(art.width / 55))
    title.alpha_composite(logo, at)
    letters = Image.new("L", art.size, 0)
    letters.paste(logo.getchannel("A"), at)
    return art, title, letters


def _smooth(x):
    x = np.clip(x, 0, 1)
    return x * x * (3 - 2 * x)


def _along(points, xx, yy, width):
    """For every pixel: how far along the track it is (0..1) and how close to its middle (0..1)."""
    p = np.array(points, float)
    t = np.linspace(0, len(p) - 1, 240)
    # Catmull-Rom through the points, so the light follows the curve instead of its corners
    i = np.minimum(t.astype(int), len(p) - 2)
    f = (t - i)[:, None]
    a, b, c, d = p[np.maximum(i - 1, 0)], p[i], p[i + 1], p[np.minimum(i + 2, len(p) - 1)]
    line = .5 * (2 * b + (c - a) * f + (2 * a - 5 * b + 4 * c - d) * f**2 + (3 * b - a - 3 * c + d) * f**3)
    length = np.r_[0, np.cumsum(np.hypot(*np.diff(line, axis=0).T))]
    far, near = np.full(xx.shape, 1e9, "float32"), np.zeros(xx.shape, "float32")
    for (x, y), s in zip(line, length / length[-1], strict=True):
        dist = (xx - x) ** 2 + (yy - y) ** 2
        closer = dist < far
        far[closer], near[closer] = dist[closer], s
    return near, np.exp(-far / (2 * width**2))


def _region(points, soft, shape, k):
    mask = np.ones(shape, "uint8")
    cv2.fillPoly(mask, [np.round(np.array(points) * k).astype("int32")], 0)
    return _smooth(1 - cv2.distanceTransform(mask, cv2.DIST_L2, 5) / (soft * k))


def frames():
    art, title, letters = compose()
    k = LIVE_WIDTH / art.width
    size = (LIVE_WIDTH, round(art.height * k))
    small = lambda im: np.asarray(im.resize(size, Image.LANCZOS)).astype("float32")  # noqa: E731
    base, title, letters = small(art.convert("RGB")), small(title), small(letters) / 255
    shape = base.shape[:2]
    y, x = np.mgrid[0:shape[0], 0:shape[1]].astype("float32")
    xx, yy = x / k, y / k

    front = np.max([_region(p, 14, shape, k) for p in IN_FRONT], axis=0)
    tracks = [(*_along(MAIN, xx, yy, 75), 0, FORK)] + [(*_along(b, xx, yy, 38), FORK, .56) for b in BRANCHES]
    tracks = [(start + s * span, w * (1 - front) * .55 if start == 0 else w) for s, w, start, span in tracks]
    moves = [(_region(p, soft, shape, k), ax, ay, ph) for p, soft, ax, ay, ph in FLOAT]
    moves += [(np.exp(-((xx - cx) ** 2 + (yy - cy) ** 2) / (2 * (r * .6) ** 2)), ax, ay, ph)
              for (cx, cy), r, ax, ay, ph in SWAY]
    glints = []
    for i, (cx, cy, big) in enumerate(GLINTS):
        dx, dy = np.abs(xx - cx) / big, np.abs(yy - cy) / big
        star = np.exp(-(dx + dy * 9) / 12) + np.exp(-(dy + dx * 9) / 12) + np.exp(-(dx**2 + dy**2) / 90)
        glints.append((star, (i * .381966) % 1, 1 + i % 2))
    phone = np.exp(-((xx - PHONE[0]) ** 2 + (yy - PHONE[1]) ** 2) / (2 * 120**2))
    dots = [np.clip(7.5 - np.hypot(xx - cx, yy - cy), 0, 1) for cx, cy in DOTS]
    sheen_at = (xx + yy * .45) / art.width

    for n in range(FRAMES):
        t = n / FRAMES
        wave = lambda ph, turns=1: np.sin(2 * np.pi * (turns * t + ph))  # noqa: E731, B023
        gain = np.zeros(shape, "float32")
        for when, w in tracks:
            behind = (t - when) % 1  # the light has a sharp head and a long tail
            gain = np.maximum(gain, w * (np.exp(-behind / .09) + np.exp(-(1 - behind) / .012)))
        out = base * (1 + 1.25 * gain[..., None]) + 26 * gain[..., None]
        out *= 1 + .10 * (phone * (.5 + .5 * wave(0, 2)))[..., None]
        for star, ph, turns in glints:
            out += (star * 150 * max(0, wave(ph, turns)) ** 3)[..., None] * np.array([1, .95, .82], "float32")
        for i, dot in enumerate(dots):
            on = (dot * max(0, wave(-i * .06, 3)) ** 2)[..., None]
            out = out * (1 - on) + np.array([70, 160, 235], "float32") * on
        mx = sum(w * ax * wave(ph + .25) for w, ax, ay, ph in moves) * k
        my = sum(w * ay * wave(ph) for w, ax, ay, ph in moves) * k
        out = cv2.remap(out, x - mx.astype("float32"), y - my.astype("float32"), cv2.INTER_CUBIC,
                        borderMode=cv2.BORDER_REPLICATE)
        cover = title[..., 3:] / 255
        sweep = np.exp(-((sheen_at - (t - FORK) * 1.6) / .022) ** 2) * letters  # the title catches the light
        out = out * (1 - cover) + (title[..., :3] + 110 * sweep[..., None]) * cover
        yield Image.fromarray(np.clip(out, 0, 255).astype("uint8"))


def main():
    art, title, _ = compose()
    art.alpha_composite(title)
    art.convert("RGB").save(OUT, "WEBP", quality=86, method=6)
    print(OUT.relative_to(ROOT), art.size)
    loop = list(frames())
    loop[0].save(LIVE, "WEBP", save_all=True, append_images=loop[1:], duration=FRAME_MS, loop=0,
                 quality=QUALITY, method=6)
    print(LIVE.relative_to(ROOT), loop[0].size, f"{LIVE.stat().st_size / 1e6:.2f} MB")
    if len(sys.argv) > 1:
        w, h = loop[0].size
        sheet = Image.new("RGB", (w, h * 3))
        for i in range(6):
            sheet.paste(loop[i * FRAMES // 6].resize((w // 2, h // 2)), (i % 2 * w // 2, i // 2 * h // 2))
        sheet.crop((0, 0, w, h // 2 * 3)).save(sys.argv[1])


if __name__ == "__main__":
    main()
