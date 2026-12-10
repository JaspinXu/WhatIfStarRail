"""悬浮助手 · the floating in-game assistant, the product's main surface.

An always-on-top orb opens a side panel for talking with the characters of the
current scene without leaving the game. pywebview hosts the panel in a WebView2
window that is frameless and excluded from screen capture (WDA_EXCLUDEFROMCAPTURE),
so it can sit over the subtitles without blocking or polluting OCR. The window runs
the capture worker itself and shares the story database with the studio page.

Everything the page can call lives on ``OverlayApi``; it has no GUI dependency, so
tests drive it directly with a recording ``emit`` instead of a window.
"""
from __future__ import annotations

import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from uuid import uuid4

from astral_agents.capture_service import CaptureService
from astral_agents.companion import (
    CONTEXT_NODES,
    StoryStore,
    clean_reply,
    configured_model,
    context_window,
    describe_error,
    model_ready,
    parse_speaker,
    seed_default_cards,
    split_cast,
    split_title,
    stream_generate,
    tidy,
)
from astral_agents.companion_models import CaptureProfile
from astral_agents.lore import glossary

ORB = 58
PANEL = (392, 640)
MARGIN = 12
HOTKEY = "Ctrl+Shift+X"
STUDIO_PORT = 8501
UI_DIR = Path(__file__).with_name("overlay_ui")
PLAYER = {"开拓者", "星", "穹", "玩家"}
STREAM_FLUSH = 0.05  # seconds; batch tokens so the page is not flooded with tiny updates
_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{6,40}")


