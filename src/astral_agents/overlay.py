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

import contextlib
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from astral_agents import model_setup
from astral_agents.capture_service import CaptureService
from astral_agents.companion import (
    GROUP_MARK,
    SCREEN_MARK,
    StoryStore,
    clean_reply,
    configured_model,
    context_window,
    describe_error,
    format_premise,
    group_members,
    model_ready,
    node_speaker,
    recap_points,
    refresh_recaps,
    scene_cast,
    seed_default_cards,
    split_title,
    stream_generate,
    tidy,
)
from astral_agents.companion_models import CaptureProfile, IngestEvent
from astral_agents.env import child_env, follow_local_env
from astral_agents.lore import branch_progress, default_lore, glossary, path_of
from astral_agents.screen_owner import (
    _per_monitor_dpi,
    covering_program,
    foreign_spots,
    friendly_name,
    running,
)
from astral_agents.subtitles import RULE_ENDS, RULE_ROW, grab, screen_lines, shared_ocr_engine

ORB = (80, 108)  # the collapsed assistant: a character sticker, not a round button
# Who stands there (<figure>.webp and <figure>-<pose>.webp in overlay_ui). Elio first: he has
# read every way the story can go, which is what this project lets the player do.
FIGURES = ("elio", "march")
THEMES = ("light", "dark")  # how the panel looks; light unless the player says otherwise
# On the dialogue's hairline (<figure>-perch.webp), PERCH_ROW down the sticker: where the line's
# left end falls in it, and how far in the tail or the legs reach below. The longest line of
# dialogue starts 19 px in from that end, so no words are covered. At the right end the picture
# is mirrored. Let go this close to the line and it settles at the nearer end.
PERCH = {"elio": (6, 19), "march": (24, 39)}
PERCH_ROW = 76
SNAP = 60
PANEL = (372, 640)  # where there is room above the subtitles: on a 1080p screen 732, on a laptop less
MIN_PANEL_HEIGHT = 420
MIN_PANEL_WIDTH = 320
MAX_PANEL_WIDTH = 760
STORY_LIMIT = 12000


