"""Tray helper: waits in the notification area and opens the overlay when the game starts.

The overlay holds WebView2 and the OCR model (about 320 MB private); waiting all day for the game inside
it would cost that for nothing. This process imports neither. Every ``POLL`` seconds it looks at
the process list (the same read-only Toolhelp snapshot capture uses, no handle on the game) and
starts the overlay when the game appears, once per game start: if the player closes the orb while
playing, it stays closed. An overlay started this way closes itself after the game has exited
(``overlay --with-game``).

Starting with Windows is a value under HKCU ``...\\CurrentVersion\\Run`` (per user, no admin),
switched from the tray menu; the first start turns it on once. Windows only.
"""
from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from astral_agents import __version__
from astral_agents.env import PROJECT_ROOT, child_env, companion_database
from astral_agents.screen_owner import DEFAULT_GAME_PROCESS, running

POLL = 2.0
GAME_PROCESS_TTL = 10.0
OVERLAY_TITLE = "星铁如果说 · 悬浮助手"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "WhatIfStarRail"
MUTEX = "Local\\WhatIfStarRail.Tray"
OVERLAY_MUTEX = "Local\\WhatIfStarRail.Overlay"
SETTINGS = PROJECT_ROOT / "runs" / "tray.json"
ICON = PROJECT_ROOT / "app" / "assets" / "ui" / "icon.ico"
RELEASES = "https://api.github.com/repos/JaspinXu/WhatIfStarRail/releases/latest"
RELEASE_PAGE = "https://github.com/JaspinXu/WhatIfStarRail/releases/latest"
UPDATER = PROJECT_ROOT.parent / "update.cmd"  # written by install.ps1 beside uninstall.cmd
CHECK_EVERY = 24 * 3600


@dataclass
class Watch:
    """Decides when to open the overlay: on the game's start, not while it keeps running."""
    was_running: bool = False

    def step(self, game_running: bool, overlay_open: bool, popup: bool = True) -> bool:
        started = game_running and not self.was_running
        self.was_running = game_running
        return started and popup and not overlay_open


def load_settings(path: Path = SETTINGS) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_settings(settings: dict, path: Path = SETTINGS) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, ensure_ascii=False, indent=2), encoding="utf-8")


def version_key(text: str) -> tuple[int, ...]:
    """"v0.10.0" -> (0, 10, 0); anything unreadable sorts first."""
    try:
        return tuple(int(part) for part in text.strip().lstrip("vV").split("."))
    except ValueError:
        return ()


def newer(latest: str, current: str = __version__) -> bool:
    return bool(version_key(latest)) and version_key(latest) > version_key(current)


def latest_release(timeout=6.0) -> str:
    """The newest release tag on GitHub ("" when it cannot be reached). Reads public release
    information only; nothing about the player is sent."""
    import json as _json
    import urllib.request

    request = urllib.request.Request(RELEASES, headers={"Accept": "application/vnd.github+json",
                                                        "User-Agent": "WhatIfStarRail-tray"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return str(_json.load(response).get("tag_name", ""))
    except Exception:
        return ""


def windowless_python() -> str:
    """pythonw.exe beside the running interpreter: nothing this helper starts gets a console."""
    path = Path(sys.executable)
    quiet = path.with_name("pythonw.exe")
    return str(quiet) if quiet.is_file() else sys.executable


def command(*args: str) -> list[str]:
    return [windowless_python(), "-m", "astral_agents.cli", *args]


def _kernel32():
    import ctypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for name in ("CreateMutexW", "OpenMutexW"):
        getattr(kernel32, name).restype = ctypes.c_void_p
    kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
    return kernel32


def hold(name: str):
    """A named mutex that says "I am running". Windows drops it with the process, crash included."""
    return _kernel32().CreateMutexW(None, False, name) if sys.platform == "win32" else object()


def release(handle) -> None:
    if sys.platform == "win32" and handle:
        _kernel32().CloseHandle(handle)


def overlay_open() -> bool:
    """Whether an overlay process is alive. Not by window title: Explorer can keep a window of
    that name (a TabProxyWindow) long after the overlay closed."""
    if sys.platform != "win32":
        return False
    handle = _kernel32().OpenMutexW(0x00100000, False, OVERLAY_MUTEX)  # SYNCHRONIZE
    release(handle)
    return bool(handle)


# ------------------------------------------------------------------ starting with Windows

def autostart_enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_NAME)
        return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    if sys.platform != "win32":
        return
    import winreg

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if on:
            line = " ".join(f'"{part}"' if " " in part else part for part in command("tray"))
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, line)
        else:
            with contextlib.suppress(FileNotFoundError):
                winreg.DeleteValue(key, RUN_NAME)


