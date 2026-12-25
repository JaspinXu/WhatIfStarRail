"""Put the website together: site/, plus the panel's own page and the pictures it shows.

    python scripts/website.py _site                            what GitHub Pages serves (.github/workflows/pages.yml)
    python scripts/website.py _site --font NotoSerifSC-VF.ttf  after changing words set in the serif; needs fonttools and brotli

The panel on the first screen is the program's page itself, with the example scene (sample.js) in it.
"""
import argparse
import re
import shutil
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
UI = ROOT / "src" / "astral_agents" / "overlay_ui"
PICTURES = {"overlay.webp": ROOT / "docs/assets/readme/overlay.webp", "icon.ico": ROOT / "app/assets/ui/icon.ico"}
SERIF = SITE / "serif.txt"  # the characters serif.woff2 can draw


def build(out: Path):
    """Write the whole site into ``out``, which has to be a new or an empty folder."""
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty.")
    shutil.copytree(SITE, out, ignore=shutil.ignore_patterns(SERIF.name), dirs_exist_ok=True)
    for name, source in PICTURES.items():
        shutil.copy(source, out / "img" / name)
    sample = (UI / "sample.js").read_text(encoding="utf-8")
    faces = set(re.findall(r'"((?:avatars|art)/[^"]+\.webp)"', sample))
    pages = ["index.html", "style.css", "app.js", "sample.js", "sample_api.js"]
    for name in [*pages, *(p.name for p in UI.glob("*.webp")), *sorted(faces)]:
        target = out / "panel" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(UI / name, target)


class Serif(HTMLParser):
    """The text site.css sets in the serif: headings, the question under the title, the branches' stories."""

    def __init__(self):
        super().__init__()
        self.text, self.open = "0123456789", []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag not in ("img", "meta", "link", "path", "stop", "wbr"):
            inside = bool(self.open) and self.open[-1][1]
            branch = tag == "li" and str(attrs.get("data-from")).count("-") == 1
            self.open.append((tag, inside or branch or tag in ("h2", "h3") or attrs.get("class") == "ask"))

    def handle_endtag(self, tag):
        while self.open and self.open.pop()[0] != tag:
            pass

    def handle_data(self, data):
        if self.open and self.open[-1][1]:
            self.text += data


def serif_text() -> set[str]:
    parser = Serif()
    parser.feed((SITE / "index.html").read_text(encoding="utf-8"))
    return {c for c in parser.text if not c.isspace()}


def cut_font(source: Path):
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib import instancer

    font = instancer.instantiateVariableFont(TTFont(source), {"wght": (400, 700)})
    options = subset.Options(flavor="woff2", layout_features=["kern", "locl", "palt"], name_IDs=[0, 1, 2, 13, 14])
    cutter = subset.Subsetter(options)
    characters = serif_text()
    cutter.populate(text="".join(characters))
    cutter.subset(font)
    font.flavor = "woff2"
    font.save(SITE / "serif.woff2")
    SERIF.write_text("".join(sorted(characters)) + "\n", encoding="utf-8")
    print(f"serif.woff2: {len(characters)} characters, {(SITE / 'serif.woff2').stat().st_size // 1024} KB")


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument("out", type=Path)
    args.add_argument("--font", type=Path, help="cut serif.woff2 again from this Noto Serif SC first")
    options = args.parse_args()
    if options.font:
        cut_font(options.font)
    build(options.out)
