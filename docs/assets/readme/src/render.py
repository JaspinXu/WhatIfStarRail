"""Shared helpers for the README figures: the product's own avatars and path glyphs, and a
headless Edge (or Chrome) screenshot of a small local page."""
import http.server
import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

from PIL import Image

from astral_agents.lore import default_lore

ROOT = Path(__file__).resolve().parents[4]
UI = ROOT / "src" / "astral_agents" / "overlay_ui"
BROWSERS = [Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe"]


def glyphs() -> str:
    """The overlay's path glyph sprite, so the figures draw exactly what the product shows."""
    page = (UI / "index.html").read_text(encoding="utf-8")
    return re.search(r'<svg class="glyphs".*?</svg>', page, re.S).group(0)


def avatar(name: str) -> str:
    """Relative URL of a person's avatar in the figure's site folder (see ``shoot``)."""
    entity = default_lore().find(name)
    if not entity or not (UI / "avatars" / f"{entity.id}.webp").is_file():
        raise SystemExit(f"No avatar for {name}: run scripts/avatars.py or pick someone else.")
    return f"avatars/{entity.id}.webp"


def screenshots(site: Path, pages: list[str], size: tuple[int, int], *, scale=2) -> list[Image.Image]:
    """The pages of the folder ``site`` at ``size`` CSS pixels, served over HTTP."""
    browser = next((b for b in BROWSERS if b.is_file()), None)
    if not browser:
        raise SystemExit("Needs Microsoft Edge or Google Chrome.")

    def handler(*args):
        return http.server.SimpleHTTPRequestHandler(*args, directory=str(site))

    http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    shots = []
    try:
        for page in pages:
            for _ in range(3):
                with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
                    png = Path(tmp) / "shot.png"
                    subprocess.run([str(browser), "--headless=new", f"--user-data-dir={Path(tmp) / 'profile'}",
                                    "--hide-scrollbars", f"--force-device-scale-factor={scale}",
                                    f"--window-size={size[0]},{size[1]}", "--virtual-time-budget=5000",
                                    f"--screenshot={png}", f"http://127.0.0.1:{server.server_port}/{page}"],
                                   check=True, capture_output=True, timeout=120)
                    shot = Image.open(png).convert("RGB")
                # Headless Edge now and then takes the picture before the lower part is painted and
                # leaves it black (simulation.webp went out like that on 2026-12-24).
                if shot.crop((0, shot.height - 8, *shot.size)).getextrema() != ((0, 0),) * 3:
                    break
            else:
                raise SystemExit(f"{page}: the bottom of the screenshot stayed black, three times.")
            shots.append(shot)
    finally:
        server.shutdown()
    return shots


def shoot(html: str, size: tuple[int, int], out: Path, *, files=(), scale=2, quality=88):
    """Render ``html`` at ``size`` CSS pixels (× ``scale``) and save it as WebP at ``out``.

    The page is served from a temporary folder holding the avatars and ``files``.
    """
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        site = Path(tmp) / "site"
        shutil.copytree(UI / "avatars", site / "avatars")
        for file in files:
            shutil.copy(file, site / Path(file).name)
        (site / "page.html").write_text(html, encoding="utf-8")
        shot, = screenshots(site, ["page.html"], size, scale=scale)
    shot.save(out, "WEBP", quality=quality, method=6)
    print(f"{out.relative_to(ROOT)}  {shot.size}")