def _first_instance(name=MUTEX):
    """A named mutex held for the process's life; None if another process already holds it."""
    if sys.platform != "win32":
        return object()
    import ctypes

    handle = _kernel32().CreateMutexW(None, False, name)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        release(handle)
        return None
    return handle


# ------------------------------------------------------------------ the tray itself

def _configured_games(database: Path, fallback: str) -> list[str]:
    """Read capture_profile.game_process directly from SQLite without importing heavy modules."""
    if not database.is_file():
        return [fallback]
    db = None
    try:
        db = sqlite3.connect(database, timeout=2)
        row = db.execute("SELECT value FROM companion_settings WHERE key='capture_profile'").fetchone()
        if row:
            profile = json.loads(row[0])
            raw = profile.get("game_process") if isinstance(profile, dict) else ""
            if isinstance(raw, str):
                names = [p.strip() for p in re.split(r"[,，、;；\n]+", raw) if p.strip()]
                if names:
                    return names
    except (sqlite3.Error, OSError, ValueError):
        pass
    finally:
        if db is not None:
            db.close()
    return [fallback]


def _written(database: Path):
    """When the database (or the write-ahead log beside it) last changed."""
    stamps = []
    for file in (database, database.with_name(database.name + "-wal")):
        try:
            found = file.stat()
            stamps.append((found.st_mtime_ns, found.st_size))
        except OSError:
            stamps.append(None)
    return stamps