class OverlayApi:
    """Methods the panel's JavaScript calls through ``pywebview.api``.

    Every attribute is private: pywebview exposes public attributes to the page too.
    """

    def __init__(self, database, service=None, emit=None):
        self._database = Path(database)
        self._store = StoryStore(self._database)
        seed_default_cards(self._store)
        self._service = service or CaptureService(self._database, owner="悬浮助手")
        self._emit_hook = emit
        self._window = None
        self._expanded = False
        self._previous_foreground = None
        self._outside = None  # last foreground window that was not ours (the game, usually)
        self._own = None
        self._lineage = (None, [])  # (node id, root-to-node path); a node's lineage never changes
        self._drag_origin = None
        self._screen = (1920, 1080)
        self._busy = threading.Lock()
        self._terms = {}  # (node id, progress setting) -> glossary of the node on screen

    # ------------------------------------------------------------------ state

    def snapshot(self, node_id=None, brief=False):
        """Everything the panel renders, polled about once a second.

        ``brief`` (the orb is collapsed) skips the scene: the orb only shows capture state.
        """
        self._note_foreground()
        latest = self._store.latest("capture")
        node = self._find(node_id) or latest
        status = self._service.status()
        running = self._service.running
        live = model_ready(self._store)
        return {
            "capture": {
                "running": running,
                "state": status["state"] if running else "stopped",
                "saved": status["saved"], "reads": status.get("reads", 0),
                "latency": status["latency_ms"], "blocker": status["blocker"], "error": status["error"],
                "elsewhere": "" if running else self._service.remote_owner(),
                "configured": self._store.setting("capture_profile") is not None,
            },
            "live": live,
            "model": configured_model(self._store) if live else "",
            "latest": latest["id"] if latest else None,
            "node": self._node_view(node) if node and not brief else None,
            "expanded": self._expanded,
        }

    def _find(self, node_id):
        """The node, or None if it is unknown (e.g. deleted in the studio meanwhile)."""
        try:
            return self._store.node(node_id) if node_id else None
        except KeyError:
            return None

    def _path(self, node_id):
        if self._lineage[0] != node_id:
            self._lineage = (node_id, self._store.lineage(node_id))
        return self._lineage[1]

    def _node_view(self, node):
        speaker, line = _speaker_of(node) if node["kind"] == "capture" else ("", "")
        lineage = self._path(node["id"])
        # Stepping only walks the captured timeline: back to the parent, forward to the next captured line.
        following = (c["id"] for c in self._store.children(node["id"]) if c["kind"] == node["kind"] == "capture")
        return {"id": node["id"], "title": node["title"], "kind": node["kind"],
                "speaker": speaker, "line": line or node["content"][:600], "cast": self._scene_cast(lineage),
                "terms": self._glossary(node, lineage), "recap": context_window(self._store, lineage)[0],
                "prev": node["parent"], "next": next(following, None)}

    def _glossary(self, node, lineage):
        key = (node["id"], self._store.setting("lore_progress", ""))
        terms = self._terms.get(key)
        if terms is None:  # nodes never change, so one entry per node is enough
            terms = glossary(lineage, node["content"], setting=key[1])
            self._terms = {key: terms}  # snapshot() runs on several pywebview threads: return the local
        return terms

    def _scene_cast(self, lineage):
        """Who is in the scene: recent speakers first (newest first), then the listed cast.

        Each captured line lists only its own speaker, so the scene is read from the
        last lines of the branch; the conversation partner does not vanish when
        someone else speaks next.
        """
        recent = list(reversed(lineage[-CONTEXT_NODES:]))
        speakers = [_speaker_of(step)[0] for step in recent if step["kind"] == "capture"]
        listed = [name for step in recent for name in split_cast(step["cast"])]
        return [n for n in dict.fromkeys(speakers + listed) if n and n not in PLAYER][:12]

    def chats(self, node_id, actor):
        """This character's conversation along the branch, as the model will see it."""
        if not self._find(node_id):
            return []
        ids = [n["id"] for n in self._path(node_id)]
        return [{"q": c["question"], "a": c["answer"], "here": c["node"] == node_id}
                for c in self._store.branch_history(ids, actor, limit=30)]

    # ------------------------------------------------------------- generation

    def ask(self, node_id, actor, question, request=None):
        """Start a streamed reply; chunks arrive through ``overlay.receive`` in the page.

        The page passes its own ``request`` id: events can arrive before this call returns.
        """
        question = (question or "").strip()
        if not question:
            return {"ok": False, "error": "先写下你想说的话。"}
        if not actor or not self._find(node_id):
            return {"ok": False, "error": "先选一个剧情时刻和人物。"}
        return self._start(self._run_ask, node_id, actor, question, request=request)

    def whatif(self, node_id, change, request=None):
        change = (change or "").strip()
        if not change:
            return {"ok": False, "error": "先写下你想改变的那一件事。"}
        if not self._find(node_id):
            return {"ok": False, "error": "先选一个剧情时刻。"}
        return self._start(self._run_whatif, node_id, change, request=request)

    def _start(self, target, *args, request=None):
        if not self._busy.acquire(blocking=False):
            return {"ok": False, "error": "上一条回复还在生成，请稍等。"}
        if not (isinstance(request, str) and _REQUEST_ID.fullmatch(request)):
            request = uuid4().hex[:12]

        def run():
            try:
                target(request, *args)
            except Exception as exc:
                self._emit("error", request, describe_error(exc) + " 记录未写入。")
            finally:
                self._busy.release()

        threading.Thread(target=run, name="overlay-generate", daemon=True).start()
        return {"ok": True, "request": request}

    def _run_ask(self, request, node_id, actor, question):
        live = model_ready(self._store)
        text = self._stream(request, stream_generate(self._store, node_id, question, actor=actor, live=live))
        answer = tidy(clean_reply(text))
        if not answer:
            raise ValueError("模型未返回正文，请重试。")
        self._store.chat(node_id, actor, question, answer)
        self._emit("done", request, {"answer": answer, "offline": not live})

    def _run_whatif(self, request, node_id, change):
        live = model_ready(self._store)
        node = self._store.node(node_id)
        text = clean_reply(self._stream(request, stream_generate(self._store, node_id, change, live=live,
                                                                 mode="whatif")))
        if not text:
            raise ValueError("模型未返回正文，请重试。")
        title, body = split_title(text)
        fork = self._store.add(title or "如果 · " + change[:14], f"如果：{change}\n\n{tidy(body) or tidy(text)}",
                               node["cast"], "fork", node_id)
        self._emit("done", request, {"node": fork, "offline": not live})

    def _stream(self, request, chunks):
        parts, pending, flushed = [], [], time.monotonic()
        for piece in chunks:
            parts.append(piece)
            pending.append(piece)
            if time.monotonic() - flushed >= STREAM_FLUSH:
                self._emit("chunk", request, "".join(pending))
                pending, flushed = [], time.monotonic()
        if pending:
            self._emit("chunk", request, "".join(pending))
        return "".join(parts)

    def _emit(self, kind, request, payload):
        if self._emit_hook:
            self._emit_hook(kind, request, payload)
            return
        if self._window:
            args = ",".join(json.dumps(v, ensure_ascii=False) for v in (kind, request, payload))
            self._window.evaluate_js(f"window.overlay && window.overlay.receive({args})")

    # ---------------------------------------------------------------- capture

    def toggle_capture(self):
        try:
            if self._service.running:
                self._service.stop()
            else:
                profile = CaptureProfile.model_validate(self._store.setting("capture_profile", {}))
                self._service.start(profile)
        except Exception as exc:
            return {"ok": False, "error": str(exc) if isinstance(exc, ValueError) else describe_error(exc)}
        return {"ok": True}

    # ----------------------------------------------------------------- window

    def toggle_panel(self):
        self._set_expanded(not self._expanded)
        return self._expanded

    def collapse(self):
        self._set_expanded(False)

    def _set_expanded(self, expanded, *, focus=True):
        self._expanded = expanded
        window = self._window
        if not window:
            return
        if expanded:
            # Clicking the orb already made us the foreground window; go back to what was before.
            current = _foreground()
            self._previous_foreground = current if current and current != self._own_handle() else self._outside
            x, y = self._panel_origin()
            _shape(window, None)
            window.resize(*PANEL)
            window.move(x, y)
            if focus:
                _focus(window)
        else:
            x, y = self._orb_position()
            window.resize(ORB, ORB)
            window.move(x, y)
            _shape(window, "orb")
            if focus and self._previous_foreground:
                _focus_handle(self._previous_foreground)  # straight back to the game
        self._emit("mode", "", {"expanded": expanded})

    def _own_handle(self):
        if self._own is None and self._window:
            self._own = _hwnd(self._window)
        return self._own

    def _note_foreground(self):
        current = _foreground()
        if current and current != self._own_handle():
            self._outside = current

    def _settle(self):
        """Windows widens a new window to its minimum track size; shrink it back into the orb."""
        if self._window and not self._expanded:
            self._window.resize(ORB, ORB)
            _shape(self._window, "orb")

    def _orb_position(self):
        saved = self._store.setting("overlay_orb") or {}
        width, height = self._screen
        x = saved.get("x", width - ORB - MARGIN)
        y = saved.get("y", int(height * 0.38))
        return (min(max(0, x), width - ORB), min(max(0, y), height - ORB))

    def _panel_origin(self):
        width, height = self._screen
        x, y = self._orb_position()
        # Open towards the middle of the screen, keeping the orb's edge where it was.
        px = x + ORB - PANEL[0] if x + ORB / 2 > width / 2 else x
        py = y - 48
        return (min(max(MARGIN, px), width - PANEL[0] - MARGIN), min(max(MARGIN, py), height - PANEL[1] - MARGIN))

    def drag_start(self):
        if self._window:
            self._drag_origin = (self._window.x, self._window.y)

    def drag_by(self, dx, dy):
        if self._window and self._drag_origin and not self._expanded:
            width, height = self._screen
            x = min(max(0, self._drag_origin[0] + int(dx)), width - ORB)
            y = min(max(0, self._drag_origin[1] + int(dy)), height - ORB)
            self._window.move(x, y)

    def drag_end(self):
        if self._window and self._drag_origin and not self._expanded:
            self._store.save_setting("overlay_orb", {"x": self._window.x, "y": self._window.y})
        self._drag_origin = None

    def open_studio(self):
        """Open the Streamlit studio, starting it first if it is not running."""
        threading.Thread(target=_open_studio, args=(self._database,), daemon=True).start()
        return {"ok": True}

    def quit(self):
        self._service.stop()
        if self._window:
            self._window.destroy()


