"""A process-owned capture worker: browser reruns only observe its status."""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from astral_agents.choices import ChoiceWatch, ScreenChoices, pick, player_name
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
# Frames waiting for OCR (about 1 MB each). OCR takes 1-2 s while the game runs, so a
# player clicking through lines quickly gets ahead of it; the sampler keeps looking and
# the reader catches up when they slow down. A full queue makes the sampler wait.
BACKLOG = 48


def _people():
    try:
        from astral_agents.lore import default_lore

        return default_lore().people()
    except Exception:  # a broken lore file must not stop capture
        return set()


def _revealing(older, newer):
    """True if ``newer`` only adds text pixels to ``older``: the typewriter was still
    printing that line, so reading ``older`` would be wasted on half a sentence."""
    ink = older.sum()
    return bool(ink) and newer.sum() > ink and (older & ~newer).sum() <= 0.1 * ink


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

    def __init__(self, database: Path, grab_frame=None, read_frame=None, region_blocker=None, owner="工作室",
                 choices=None):
        self.store = StoryStore(database)
        self.owner = owner
        self._process_lock = ProcessLock(Path(f"{database}.capture.lock"))
        self._grab = grab_frame
        self._read = read_frame
        # The dialogue options: the real screen unless tests pass their own (see ScreenChoices).
        self._choices = choices
        # Real capture checks what the region shows; injected test grabbers opt in explicitly.
        self._region_blocker = region_blocker or (None if grab_frame else covering_program)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._status = {"state": "stopped", "frames": 0, "reads": 0, "saved": 0,
                        "last_text": "", "last_node": None, "last_seen": None,
                        "latency_ms": 0, "error": "", "timeline": "", "blocker": "", "backlog": 0}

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
                                    frames=0, reads=0, saved=0, latency_ms=0, blocker="", backlog=0)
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
        failed = []
        frames = queue.Queue(maxsize=BACKLOG)
        reader = None
        try:
            # Do not duplicate the last visible subtitle after pausing/restarting.
            previous = self.store.setting("capture_last", {})
            committer = LineCommitter(previous.get("text", "") if previous.get("timeline") == timeline else "",
                                      speakers=profile.cast.split("，"), people=_people())
            gate = FrameGate()
            region = profile.region()
            grab_frame = self._grab or (lambda: grab(region))
            engine = None if self._read else ocr_engine()
            if self._read:
                read = self._read
            else:
                def read(frame):
                    return read_subtitle(frame, engine, profile.confidence)
            choices = self._choices
            if choices is None and profile.choices and not self._grab:
                choices = ScreenChoices(region, engine)
            watch = ChoiceWatch(choices.layout) if choices else None
            with self._lock:
                if not self._stop.is_set():
                    self._status["state"] = "running"
            games = profile.game_processes()
            reader = threading.Thread(target=self._read_loop,
                                      args=(frames, read, committer, profile, timeline, failed, choices),
                                      name="whatif-ocr", daemon=True)
            reader.start()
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
                    if watch:
                        watch.reset()
                    self._stop.wait(profile.interval)
                    continue
                frame = grab_frame()
                mask = text_mask(frame)
                decision = gate.check(mask)
                seen = time.monotonic()
                with self._lock:
                    self._status["frames"] += 1
                # A reply the player just picked comes before the line answering it.
                ended = watch.check(choices.grab(), choices.pointer()) if watch else None
                for item in ((("choice", ended, None, seen),) if ended else ()) + (
                        ((decision, frame, mask, seen),) if decision else ()):
                    while not self._stop.is_set():
                        try:
                            frames.put(item, timeout=0.2)
                            break
                        except queue.Full:
                            continue
                with self._lock:
                    self._status["backlog"] = frames.qsize()
                self._stop.wait(max(0.0, profile.interval - (time.monotonic() - started)))
        except Exception as exc:
            failed.append(exc)
        finally:
            self._stop.set()
            if reader:
                reader.join()
            with self._lock:
                try:
                    if failed:
                        self._status.update(state="error", backlog=0, error=f"{type(failed[0]).__name__}："
                                            "采集已停止，请检查依赖与字幕区域后重试")
                    elif committer:
                        # The line on screen when Stop was pressed was seen in full: keep it.
                        done = committer.flush()
                        if done:
                            self._commit(done, profile, timeline)
                        self._status.update(state="stopped", backlog=0)
                finally:
                    self._process_lock.release()

    def _read_loop(self, frames, read, committer, profile, timeline, failed, choices=None):
        """OCR queued frames in order; save lines as the committer releases them."""
        try:
            while not self._stop.is_set():
                try:
                    item = frames.get(timeout=profile.interval)
                except queue.Empty:
                    item = None
                # _read_one decides under the lock, before Stop: what it returns was seen in time.
                if item and item[0] == "choice":
                    self._read_choice(item[1], choices, committer, profile, timeline)
                    item = None
                done = self._read_one(item, frames, read, committer) if item else None
                with self._lock:
                    if done is None and frames.empty() and not self._stop.is_set():
                        done = committer.due(time.monotonic())  # nothing newer was seen
                    if done:
                        self._commit(done, profile, timeline)
                    self._status["backlog"] = frames.qsize()
        except Exception as exc:
            failed.append(exc)
            self._stop.set()

    def _read_choice(self, ended, choices, committer, profile, timeline):
        """Read the last frame that showed the options; save the reply after the line before it."""
        last, rows, pointer = ended
        choice = pick(choices.layout, choices.read(last), rows, last, pointer)
        with self._lock:
            if self._stop.is_set() or not choice:
                return
            done = committer.flush()
            if done:
                self._commit(done, profile, timeline)
            speaker = player_name(profile.cast)
            event = IngestEvent(source="desktop-ocr", event_id=uuid4().hex, timeline=timeline,
                                title=f"{speaker}（选择）：{choice.reply[:28]}", text=f"{speaker}\n{choice.reply}",
                                cast=f"{profile.cast}，{speaker}", options=list(choice.others))
            node_id, _ = self.store.ingest(event)
            refresh_recaps(self.store, node_id)
            self._status.update(saved=self._status["saved"] + 1, last_node=node_id, last_text=event.text)

    def _read_one(self, item, frames, read, committer):
        decision, frame, mask, seen = item
        if decision == "clear":
            with self._lock:  # no text pixels: the box is really gone
                return None if self._stop.is_set() else committer.clear()
        with frames.mutex:
            following = frames.queue[0] if frames.queue else None
        if following and following[0] == "read" and _revealing(mask, following[2]):
            return None  # a later frame shows more of the same line
        began = time.perf_counter()
        subtitle = read(frame)
        latency = round((time.perf_counter() - began) * 1000)
        with self._lock:
            if self._stop.is_set():
                return None  # a frame read after Stop is never saved
            self._status.update(reads=self._status["reads"] + 1, last_text=subtitle.text,
                                last_seen=datetime.now(UTC).isoformat(), latency_ms=latency)
            return committer.offer(subtitle, seen)  # an empty read keeps the dedup state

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