class Tray:
    def __init__(self, game=DEFAULT_GAME_PROCESS, settings_path: Path = SETTINGS, database: Path | None = None):
        self.game = game
        self.settings_path = settings_path
        self.database = database
        self.settings = load_settings(settings_path)
        self.watch = Watch()
        self.child: subprocess.Popen | None = None
        self.stop = threading.Event()
        self.icon = None
        self._games_cache: tuple[float, list[str]] = (0.0, [game])
        self._games_seen = None  # the database as it was when they were read
        self._update_lock = threading.Lock()
        self._updating = False

    def _game_processes(self) -> list[str]:
        if self.game != DEFAULT_GAME_PROCESS and self.database is None:
            return [self.game]
        now = time.monotonic()
        cached_at, cached = self._games_cache
        if cached_at and now - cached_at < GAME_PROCESS_TTL:
            return cached
        db_path = self.database if self.database is not None else companion_database()
        # The tray sits there all day, and opening a WAL database writes two files each time.
        written = _written(db_path)
        if not cached_at or written != self._games_seen:
            cached, self._games_seen = _configured_games(db_path, self.game), written
        self._games_cache = (now, cached)
        return cached

    @property
    def popup(self) -> bool:
        return self.settings.get("popup", True)

    def overlay_up(self) -> bool:
        return (self.child is not None and self.child.poll() is None) or overlay_open()

    def open_overlay(self, with_game=False):
        if self.overlay_up():
            return
        args = ["overlay", "--with-game"] if with_game else ["overlay"]
        self.child = subprocess.Popen(command(*args), cwd=str(PROJECT_ROOT), env=child_env())

    @property
    def update(self) -> str:
        latest = self.settings.get("latest", "")
        return latest if newer(latest) else ""

    def check_update(self, now=None):
        """Once a day: remember the newest release and say so once per version."""
        now = time.time() if now is None else now
        if now - self.settings.get("checked_at", 0) < CHECK_EVERY:
            return
        latest = latest_release()
        with self._update_lock:
            self.settings["checked_at"] = now
            if latest:
                self.settings["latest"] = latest
            save_settings(self.settings, self.settings_path)
            should_notify = bool(self.update and self.settings.get("told") != self.update and self.icon is not None)
            if should_notify:
                self.settings["told"] = self.update
                save_settings(self.settings, self.settings_path)
        if should_notify:
            with contextlib.suppress(Exception):
                self.icon.notify(f"右键托盘图标，选「更新到 {self.update}」。故事和模型设置会保留。",
                                 f"星铁如果说有新版本 {self.update}")
            with contextlib.suppress(Exception):
                self.icon.update_menu()

    def _check_update_async(self, now=None):
        now = time.time() if now is None else now
        if now - self.settings.get("checked_at", 0) < CHECK_EVERY:
            return False
        with self._update_lock:
            if self._updating:
                return False
            self._updating = True

        def run():
            try:
                self.check_update(now=now)
            finally:
                with self._update_lock:
                    self._updating = False

        threading.Thread(target=run, name="tray-update", daemon=True).start()
        return True

    def run_update(self, *_):
        if UPDATER.is_file():  # a console window the player can watch; it closes this tray first
            subprocess.Popen(["cmd.exe", "/c", "start", "", str(UPDATER)], cwd=str(UPDATER.parent))
        else:
            import webbrowser

            webbrowser.open(RELEASE_PAGE)

    def tick(self):
        if self.watch.step(running(self._game_processes()), self.overlay_up(), self.popup):
            self.open_overlay(with_game=True)
        title = "星铁如果说 · 游戏运行中" if self.watch.was_running else "星铁如果说 · 等游戏启动"
        if self.icon is not None and self.icon.title != title:  # only when it changes: no tray churn
            self.icon.title = title

    def loop(self, icon):
        icon.visible = True
        if not self.settings.get("welcomed"):
            self.settings["welcomed"] = True
            save_settings(self.settings, self.settings_path)
            with contextlib.suppress(Exception):  # a notification is a nicety
                icon.notify("游戏一启动，悬浮助手就会出现在屏幕左边。右键托盘图标可以打开工作室、关掉自动出现。", "星铁如果说在这里待命")
        while not self.stop.is_set():
            self.tick()
            self._check_update_async()
            self.stop.wait(POLL)

    def toggle_popup(self, *_):
        self.settings["popup"] = not self.popup
        save_settings(self.settings, self.settings_path)

    def toggle_autostart(self, *_):
        try:
            set_autostart(not autostart_enabled())
        except OSError as exc:
            if sys.stderr:
                print(f"toggle_autostart failed: {type(exc).__name__}: {exc}", file=sys.stderr)

    def open_studio(self, *_):
        subprocess.Popen(command("ui", "--background"), cwd=str(PROJECT_ROOT), env=child_env())

    def quit(self, icon, *_):
        self.stop.set()
        icon.stop()

    def menu(self, pystray):
        item = pystray.MenuItem
        return pystray.Menu(
            item(f"星铁如果说 v{__version__}", None, enabled=False),
            item(lambda _: f"更新到 {self.update}", self.run_update, visible=lambda _: bool(self.update)),
            item("打开悬浮助手", lambda *_: self.open_overlay(), default=True),
            item("打开工作室", self.open_studio),
            pystray.Menu.SEPARATOR,
            item("游戏启动时自动出现", self.toggle_popup, checked=lambda _: self.popup),
            item("开机后在后台待命", self.toggle_autostart, checked=lambda _: autostart_enabled()),
            pystray.Menu.SEPARATOR,
            item("退出（暂时不再弹出）", self.quit),
        )

    def run(self, open_now=False):
        import pystray
        from PIL import Image, ImageDraw

        if "autostart" not in self.settings:  # on once by default; the menu is the switch after that
            self.settings["autostart"] = True
            save_settings(self.settings, self.settings_path)
            with contextlib.suppress(OSError):
                set_autostart(True)
        if ICON.is_file():
            image = Image.open(ICON)
            image.size = (32, 32)  # drawn for the tray's 16-24 px; the 256 px picture shrinks to mud
        else:  # pragma: no cover - a source checkout without app/ assets
            image = Image.new("RGBA", (64, 64))
            ImageDraw.Draw(image).ellipse((4, 4, 60, 60), fill="#7b5cff")
        self.icon = pystray.Icon("WhatIfStarRail", image, "星铁如果说 · 等游戏启动", self.menu(pystray))
        if open_now:
            self.open_overlay()
        self.icon.run(self.loop)


def main(open_now=False):
    """Run the tray, or, if one is already running, just open the overlay when asked to."""
    holder = _first_instance()
    if holder is None:
        if open_now and not overlay_open():
            subprocess.Popen(command("overlay"), cwd=str(PROJECT_ROOT), env=child_env())
        return
    try:
        Tray().run(open_now=open_now)
    finally:
        release(holder)