def _speaker_of(node):
    """Captured lines are saved as "speaker\nline" with the speaker added to the cast. Trust that
    layout first: names such as ？？？ or @欢笑！怜悯！ carry punctuation parse_speaker rejects."""
    first, _, rest = node["content"].partition("\n")
    if rest.strip() and first.strip() in split_cast(node["cast"]):
        return first.strip(), rest.strip()
    return parse_speaker(node["content"])


# ------------------------------------------------------------------ launching

def launch(database, *, hotkey=HOTKEY, capturable=False, debug=False):
    """Show the orb and block until the assistant is closed."""
    import webview

    api = OverlayApi(database)
    screens = getattr(webview, "screens", None) or []
    if screens:
        api._screen = (screens[0].width, screens[0].height)
    x, y = api._orb_position()
    window = webview.create_window(
        "星铁如果说 · 悬浮助手", url=str(UI_DIR / "index.html"), js_api=api,
        width=ORB, height=ORB, x=x, y=y, min_size=(ORB, ORB), frameless=True, easy_drag=False,
        on_top=True, resizable=False, shadow=False, background_color="#0b0f1e")
    api._window = window
    window.events.before_show += lambda: _prepare(window, capturable)
    window.events.shown += lambda: api._settle()
    stop_hotkey = threading.Event()

    def started():
        _listen_hotkey(hotkey, api.toggle_panel, stop_hotkey)

    try:
        webview.start(started, debug=debug, private_mode=True)
    finally:
        stop_hotkey.set()
        api._service.close()


