"""A process-owned capture worker: browser reruns only observe its status."""
from __future__ import annotations

import os
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from astral_agents.companion import StoryStore, refresh_recaps
from astral_agents.companion_models import CaptureProfile, IngestEvent
from astral_agents.screen_owner import covering_program
from astral_agents.subtitles import (
    FrameGate,
    LineCommitter,
    grab,
    ocr_engine,
    read_subtitle,
    text_mask,
)

LOCK_RETRIES, LOCK_RETRY_WAIT = 5, 0.1


class ProcessLock:
    """An exclusive, non-blocking lock on a file: one capture worker per story database,
    whether it runs in the floating assistant or the studio. The OS drops it if the
    process dies, so a crash never leaves capture locked."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._handle = None

    def acquire(self) -> bool:
        handle = open(self.path, "a+b")  # noqa: SIM115 - held open for the lock's lifetime
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            handle.close()
            return False
        self._handle = handle
        return True

    def held_elsewhere(self) -> bool:
        if self._handle:
            return False
        if self.acquire():
            self.release()
            return False
        return True

    def release(self):
        handle, self._handle = self._handle, None
        if not handle:
            return
        try:
            if sys.platform == "win32":
                import msvcrt

                handle.seek(0)
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        finally:
            handle.close()


class CaptureService:
    """Sample the subtitle region cheaply and run OCR only when the text changed.

    Every ``profile.interval`` seconds: check the region still shows the game, grab
    it (a few ms), compare its bright-text mask with the last sample, and OCR only a
    settled, new frame (~1 s). ``grab``/``read`` are injectable for tests.
    """

    def __init__(self, database: Path, grab_frame=None, read_frame=None, region_blocker=None, owner="工作室"):
        self.store = StoryStore(database)
        self.owner = owner
        self._process_lock = ProcessLock(Path(f"{database}.capture.lock"))
        self._grab = grab_frame
        self._read = read_frame
        # Real capture checks what the region shows; injected test grabbers opt in explicitly.
        self._region_blocker = region_blocker or (None if grab_frame else covering_program)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._status = {"state": "stopped", "frames": 0, "reads": 0, "saved": 0,
                        "last_text": "", "last_node": None, "last_seen": None,
                        "latency_ms": 0, "error": "", "timeline": "", "blocker": ""}

    def status(self):
        with self._lock:
            return dict(self._status)

    def remote_owner(self):
        """Who captures into this database from another process, or "" if nobody does."""
        if not self._process_lock.held_elsewhere():
            return ""
        return (self.store.setting("capture_owner") or {}).get("owner") or "另一个窗口"

    def start(self, profile: CaptureProfile, *, new_timeline=False):
        with self._lock:
            if self._thread and self._thread.is_alive():
                raise ValueError("采集器正在运行或停止中，请先停止后再启动")
            # held_elsewhere() of another process may be probing the lock this instant: retry briefly.
            for attempt in range(LOCK_RETRIES):
                if self._process_lock.acquire():
                    break
                if attempt < LOCK_RETRIES - 1:
                    time.sleep(LOCK_RETRY_WAIT)
            else:
                raise ValueError(f"「{self.remote_owner() or '另一个窗口'}」正在采集这个故事库，"
                                 "同一时间只能有一个采集器，请先在那里停止")
            try:
                self.store.save_setting("capture_owner", {"owner": self.owner, "pid": os.getpid()})
                timeline = self.store.setting("capture_timeline")
                if new_timeline or not timeline:
                    timeline = uuid4().hex
                    self.store.save_setting("capture_timeline", timeline)
                self._stop.clear()
                self._status.update(state="starting", error="", timeline=timeline,
                                    frames=0, reads=0, saved=0, latency_ms=0, blocker="")
                self._thread = threading.Thread(target=self._run, args=(profile, timeline),
                                                name="whatif-capture", daemon=True)
                self._thread.start()
            except BaseException:
                self._process_lock.release()  # never leak the lock: the UI would blame another window
                self._status["state"] = "stopped"
                raise

    @property
    def running(self):
        with self._lock:
            return bool(self._thread and self._thread.is_alive())

    def stop(self):
        with self._lock:
            self._stop.set()
            if self._thread and self._thread.is_alive():
                self._status["state"] = "stopping"

    def close(self):
        self.stop()
        if self._thread:
            self._thread.join(timeout=5)

    def _run(self, profile, timeline):
        committer = None
        failed = False
        try:
            # Do not duplicate the last visible subtitle after pausing/restarting.
            previous = self.store.setting("capture_last", {})
            committer = LineCommitter(previous.get("text", "") if previous.get("timeline") == timeline else "",
                                      speakers=profile.cast.split("，"))
            gate = FrameGate()
            region = profile.region()
            grab_frame = self._grab or (lambda: grab(region))
            if self._read:
                read = self._read
            else:
                engine = ocr_engine()
                def read(frame):
                    return read_subtitle(frame, engine, profile.confidence)
            with self._lock:
                if not self._stop.is_set():
                    self._status["state"] = "running"
            games = profile.game_processes()
            while not self._stop.is_set():
                started = time.monotonic()
                # Single-screen play: when the browser covers the subtitles, OCR would
                # read the web page. Skip the frame (and its OCR cost) until the game shows.
                blocker = self._region_blocker(region, games) if self._region_blocker else None
                with self._lock:
                    if self._stop.is_set():
                        break
                    self._status.update(state="paused" if blocker else "running", blocker=blocker or "")
                if blocker:
                    gate.reset()
                    self._stop.wait(profile.interval)
                    continue
                frame = grab_frame()
                decision = gate.check(text_mask(frame))
                subtitle = None
                if decision == "read":
                    began = time.perf_counter()
                    subtitle = read(frame)
                    latency = round((time.perf_counter() - began) * 1000)
                with self._lock:
                    if self._stop.is_set():
                        break  # a frame read after Stop is never saved
                    self._status["frames"] += 1
                    if decision == "read":
                        self._status.update(reads=self._status["reads"] + 1, last_text=subtitle.text,
                                            last_seen=datetime.now(UTC).isoformat(), latency_ms=latency)
                    now = time.monotonic()
                    if decision == "clear":
                        done = committer.clear()  # no text pixels: the box is really gone
                    elif subtitle is not None:
                        done = committer.offer(subtitle, now)  # an empty read keeps the dedup state
                    else:
                        done = committer.due(now)
                    if done:
                        self._commit(done, profile, timeline)
                self._stop.wait(max(0.0, profile.interval - (time.monotonic() - started)))
        except Exception as exc:
            failed = True
            with self._lock:
                self._status.update(state="error", error=f"{type(exc).__name__}：采集已停止，请检查依赖与字幕区域后重试")
        finally:
            with self._lock:
                try:
                    if not failed and committer:
                        # The line on screen when Stop was pressed was seen in full: keep it.
                        done = committer.flush()
                        if done:
                            self._commit(done, profile, timeline)
                        self._status["state"] = "stopped"
                finally:
                    self._process_lock.release()

    def _commit(self, subtitle, profile, timeline):
        """Save one line; a detected speaker joins the scene cast so chat can address them."""
        speaker, line = subtitle.speaker, subtitle.line
        title = f"{speaker}：{line[:30]}" if speaker else f"实况 · {line[:36]}"
        cast = f"{profile.cast}，{speaker}" if speaker else profile.cast
        event = IngestEvent(source="desktop-ocr", event_id=uuid4().hex,
                            timeline=timeline, title=title, text=subtitle.text, cast=cast)
        node_id, _ = self.store.ingest(event)
        self.store.save_setting("capture_last", {"timeline": timeline, "text": subtitle.text})
        refresh_recaps(self.store, node_id)  # long live scenes stay summarised for chat
        self._status.update(saved=self._status["saved"] + 1, last_node=node_id)