MARGIN = 12
# Star Rail keeps the left edge clear in dialogue (choices sit right of centre, the party
# list on the right edge in the open world), so the orb starts there, halfway down.
ORB_HOME = (MARGIN, 0.5)
HOTKEY = "Ctrl+Shift+X"
READ_HOTKEY = "Ctrl+Shift+Z"
SCREEN_LIMIT = 2000
STUDIO_PORT = 8501
UI_DIR = Path(__file__).with_name("overlay_ui")
AVATARS = UI_DIR / "avatars"
ART = UI_DIR / "art"  # <lore id>.webp, refreshed by scripts/avatars.py
STREAM_FLUSH = 0.05  # seconds; batch tokens so the page is not flooded with tiny updates
REMOTE_OWNER_TTL = 3.0  # seconds between remote capture lock probes when idle
_SNAPSHOT_SETTINGS = (
    "model", "model_setup_dismissed", "overlay_figure", "overlay_theme", "overlay_perch", "lore_progress", "capture_profile",
)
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
        self._hotkeys_taken = []  # hotkeys another program holds: the page says so once
        self._previous_foreground = None
        self._outside = None  # last foreground window that was not ours (the game, usually)
        self._own = None
        self._lineage = (None, [])  # (node id, root-to-node path); a node's lineage never changes
        self._drag_origin = None
        self._perched = ""  # the end of the dialogue's hairline it lies on now: "", "left", "right"
        self._perch_at = None  # where that was when it lay down: the game window may move
        self._panel_size = None  # what the open panel measures now (logical pixels)
        self._resize_origin = None
        self._screen = (1920, 1080)
        self._screens = []  # every monitor as (left, top, width, height), logical pixels
        self._busy = threading.Lock()
        self._reading = threading.Lock()
        self._engine = None
        self._read_nodes = set()  # screen reads of this session, which may be taken back
        self._terms = {}  # (node id, progress setting) -> glossary of the node on screen
        self._closed = False
        self._remote_owner_cache = (0.0, "")

    # ------------------------------------------------------------------ state

    def _snapshot_bundle(self, node_id, *, include_node_extras=False):
        """Read all settings and node metadata needed by snapshot() in a single SQLite open."""
        with self._store.connect() as db:
            settings = {
                r["key"]: json.loads(r["value"])
                for r in db.execute(
                    "SELECT key, value FROM companion_settings WHERE key IN (SELECT value FROM json_each(?))",
                    (json.dumps(list(_SNAPSHOT_SETTINGS)),),
                )
            }
            latest_row = db.execute(
                "SELECT * FROM story_nodes WHERE kind='capture' ORDER BY rowid DESC LIMIT 1"
            ).fetchone()
            latest = dict(latest_row) if latest_row else None
            node = None
            if node_id:
                row = db.execute("SELECT * FROM story_nodes WHERE id=?", (node_id,)).fetchone()
                node = dict(row) if row else None
            node = node or latest
            next_id, options = None, []
            if include_node_extras and node and node["kind"] == "capture":
                child = db.execute(
                    "SELECT id FROM story_nodes WHERE parent=? AND kind='capture' ORDER BY rowid LIMIT 1",
                    (node["id"],),
                ).fetchone()
                next_id = child["id"] if child else None
                ingest = db.execute(
                    "SELECT payload FROM ingest_events WHERE node=?", (node["id"],)
                ).fetchone()
                if ingest:
                    options = json.loads(ingest["payload"]).get("options", [])
        return settings, latest, node, next_id, options

    def _remote_owner(self):
        """Throttled remote_owner() lookup: avoids probing the lock file every second while idle."""
        now = time.monotonic()
        cached_at, cached_owner = self._remote_owner_cache
        if now - cached_at < REMOTE_OWNER_TTL:
            if not cached_owner:
                return ""
            if self._service._process_lock.held_elsewhere():
                return cached_owner
            self._remote_owner_cache = (now, "")
            return ""
        owner = self._service.remote_owner()
        self._remote_owner_cache = (now, owner)
        return owner

    def snapshot(self, node_id=None, brief=False):
        """Everything the panel renders, polled about once a second.

        ``brief`` (the orb is collapsed) skips the scene: the orb only shows capture state.
        """
        self._note_foreground()
        follow_local_env()  # the studio may have connected another service
        settings, latest, node, next_id, options = self._snapshot_bundle(node_id, include_node_extras=not brief)
        perch_saved = settings.get("overlay_perch", "")
        perch = perch_saved if perch_saved in ("left", "right") else ""
        figure_saved = settings.get("overlay_figure")
        figure = figure_saved if figure_saved in FIGURES else FIGURES[0]
        self._follow_dialogue(perch=perch, profile_data=settings.get("capture_profile"))
        status = self._service.status()
        is_running = self._service.running
        model = settings.get("model", "") or os.getenv("ASTRAL_OPENAI_MODEL", "")
        live = bool(os.getenv("OPENAI_API_KEY") and model)
        return {
            "capture": {
                "running": is_running,
                "state": status["state"] if is_running else "stopped",
                "saved": status["saved"], "reads": status.get("reads", 0), "backlog": status.get("backlog", 0),
                "latency": status["latency_ms"], "blocker": friendly_name(status["blocker"]),
                "error": status["error"],
                "elsewhere": "" if is_running else self._remote_owner(),
            },
            "live": live,
            "model": model if live else "",
            # First time without a model: the panel offers to connect one (once, until dismissed).
            "offer_setup": not live and not settings.get("model_setup_dismissed", False),
            "latest": latest["id"] if latest else None,
            "node": self._node_view(
                node, lore_progress=settings.get("lore_progress", ""), next_id=next_id, options=options,
            ) if node and not brief else None,
            "expanded": self._expanded,
            # The player is in the panel (typing, clicking): it must not step aside now.
            "focused": self._focused(),
            "hotkeys_taken": self._hotkeys_taken,
            "figure": figure,
            "theme": theme if (theme := settings.get("overlay_theme")) in THEMES else THEMES[0],
            "perch": perch,  # the end the player chose, "" for none
            "perched": self._perched,
        }

    def _find(self, node_id):
        """The node, or None if it is unknown (e.g. deleted in the studio meanwhile)."""
        try:
            return self._store.node(node_id) if node_id else None
        except KeyError:
            return None

    def _path(self, node_id):
        cached = self._lineage  # snapshot() and chats() run on different pywebview threads
        if cached[0] != node_id:
            cached = (node_id, self._store.lineage(node_id))
            self._lineage = cached
        return cached[1]

    def _node_view(self, node, *, lore_progress=None, next_id=None, options=None):
        if node["kind"] == "capture" and node["content"].startswith(SCREEN_MARK):
            speaker, line, story = "画面文字", node["content"][len(SCREEN_MARK):].strip()[:600], ""
        elif node["kind"] == "capture":
            (speaker, line), story = node_speaker(node), ""
            line = line or node["content"][:600]
        else:  # a fork or continuation: the premise on top, the story readable in the thread
            speaker, line, story = "", *_premise(node["content"])
        lineage = self._path(node["id"])
        cast = scene_cast(lineage)
        terms, faces = self._lore_view(node, lineage, [speaker, *cast], lore_progress=lore_progress)
        if next_id is None and node["kind"] == "capture" and options is None:
            # Fallback if called directly outside snapshot()
            following = (c["id"] for c in self._store.children(node["id"]) if c["kind"] == "capture")
            next_id = next(following, None)
        if options is None:
            options = self._store.capture_options(node["id"]) if node["kind"] == "capture" else []
        recap = context_window(self._store, lineage)[0] if recap_points(lineage) else ""
        return {"id": node["id"], "title": node["title"], "kind": node["kind"],
                "speaker": speaker, "line": line, "story": story[:STORY_LIMIT], "cast": cast, "faces": faces,
                # A captured choice: the replies not taken are ready-made "what if"s.
                "options": options,
                "terms": terms, "recap": recap,
                "prev": node["parent"], "next": next_id}

    def _lore_view(self, node, lineage, names, *, lore_progress=None):
        """(智库 notes, faces) for a node: both need the branch's spoiler progress, computed once."""
        setting = self._store.setting("lore_progress", "") if lore_progress is None else lore_progress
        key = (node["id"], setting, tuple(names))
        view = self._terms.get(key)
        if view is None:  # nodes never change, so one entry per node is enough
            lore = default_lore()
            progress = branch_progress(lore, lineage, key[1])
            view = (glossary(lineage, node["content"], lore=lore, progress=progress),
                    {name: face(lore, name, progress) for name in names if name})
            self._terms = {key: view}  # snapshot() runs on several pywebview threads: return the local
        return view

    def chats(self, node_id, actor):
        """This character's conversation along the branch, as the model will see it."""
        if not self._find(node_id):
            return []
        ids = [n["id"] for n in self._path(node_id)]
        return [{"q": c["question"], "a": c["answer"], "here": c["node"] == node_id}
                for c in self._store.branch_history(ids, actor, limit=30)]

    def group_chats(self, node_id):
        """Messages to everyone along the branch, each with the replies in the order they came."""
        if not self._find(node_id):
            return []
        ids = [n["id"] for n in self._path(node_id)]
        return [{"q": r["question"].removeprefix(GROUP_MARK), "here": r["node"] == node_id,
                 "replies": [{"who": who, "a": answer} for who, answer in r["replies"]]}
                for r in self._store.group_rounds(ids, limit=12)]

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

    def ask_group(self, node_id, question, request=None, after=None):
        """Say something to everyone in the scene; up to GROUP_SIZE people answer in turn.

        Each one sees what the earlier ones just said. A "speaker" event opens each reply,
        "said" closes it with the saved text, "done" ends the round. ``after``: the request of a
        round that broke off; whoever answered in it is not asked (and paid for) again.
        """
        question = (question or "").strip()
        if not question:
            return {"ok": False, "error": "先写下你想说的话。"}
        if not self._find(node_id):
            return {"ok": False, "error": "先选一个剧情时刻。"}
        members = group_members(self._path(node_id), question)
        if len(members) < 2:
            return {"ok": False, "error": "这一刻在场的人不到两位，先单独聊吧。"}
        return self._start(self._run_group, node_id, members, question, after, request=request)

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
                self._emit("error", request, describe_error(exc) + " 这次没有保存任何内容。")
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

    def _run_group(self, request, node_id, members, question, after=None):
        live = model_ready(self._store)
        said = [{"name": who, "says": text} for who, text in (self._store.round_replies(after) if after else [])]
        answered, fresh, round_id = {s["name"] for s in said}, 0, after if said else request
        for actor in members:
            if actor in answered:
                continue
            self._emit("speaker", request, actor)
            try:
                text = self._stream(request, stream_generate(
                    self._store, node_id, question, actor=actor, live=live, mode="group",
                    group={"present": members, "just_now": said}))
                answer = tidy(clean_reply(text))
                if not answer:
                    raise ValueError("模型未返回正文，请重试。")
            except Exception as exc:
                if not fresh:
                    raise
                names = "、".join(s["name"] for s in said)
                self._emit("error", request, f"{actor}没有接上：{describe_error(exc)} {names}的回应已保存。")
                return
            # Saved in each person's own history: a later one-to-one chat remembers it.
            self._store.chat(node_id, actor, GROUP_MARK + question, answer, round_id=round_id)
            fresh += 1
            said.append({"name": actor, "says": answer})
            self._emit("said", request, {"name": actor, "answer": answer})
        self._emit("done", request, {"group": True, "offline": not live})
        refresh_recaps(self._store, node_id)  # once everyone has answered, as after any other reply

    def _run_whatif(self, request, node_id, change):
        live = model_ready(self._store)
        node = self._store.node(node_id)
        text = clean_reply(self._stream(request, stream_generate(self._store, node_id, change, live=live,
                                                                 mode="whatif")))
        if not text:
            raise ValueError("模型未返回正文，请重试。")
        title, body = split_title(text)
        premise = _as_premise(change)
        fork = self._store.add(title or premise[:16], f"{premise}\n\n{tidy(body) or tidy(text)}",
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
        if self._closed:
            return
        if self._emit_hook:
            self._emit_hook(kind, request, payload)
            return
        window = self._window
        if window:
            args = ",".join(json.dumps(v, ensure_ascii=False) for v in (kind, request, payload))
            with contextlib.suppress(Exception):
                window.evaluate_js(f"window.overlay && window.overlay.receive({args})")

    # ---------------------------------------------------------------- capture

    def toggle_capture(self):
        self._remote_owner_cache = (0.0, "")
        capturing = self._service.running  # asked first: a stopping service still runs for a moment
        try:
            if capturing:
                self._service.stop()
            else:
                self._start_capture()
        except Exception as exc:
            return {"ok": False, "error": str(exc) if isinstance(exc, ValueError) else describe_error(exc)}
        # Next launch does what the player chose last: capture again, or stay stopped.
        self._store.save_setting("capture_autostart", not capturing)
        return {"ok": True}

    def _start_capture(self):
        self._service.start(CaptureProfile.model_validate(self._store.setting("capture_profile", {})))

    def _autostart(self):
        """Opening the assistant starts capture: it finds the game window itself and waits
        while the game is not open. Not if the player stopped it last time, or someone else
        (the studio) captures into this story already."""
        if self._store.setting("capture_autostart", True) is False or self._service.running:
            return
        if self._service.remote_owner():
            return
        with contextlib.suppress(Exception):  # the pill shows "not capturing"; one click there says why
            self._start_capture()

    # ------------------------------------------------------------ model setup

    def model_setup(self, dismiss=False):
        """The services the page offers, what is connected now, and the local Ollama's
        models (None when it is not running). ``dismiss``: "先不接，看看样子", stop offering."""
        if dismiss:
            self._store.save_setting("model_setup_dismissed", True)
            return {"ok": True}
        base = os.getenv("OPENAI_BASE_URL", "")
        has_key = bool(os.getenv("OPENAI_API_KEY"))
        return {
            "providers": [{"id": key, "name": p["name"], "tag": p.get("tag", ""), "note": p["note"], "local": bool(p.get("local")),
                           "key_page": bool(p["key_page"])} for key, p in model_setup.PROVIDERS.items()],
            "current": {"provider": model_setup.provider_of(base) if has_key else "",
                        "base_url": base, "model": configured_model(self._store), "has_key": has_key},
            "ollama": model_setup.ollama_models(),
        }

    def find_models(self, provider, key, base_url=""):
        try:
            models, pick = model_setup.find_models(provider, key or "", base_url or "")
        except Exception as exc:
            return {"ok": False, "error": describe_error(exc)}
        # Only the names this program knows itself: the service has no list, so the key is not checked yet.
        checked = models != list(model_setup.PROVIDERS.get(provider, {}).get("free", ()))
        return {"ok": True, "models": models[:80], "pick": pick, "checked": checked}

    def connect_model(self, provider, key, model="", base_url=""):
        try:
            model, reply, latency = model_setup.connect(self._store, provider, key or "", model or "", base_url or "")
        except Exception as exc:
            return {"ok": False, "error": describe_error(exc)}
        return {"ok": True, "model": model, "reply": reply, "latency": latency}

    def open_key_page(self, provider):
        """Only the pages of the services listed: the page cannot open arbitrary links."""
        page = model_setup.PROVIDERS.get(provider, {}).get("key_page")
        if page:
            webbrowser.open(page)

    # ------------------------------------------------------------ screen text

    def read_screen(self):
        """Read the text the game shows now (a letter, a loading tip, a quest, a comic) and
        save it on the live story as one note. One full-screen OCR, about 2 s."""
        if not self._reading.acquire(blocking=False):
            return {"ok": False, "error": "正在读取画面，请稍候"}
        try:
            saved = self._store.setting("capture_profile")
            profile = CaptureProfile.model_validate(saved) if saved else CaptureProfile(cast="开拓者")
            region, window = self._service.where(profile)
            screen, frame, blocker, foreign = self._look(profile, region, window)
            if blocker:
                return {"ok": False, "error": f"画面上是「{friendly_name(blocker)}」，不是游戏：切回游戏再读"}
            skip = region and {**region, "left": region["left"] - screen["left"], "top": region["top"] - screen["top"]}
            results = [r for r in self._ocr()(frame)[0] or [] if not _touches(r[0], foreign)]
            lines = screen_lines(results, screen["width"], screen["height"], skip)
            if not lines:
                return {"ok": False, "error": "画面上没有读到字幕以外的文字"}
            text = "\n".join(lines)[:SCREEN_LIMIT]
            self._service.flush()  # the line capture is holding back came first
            timeline = self._store.setting("capture_timeline")
            if not timeline:
                timeline = uuid4().hex
                self._store.save_setting("capture_timeline", timeline)
            event = IngestEvent(source="desktop-ocr", event_id=uuid4().hex, timeline=timeline,
                                title=f"画面 · {lines[0][:30]}", text=f"{SCREEN_MARK}\n{text}", cast=profile.cast)
            node_id, _ = self._store.ingest(event)
            self._read_nodes.add(node_id)
            return {"ok": True, "node": node_id, "text": text}
        except Exception as exc:
            if sys.stderr:
                print(f"read_screen failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return {"ok": False, "error": "这次没有读到画面，稍后再试一次"}
        finally:
            self._reading.release()

    def undo_read(self, node_id):
        """Take back a screen read of this session, while nothing came after it."""
        if node_id not in self._read_nodes:
            return {"ok": False, "error": "只能撤销这次读到的画面"}
        try:
            self._store.delete_leaf(node_id)
        except (ValueError, KeyError):
            return {"ok": False, "error": "后面已经有新的剧情，不能撤销了"}
        self._read_nodes.discard(node_id)
        return {"ok": True}

    def _look(self, profile, region, window=None):
        """(screen, frame, blocker, foreign): the game's window (its monitor when the window is not
        known) and its pixels, unless another program covers it; ``foreign`` are the spots where a
        smaller window of another program shows, whose words are not the game's."""
        from astral_agents.choices import screen_of

        monitor = screen_of(region or {"left": 0, "top": 0, "width": 1, "height": 1})
        screen = {key: monitor[key] for key in ("left", "top", "width", "height")}
        if window:  # not the desktop around a windowed game
            left, top = max(window["left"], screen["left"]), max(window["top"], screen["top"])
            screen = {"left": left, "top": top,
                      "width": min(window["left"] + window["width"], screen["left"] + screen["width"]) - left,
                      "height": min(window["top"] + window["height"], screen["top"] + screen["height"]) - top}
        middle = {"left": screen["left"] + screen["width"] // 4, "top": screen["top"] + screen["height"] // 4,
                  "width": screen["width"] // 2, "height": screen["height"] // 2}
        blocker = covering_program(middle, profile.game_processes())
        if blocker:
            return screen, None, blocker, []
        return screen, grab(screen), None, foreign_spots(screen, profile.game_processes())

    def _ocr(self):
        if self._engine is None:
            self._engine = shared_ocr_engine()
        return self._engine

    def _read_from_hotkey(self):
        result = self.read_screen()
        if not self._expanded:
            self._set_expanded(True)  # show the result; the game keeps the keyboard
        self._emit("screen", "", result)

    # ----------------------------------------------------------------- window

    def _theme(self):
        saved = self._store.setting("overlay_theme")
        return saved if saved in THEMES else THEMES[0]

    def set_theme(self, name):
        if name in THEMES:
            self._store.save_setting("overlay_theme", name)
        return self._theme()

    def toggle_panel(self):
        self._set_expanded(not self._expanded)
        return self._expanded

    def collapse(self):
        self._set_expanded(False)

    def _figure(self):
        saved = self._store.setting("overlay_figure")
        return saved if saved in FIGURES else FIGURES[0]

    def set_figure(self, name):
        if name in FIGURES:
            self._store.save_setting("overlay_figure", name)
            if self._window and self._perched and not self._expanded:
                self._place()  # each one sits a little differently
        return self._figure()

    def _set_expanded(self, expanded):
        """Open or close the panel without taking the keyboard from the game.

        Star Rail mutes itself and stops reading WASD while another window is in front
        (first live playtest: "the game went silent", "keys went to the assistant"). The
        panel shows over the game but stays in the background; clicking its text box is
        what makes it the foreground window, and ``release_focus`` hands the keyboard back.
        """
        self._expanded = expanded
        window = self._window
        if not window:
            return
        current = _foreground()
        ours = bool(current) and current == self._own_handle()  # the orb or panel was just clicked
        if expanded:
            self._previous_foreground = current if current and not ours else self._outside
            x, y, panel_w, panel_h = self._panel_rect()
            self._panel_size = (panel_w, panel_h)
            _shape(window, None)
            window.resize(panel_w, panel_h)
            window.move(x, y)
        else:
            window.resize(*ORB)
            self._place()
        if ours:
            self._give_back()
        self._emit("mode", "", {"expanded": expanded})

    def release_focus(self):
        """The player sent a message or clicked a button: the game gets the keyboard back."""
        if self._focused():
            self._give_back()

    def _focused(self):
        own = self._own_handle() if self._window else None
        return own is not None and _foreground() == own  # no handle (UAC desktop, tests): not ours

    def _give_back(self):
        # The window most recently in front that was not ours: the player may have switched
        # to the game after opening the panel over something else.
        target = self._outside or self._previous_foreground
        if target:
            _focus_handle(target)

    def _own_handle(self):
        if self._own is None and self._window:
            self._own = _hwnd(self._window)
        return self._own

    def _note_foreground(self):
        current = _foreground()
        if current and current != self._own_handle():
            self._outside = current

    def _welcome(self, before=None, with_game=False):
        """Once the window is up: hand the keyboard back to whatever was in front (a new window
        takes it, and Star Rail mutes itself in the background). The very first time, with no
        story yet and no game to cover, open the panel: it lists the three steps to start."""
        self._window.events.shown.wait(10)
        if before and self._focused():
            _focus_handle(before)
        if with_game or self._store.setting("overlay_welcomed", False) or self._store.latest("capture"):
            return
        self._store.save_setting("overlay_welcomed", True)
        self._set_expanded(True)

    def _settle(self):
        """Windows widens a new window to its minimum track size; shrink it back into the orb."""
        if self._window and not self._expanded:
            self._window.resize(*ORB)
            self._place(move=False)

    def _place(self, move=True):
        """Put the sticker where it belongs: on the dialogue's hairline, or at its own spot."""
        if move:
            spot = self._perch_at = self._perch_spot(self._perched) if self._perched else None
            self._window.move(*(spot or self._orb_position()))  # no spot: the game just closed
        _shape(self._window, "orb", (self._perched, PERCH[self._figure()][1]) if self._perched else None)

    def _perch(self):
        side = self._store.setting("overlay_perch", "")
        return side if side in ("left", "right") else ""

    def _perch_spot(self, side, *, profile_data=None):
        """Top left of the sticker lying on that end of the hairline; None without a game."""
        region = self._subtitle_region(profile_data=profile_data)
        if not region:
            return None
        x = region["left"] + region["width"] * RULE_ENDS[side == "right"]
        y = region["top"] + region["height"] * RULE_ROW
        end = PERCH[self._figure()][0]
        return round(x - (end if side == "left" else ORB[0] - end)), round(y - PERCH_ROW)

    def _follow_dialogue(self, *, perch=None, profile_data=None):
        """On the line while a dialogue is on screen, back to its own spot afterwards."""
        chosen = self._perch() if perch is None else perch
        side = chosen if self._service.status()["dialogue"] else ""
        spot = self._perch_spot(side, profile_data=profile_data) if side else None
        if not spot:
            side = ""
        moved = side and spot != self._perch_at  # the game window was dragged, or changed size
        if self._drag_origin or (side == self._perched and not (moved and not self._expanded)):
            return
        self._perched = side
        if self._window and not self._expanded:
            self._place()

    def set_perch(self, on):
        """The panel's switch: lie on the dialogue's line, at the end nearer to its own spot."""
        x, y = self._orb_position()
        left, _, width, _ = self._screen_at(x, y)
        side = "right" if x + ORB[0] / 2 > left + width / 2 else "left"
        self._store.save_setting("overlay_perch", side if on else "")
        self._follow_dialogue()
        return self._perch()

    def _screen_at(self, x, y):
        """(left, top, width, height) of the monitor a sticker at x, y is on, or the nearest one
        (a saved spot may be on a monitor that is no longer there)."""
        x, y = x + ORB[0] / 2, y + ORB[1] / 2

        def away(screen):
            left, top, width, height = screen
            return max(left - x, 0, x - left - width) ** 2 + max(top - y, 0, y - top - height) ** 2

        return min(self._screens or [(0, 0, *self._screen)], key=away)

    def _on_screen(self, x, y):
        left, top, width, height = self._screen_at(x, y)
        return min(max(left, x), left + width - ORB[0]), min(max(top, y), top + height - ORB[1])

    def _orb_position(self):
        saved = self._store.setting("overlay_orb") or {}
        return self._on_screen(saved.get("x", ORB_HOME[0]), saved.get("y", int(self._screen[1] * ORB_HOME[1])))

    def _panel_rect(self):
        """Where the panel opens: towards the middle of the screen from the orb, and above
        the subtitle region so the game's own lines stay readable (shorter if it must)."""
        x, y = self._orb_position()
        left, top, width, height = self._screen_at(x, y)
        saved = self._store.setting("overlay_panel") or {}
        panel_w, panel_h = self._clamp_panel(saved.get("width", PANEL[0]), saved.get("height", PANEL[1]))
        px = x + ORB[0] - panel_w if x + ORB[0] / 2 > left + width / 2 else x
        px = min(max(left + MARGIN, px), left + width - panel_w - MARGIN)
        floor = top + height - MARGIN
        region = self._subtitle_region()
        if (region and px < region["left"] + region["width"] and region["left"] < px + panel_w
                and top < region["top"] < floor):  # on this monitor
            floor = region["top"] - MARGIN
        if "height" not in saved:  # a height the player chose is kept, even over the subtitles
            panel_h = max(MIN_PANEL_HEIGHT, min(panel_h, round(floor - top - MARGIN)))
        py = round(min(max(top + MARGIN, y - 48), max(top + MARGIN, floor - panel_h)))
        return px, py, panel_w, panel_h

    def _subtitle_region(self, *, profile_data=None):
        """The subtitle box in the coordinates windows move in: where capture found it in the game
        window, else where the player framed it by hand. Capture works in physical pixels."""
        region = self._service.status()["region"]
        if not region:
            try:
                saved = self._store.setting("capture_profile") if profile_data is None else profile_data
                profile = CaptureProfile.model_validate(saved or {})
            except ValueError:
                return None
            if profile.auto:  # its numbers are placeholders until the game window is found
                return None
            region = profile.region()
        return _window_coordinates(self._window, region)

    def _clamp_panel(self, panel_w, panel_h):
        _, _, width, height = self._screen_at(*self._orb_position())
        panel_w = min(max(MIN_PANEL_WIDTH, int(panel_w)), MAX_PANEL_WIDTH, width - 2 * MARGIN)
        panel_h = min(max(MIN_PANEL_HEIGHT, int(panel_h)), height - 2 * MARGIN)
        return panel_w, panel_h

    def resize_start(self):
        if self._window and self._expanded and self._panel_size:
            self._resize_origin = self._panel_size

    def resize_by(self, dx, dy):
        """Drag the panel's corner: wider, narrower, taller or shorter, to uncover the game."""
        if self._window and self._expanded and self._resize_origin:
            size = self._clamp_panel(self._resize_origin[0] + int(dx), self._resize_origin[1] + int(dy))
            if size != self._panel_size:
                self._panel_size = size
                self._window.resize(*size)

    def resize_end(self):
        if self._window and self._expanded and self._resize_origin and self._panel_size:
            self._store.save_setting("overlay_panel", {"width": self._panel_size[0], "height": self._panel_size[1]})
        self._resize_origin = None

    def drag_start(self):
        if self._window:
            self._drag_origin = (self._window.x, self._window.y)

    def drag_by(self, dx, dy):
        if self._window and self._drag_origin and not self._expanded:
            self._window.move(*self._on_screen(self._drag_origin[0] + int(dx), self._drag_origin[1] + int(dy)))

    def drag_end(self):
        """Let go on the dialogue's line, it settles at the nearer end; anywhere else is its own spot."""
        moved = self._window and self._drag_origin and not self._expanded
        if moved and self._drag_origin != (self._window.x, self._window.y):
            x, y = self._window.x, self._window.y
            near = ""
            if self._service.status()["dialogue"]:
                left, right = self._perch_spot("left"), self._perch_spot("right")
                if left and right and abs(left[1] - y) <= SNAP and left[0] - SNAP <= x <= right[0] + SNAP:
                    near = "left" if x - left[0] < right[0] - x else "right"
            if near or self._perched:  # taken off the line, it stays off
                self._store.save_setting("overlay_perch", near)
            if not near:
                self._store.save_setting("overlay_orb", {"x": x, "y": y})
            self._perched = near
            self._drag_origin = None  # a late drag_by must not pull it off again
            self._place(move=bool(near))
        self._drag_origin = None

    def open_studio(self):
        """Open the Streamlit studio, starting it first if it is not running."""
        threading.Thread(target=start_studio, args=(self._database,), daemon=True).start()
        return {"ok": True}

    def quit(self):
        self._closed = True
        self._service.stop()
        if self._window:
            self._window.destroy()


@lru_cache(maxsize=2)
def _shipped(folder):
    return frozenset(p.stem for p in folder.glob("*.webp"))


def face(lore, name, progress):
    """How the page pictures a person: the official avatar (name chips), splash art (the moment
    card) when there is one, and the person's path once the story has revealed it."""
    entity_id, path = path_of(lore, name, progress)
    return {"avatar": f"avatars/{entity_id}.webp" if entity_id in _shipped(AVATARS) else "",
            "art": f"art/{entity_id}.webp" if entity_id in _shipped(ART) else "", "path": path}


_as_premise = format_premise


def _premise(content):
    """A fork is saved as "如果：…" then the story; a continuation is all story."""
    head, _, rest = content.strip().partition("\n")
    if head.startswith("如果") and rest.strip():
        return _as_premise(head.removeprefix("如果：")), rest.strip()
    return "", content.strip()


# ------------------------------------------------------------------ launching

GAME_GONE = 30.0  # seconds the game has been closed before an overlay opened with it leaves too


class Leave:
    """Whether an overlay the tray opened for the game should close: the game has been gone
    ``GAME_GONE`` seconds and the player is not using the panel or waiting for a reply."""

    def __init__(self):
        self.seen = False
        self.gone_since = None

    def step(self, game_running, now, idle) -> bool:
        if game_running:
            self.seen, self.gone_since = True, None
            return False
        if not self.seen:
            return False
        if self.gone_since is None:
            self.gone_since = now
        return idle and now - self.gone_since >= GAME_GONE


def _leave_with_game(api, stop):
    leave = Leave()
    while not stop.wait(2.0):
        saved = api._store.setting("capture_profile")
        games = (CaptureProfile.model_validate(saved) if saved else CaptureProfile()).game_processes()
        idle = not api._expanded and not api._busy.locked()
        if leave.step(running(games or ["StarRail.exe"]), time.monotonic(), idle):
            api.quit()
            return


def _backup_quietly(store):
    try:
        store.backup_daily()
    except Exception as exc:  # a failed copy must never stop the assistant
        if sys.stderr:
            print(f"daily backup failed: {type(exc).__name__}: {exc}", file=sys.stderr)


def launch(database, *, hotkey=HOTKEY, read_hotkey=READ_HOTKEY, capturable=False, debug=False, with_game=False):
    """Show the orb and block until the assistant is closed. ``with_game``: the tray opened it
    because the game started, so it closes itself once the game has exited."""
    import webview

    from astral_agents.tray import OVERLAY_MUTEX, OVERLAY_TITLE, _first_instance, hold, release

    # How the tray knows an overlay is running, and how a second one (two quick double-clicks on
    # the shortcut) knows to leave. One started for a recording may sit next to the player's own.
    alive = hold(OVERLAY_MUTEX) if capturable else _first_instance(OVERLAY_MUTEX)
    if alive is None:
        print("悬浮助手已经开着了：点屏幕边上的贴纸，或按快捷键展开。", file=sys.stderr or sys.stdout)
        return
    api = OverlayApi(database)
    screens = getattr(webview, "screens", None) or []
    if screens:
        api._screen = (screens[0].width, screens[0].height)
        api._screens = [(s.x, s.y, s.width, s.height) for s in screens]
    x, y = api._orb_position()
    window = webview.create_window(
        OVERLAY_TITLE, url=str(UI_DIR / "index.html"), js_api=api,
        width=ORB[0], height=ORB[1], x=x, y=y, min_size=ORB, frameless=True, easy_drag=False,
        on_top=True, resizable=False, shadow=False, background_color="#f3f5fc")
    api._window = window
    before = _foreground()  # the game, when the tray opens the assistant over it
    window.events.before_show += lambda: _prepare(window, capturable)
    window.events.shown += lambda: api._settle()
    stop_hotkey = threading.Event()

    def started():
        api._welcome(before, with_game)
        api._autostart()
        threading.Thread(target=_backup_quietly, args=(api._store,), daemon=True).start()
        if with_game:
            threading.Thread(target=_leave_with_game, args=(api, stop_hotkey), daemon=True).start()
        _listen_hotkeys({hotkey: api.toggle_panel, read_hotkey: api._read_from_hotkey}, stop_hotkey,
                        api._hotkeys_taken)

    try:
        webview.start(started, debug=debug, private_mode=True)
    finally:
        api._closed = True
        stop_hotkey.set()
        api._service.close()
        release(alive)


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
    with contextlib.suppress(Exception):  # without it the sticker sits on a dark tile: still usable
        _see_through(window, hwnd)
    style = user32.GetWindowLongW(ctypes.c_void_p(hwnd), -20)  # GWL_EXSTYLE
    user32.SetWindowLongW(ctypes.c_void_p(hwnd), -20, (style | 0x80) & ~0x40000)  # TOOLWINDOW, no APPWINDOW


def _see_through(window, hwnd):
    """Per-pixel alpha, so the sticker has no box around it: DWM honours the window's alpha once
    blur-behind is on with an empty region, and WebView2 paints nothing where the page does not.
    Not pywebview's ``transparent=True``: that activates the window on every navigation, which
    takes the keyboard from the game."""
    import ctypes
    from ctypes import wintypes

    from System.Drawing import Color  # pythonnet, which pywebview has already loaded

    class BlurBehind(ctypes.Structure):
        _fields_ = [("flags", wintypes.DWORD), ("enable", wintypes.BOOL),
                    ("region", ctypes.c_void_p), ("on_maximized", wintypes.BOOL)]

    gdi32 = ctypes.windll.gdi32
    gdi32.CreateRectRgn.restype = ctypes.c_void_p
    region = gdi32.CreateRectRgn(0, 0, -1, -1)
    try:
        options = BlurBehind(0x1 | 0x2, True, region, False)  # DWM_BB_ENABLE | DWM_BB_BLURREGION
        if ctypes.windll.dwmapi.DwmEnableBlurBehindWindow(ctypes.c_void_p(hwnd), ctypes.byref(options)):
            return
    finally:
        gdi32.DeleteObject(ctypes.c_void_p(region))
    window.native.webview.DefaultBackgroundColor = Color.Transparent
    window.native.BackColor = Color.Black  # GDI black has alpha 0 on such a window


def _scale(window):
    """Physical pixels per logical one on the window's screen."""
    hwnd = _hwnd(window) if window else None
    if not hwnd or sys.platform != "win32":
        return 1
    import ctypes

    return ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(hwnd)) / 96 or 1


def _monitor_rects(x, y):
    """The monitor at physical point (x, y) as (left, top, width, height), twice: in physical
    pixels, and as Windows shows it to this process. None when there is nothing to ask."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                    ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

    user32 = ctypes.WinDLL("user32")
    user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    user32.MonitorFromPoint.restype = ctypes.c_void_p
    user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(MonitorInfo)]

    def rect(handle):
        info = MonitorInfo(size=ctypes.sizeof(MonitorInfo))
        if not user32.GetMonitorInfoW(handle, ctypes.byref(info)):
            return None
        r = info.monitor
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    with _per_monitor_dpi():
        monitor = user32.MonitorFromPoint(wintypes.POINT(int(x), int(y)), 2)  # the nearest one
        physical = rect(monitor)
    shown = rect(monitor)
    return (physical, shown) if physical and shown and physical[2] and physical[3] else None


def _window_coordinates(window, region):
    """A region in physical pixels (as capture has it) in the coordinates ``window.move`` takes.

    This process is DPI aware for the main monitor's scaling only, so Windows shows it any monitor
    with another scaling as if it had the main one's: the same corner, another size. Dividing by
    either monitor's scale puts a sticker meant for the second screen somewhere else, even on the
    first; asking Windows for the monitor in both coordinates is right on every arrangement."""
    left, top, width, height = (region[key] for key in ("left", "top", "width", "height"))
    rects = _monitor_rects(left + width // 2, top + height // 2) if window and _hwnd(window) else None
    if rects:
        (px, py, pw, ph), (sx, sy, sw, sh) = rects
        left, top = sx + (left - px) * sw / pw, sy + (top - py) * sh / ph
        width, height = width * sw / pw, height * sh / ph
    scale = _scale(window)  # pywebview multiplies what it is given by this
    return {"left": left / scale, "top": top / scale, "width": width / scale, "height": height / scale}


def _touches(box, spots, reach=24):
    """Whether any of those spots lies on (or right beside) this piece of text."""
    xs, ys = [p[0] for p in box], [p[1] for p in box]
    return any(min(xs) - reach <= x <= max(xs) + reach and min(ys) - reach <= y <= max(ys) + reach for x, y in spots)


def _frost(hwnd, on):
    """The game behind the panel, blurred, so that its light comes through and its detail does not. The
    page cannot do this (it sees only itself); Windows can, for any window, in front or not. Where it
    does not, the panel's glass is opaque enough to read on."""
    import ctypes

    class Accent(ctypes.Structure):
        _fields_ = [("state", ctypes.c_int), ("flags", ctypes.c_int), ("color", ctypes.c_uint), ("animation", ctypes.c_int)]

    class Attribute(ctypes.Structure):
        _fields_ = [("which", ctypes.c_int), ("data", ctypes.c_void_p), ("size", ctypes.c_size_t)]

    accent = Accent(4 if on else 0, 0, 0x01FFFFFF, 0)  # ACCENT_ENABLE_ACRYLICBLURBEHIND / off
    attribute = Attribute(19, ctypes.cast(ctypes.byref(accent), ctypes.c_void_p), ctypes.sizeof(accent))  # WCA_ACCENT_POLICY
    ctypes.windll.user32.SetWindowCompositionAttribute(ctypes.c_void_p(hwnd), ctypes.byref(attribute))


def _shape(window, kind, perch=None):
    """The collapsed assistant takes clicks only around the sticker: its empty corners belong to
    the game. The panel (``kind`` None) keeps Windows 11's rounded corners. ``perch``, on the
    dialogue's line: (which end, how far in from its outer edge it reaches below the line)."""
    hwnd = _hwnd(window)
    if not hwnd or sys.platform != "win32":
        return
    import ctypes

    user32, gdi32 = ctypes.windll.user32, ctypes.windll.gdi32

    def dwm(attribute, value):
        value = ctypes.c_uint(value)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attribute, ctypes.byref(value), 4)

    dwm(34, 0xFFFFFFFE)  # DWMWA_BORDER_COLOR: none. Windows 11 would draw a hairline around the window, a box around the sticker.
    dwm(33, 1 if kind else 2)  # corners: DWMWCP_DONOTROUND / DWMWCP_ROUND
    with contextlib.suppress(Exception):
        _frost(hwnd, not kind)
    if perch:  # above the line all of it (and the paws on it), below only what hangs outside
        side, reach = perch
        scale = _scale(window)
        width, height, reach, line, paws = (round(v * scale) for v in (*ORB, reach, PERCH_ROW, 6))
        gdi32.CreateRectRgn.restype = ctypes.c_void_p
        region = gdi32.CreateRectRgn(0, 0, width, line + paws)
        hang = gdi32.CreateRectRgn(0 if side == "left" else width - reach, line,
                                   reach if side == "left" else width, height)
        gdi32.CombineRgn(ctypes.c_void_p(region), ctypes.c_void_p(region), ctypes.c_void_p(hang), 2)  # RGN_OR
        gdi32.DeleteObject(ctypes.c_void_p(hang))
        user32.SetWindowRgn(ctypes.c_void_p(hwnd), ctypes.c_void_p(region), True)
    elif kind:
        scale = _scale(window)
        width, height = (round(side * scale) for side in ORB)
        gdi32.CreateRoundRectRgn.restype = ctypes.c_void_p
        region = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, round(width * .7), round(height * .5))
        user32.SetWindowRgn(ctypes.c_void_p(hwnd), ctypes.c_void_p(region), True)
    else:
        user32.SetWindowRgn(ctypes.c_void_p(hwnd), None, True)