def _hwnd(window):
    try:
        return int(window.native.Handle.ToInt64())
    except Exception:
        return None


def _prepare(window, capturable=False):
    """Hide from screen capture and from the taskbar / Alt+Tab, like other game overlays."""
    hwnd = _hwnd(window)
    if not hwnd or sys.platform != "win32":
        return
    import ctypes

    user32 = ctypes.windll.user32
    if not capturable:
        user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), 0x11)  # WDA_EXCLUDEFROMCAPTURE
    style = user32.GetWindowLongW(ctypes.c_void_p(hwnd), -20)  # GWL_EXSTYLE
    user32.SetWindowLongW(ctypes.c_void_p(hwnd), -20, (style | 0x80) & ~0x40000)  # TOOLWINDOW, no APPWINDOW


def _shape(window, kind):
    """A round orb; the panel keeps Windows 11's rounded corners."""
    hwnd = _hwnd(window)
    if not hwnd or sys.platform != "win32":
        return
    import ctypes

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32
    if kind == "orb":
        scale = user32.GetDpiForWindow(ctypes.c_void_p(hwnd)) / 96 or 1
        size = round(ORB * scale)
        region = gdi32.CreateEllipticRgn(0, 0, size + 1, size + 1)
        user32.SetWindowRgn(ctypes.c_void_p(hwnd), ctypes.c_void_p(region), True)
    else:
        user32.SetWindowRgn(ctypes.c_void_p(hwnd), None, True)
        preference = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 33, ctypes.byref(preference), 4)


def _foreground():
    if sys.platform != "win32":
        return None
    import ctypes

    return ctypes.windll.user32.GetForegroundWindow() or None


def _focus(window):
    hwnd = _hwnd(window)
    if hwnd:
        _focus_handle(hwnd)


def _focus_handle(hwnd):
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(hwnd))


_MODIFIERS = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "win": 0x8}


def parse_hotkey(text):
    """``Ctrl+Shift+X`` → (modifiers, virtual key). Raises ValueError if unusable."""
    parts = [part.strip().lower() for part in text.split("+") if part.strip()]
    if len(parts) < 2:
        raise ValueError("快捷键至少要有一个修饰键，例如 Ctrl+Shift+X")
    *mods, key = parts
    if any(mod not in _MODIFIERS for mod in mods):
        raise ValueError(f"不认识的修饰键：{text}")
    modifiers = 0x4000  # MOD_NOREPEAT
    for mod in mods:
        modifiers |= _MODIFIERS[mod]
    if len(key) == 1 and key.isalnum():
        vk = ord(key.upper())
    elif key.startswith("f") and key[1:].isdigit() and 1 <= int(key[1:]) <= 24:
        vk = 0x70 + int(key[1:]) - 1
    elif key in {"space", "`", "tab"}:
        vk = {"space": 0x20, "`": 0xC0, "tab": 0x09}[key]
    else:
        raise ValueError(f"不支持的按键：{text}")
    return modifiers, vk


def _listen_hotkey(hotkey, callback, stop):
    """A global hotkey via RegisterHotKey: no keyboard hook, nothing injected into the game."""
    if sys.platform != "win32" or not hotkey:
        return
    import ctypes
    from ctypes import wintypes

    modifiers, vk = parse_hotkey(hotkey)
    user32 = ctypes.windll.user32
    if not user32.RegisterHotKey(None, 1, modifiers, vk):
        return  # taken by another program; the orb still works with the mouse
    try:
        msg = wintypes.MSG()
        while not stop.is_set():
            if user32.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):  # WM_HOTKEY, PM_REMOVE
                threading.Thread(target=callback, daemon=True).start()
            stop.wait(0.03)
    finally:
        user32.UnregisterHotKey(None, 1)


def _studio_up(port=STUDIO_PORT):
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _open_studio(database, port=STUDIO_PORT):
    if not _studio_up(port):
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        env = os.environ | {"ASTRAL_COMPANION_DATABASE": str(Path(database).resolve())}
        subprocess.Popen([sys.executable, "-m", "astral_agents.cli", "ui", "--port", str(port)],
                         env=env, creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not _studio_up(port):
            time.sleep(0.5)
    webbrowser.open(f"http://127.0.0.1:{port}/?mode=companion")
