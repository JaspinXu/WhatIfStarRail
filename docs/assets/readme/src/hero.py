"""Render docs/assets/readme/hero.webp: the key art with the title logo over its open left side.

Both pieces are drawn for this project (credits in app/assets/README.md):
app/assets/art/keyart.webp is the key art, app/assets/ui/logo.webp the title lettering. The
studio and the simulation page use the key art directly. Re-run after changing either:

    python docs/assets/readme/src/hero.py
"""
from PIL import Image, ImageFilter
from render import ROOT

KEYART = ROOT / "app" / "assets" / "art" / "keyart.webp"
LOGO = ROOT / "app" / "assets" / "ui" / "logo.webp"
OUT = ROOT / "docs" / "assets" / "readme" / "hero.webp"
LOGO_WIDTH, LOGO_LEFT, LOGO_MIDDLE = .44, .035, .52  # of the key art's width / height


def main():
    art = Image.open(KEYART).convert("RGBA")
    logo = Image.open(LOGO).convert("RGBA")
    width = round(art.width * LOGO_WIDTH)
    logo = logo.resize((width, round(width * logo.height / logo.width)), Image.LANCZOS)
    at = (round(art.width * LOGO_LEFT), round(art.height * LOGO_MIDDLE - logo.height / 2))
    # A soft dark halo the shape of the lettering keeps it readable over the bright rails.
    shade = Image.new("RGBA", logo.size, (8, 10, 32, 0))
    shade.putalpha(logo.getchannel("A").point(lambda v: 150 if v > 20 else 0))
    halo = Image.new("RGBA", art.size, (0, 0, 0, 0))
    halo.alpha_composite(shade, at)
    art.alpha_composite(halo.filter(ImageFilter.GaussianBlur(art.width / 55)))
    art.alpha_composite(logo, at)
    art.convert("RGB").save(OUT, "WEBP", quality=86, method=6)
    print(OUT.relative_to(ROOT), art.size)


if __name__ == "__main__":
    main()