def _foreground():
    if sys.platform != "win32":
        return None
    import ctypes

    return ctypes.windll.user32.GetForegroundWindow() or None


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


def _listen_hotkeys(bindings, stop, taken=None):
    """Global hotkeys via RegisterHotKey: no keyboard hook, nothing injected into the game.
    ``bindings`` maps "Ctrl+Shift+X" to a callback; a key another program holds is skipped and
    added to ``taken`` (the page tells the player to use the orb instead)."""
    if sys.platform != "win32":
        return
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    registered = {}
    for number, (hotkey, callback) in enumerate(bindings.items(), start=1):
        try:
            keys = parse_hotkey(hotkey) if hotkey else None
        except ValueError:
            keys = None  # a bad key only loses that hotkey; the buttons do the same
        if keys and user32.RegisterHotKey(None, number, *keys):
            registered[number] = callback
        elif keys and taken is not None:
            taken.append(hotkey)
    if not registered:
        return  # the orb and its buttons still work with the mouse
    try:
        msg = wintypes.MSG()
        while not stop.is_set():
            if user32.PeekMessageW(ctypes.byref(msg), None, 0x0312, 0x0312, 1):  # WM_HOTKEY, PM_REMOVE
                callback = registered.get(msg.wParam)
                if callback:
                    threading.Thread(target=callback, daemon=True).start()
            stop.wait(0.03)
    finally:
        for number in registered:
            user32.UnregisterHotKey(None, number)


def _studio_up(port=STUDIO_PORT):
    with socket.socket() as probe:
        probe.settimeout(0.3)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _console_python():
    """python.exe beside pythonw.exe: the studio server prints, and a hidden console
    (CREATE_NO_WINDOW) gives it somewhere to print to."""
    path = Path(sys.executable)
    console = path.with_name("python.exe")
    return str(console) if path.name.lower() == "pythonw.exe" and console.is_file() else sys.executable


def start_studio(database, port=STUDIO_PORT):
    """Start the studio without a console window (or reuse a running one) and open it."""
    if not _studio_up(port):
        flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
        env = child_env() | {"ASTRAL_COMPANION_DATABASE": str(Path(database).resolve())}
        subprocess.Popen([_console_python(), "-m", "astral_agents.cli", "ui", "--port", str(port)],
                         env=env, creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline and not _studio_up(port):
            time.sleep(0.5)
    webbrowser.open(f"http://127.0.0.1:{port}/?mode=companion")
