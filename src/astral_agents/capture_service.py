"""A process-owned capture worker: browser reruns only observe its status."""
from __future__ import annotations

import contextlib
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
from astral_agents.screen_owner import (
    caption_region,
    covering_program,
    game_window,
    subtitle_region,
)
from astral_agents.subtitles import (
    RECHECKS,
    RULED,
    FrameGate,
    LineCommitter,
    caption,
    cut_off,
    dialogue_rule,
    extends,
    grab,
    layout,
    read_subtitle,
    screen,
    shared_ocr_engine,
    spoken,
    words_mask,
)

LOCK_RETRIES, LOCK_RETRY_WAIT = 5, 0.1
# Frames waiting for OCR (about 1 MB each). OCR takes 1-2 s while the game runs, so a
# player clicking through lines quickly gets ahead of it; the sampler keeps looking and
# the reader catches up when they slow down. A full queue makes the sampler wait.
BACKLOG = 48
# After Stop, frames already seen are still read for this long: they are lines the player
# saw. Clicking through twice a second on a busy scene can queue 40 frames at about 0.8 s
# of single-thread OCR each. Stop does not block the page (it shows the frames left);
# close() (quitting) waits 5 s and drops what is left.
DRAIN = 30.0
GRAB_GIVE_UP = 60.0  # seconds of screen grabs failing in a row before capture stops with an error
FOLLOW_EVERY = 1.0  # seconds between looks at where the game window is (an auto profile)
# A dialogue is on screen from this share of its hairline (see ``dialogue_rule``), and until
# it has been gone this long: camera cuts hide it for 0.8-2.8 s, a real pause is 8 s or more.
# A moving scene looks like a player clicking through lines: up to a third of the OCR in the
# second live playtest went to scenery, and none of the 241 such frames checked held any
# text. So once this hairline has been seen, a line gone after one sample is read only if it
# may have been there (651 of 654 frames of dialogue have it, in one of its two layouts).
UNRULED, DIALOGUE_LINGERS = 0.5, 4.0


def _people():
    try:
        from astral_agents.lore import default_lore

        return default_lore().people()
    except Exception:  # a broken lore file must not stop capture
        return set()


def _refresh(frames, frame, mask, serial):
    """Swap the newest queued frame for a fuller one of the same line, if OCR has not
    taken it yet: while the reader is behind, a reveal's last characters cost nothing."""
    with frames.mutex:
        if frames.queue and frames.queue[-1][0] in ("read", "maybe") and frames.queue[-1][4] == serial:
            last = frames.queue[-1]
            frames.queue[-1] = (last[0], frame, mask, last[3], serial)
            return True
    return False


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


def capture_error(exc) -> str:
    """Why capture stopped, as one sentence the player can act on; the exception goes to the log."""
    if sys.stderr:
        print(f"capture stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
    if isinstance(exc, ImportError):
        return "缺少识别组件：重新运行一次安装命令就能补上，故事不会丢。"
    text = f"{type(exc).__name__} {exc}".casefold()
    if any(word in text for word in ("download", "urlopen", "connection", "timed out", "timeout", "http")):
        return "文字识别模型还没下载下来：联网后点这里重试。"
    if any(word in text for word in ("screenshot", "bitblt", "getdibits", "gdi")):
        return "一直截不到游戏画面：切回游戏后点这里重试。"
    return "采集意外停止了：点这里重试，一直不行就关掉悬浮助手再打开。"


class CaptureService:
    """Sample the subtitle region cheaply and run OCR only when the text changed.

    Every ``profile.interval`` seconds: check the region still shows the game, grab
    it (a few ms), compare its bright-text mask with the last sample, and OCR only a
    settled, new frame (~1 s). ``grab``/``read`` are injectable for tests.
    """

    def __init__(self, database: Path, grab_frame=None, read_frame=None, region_blocker=None, owner="工作室",
                 choices=None, locate_game=None, grab_caption=None):
        self.store = StoryStore(database)
        self.owner = owner
        self._process_lock = ProcessLock(Path(f"{database}.capture.lock"))
        self._grab = grab_frame
        self._grab_caption = grab_caption  # the strip under it where cut-scenes print their captions
        self._read = read_frame
        # The dialogue options: the real screen unless tests pass their own (see ScreenChoices).
        self._choices = choices
        # Real capture checks what the region shows; injected test grabbers opt in explicitly.
        self._region_blocker = region_blocker or (None if grab_frame else covering_program)
        # Where the game window is, for a profile that finds the subtitles itself.
        self._locate = locate_game or (None if grab_frame else game_window)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread = None
        self._live = None  # (committer, profile, timeline) while capturing, for flush()
        self._status = {"state": "stopped", "frames": 0, "reads": 0, "saved": 0,
                        "last_text": "", "last_node": None, "last_seen": None,
                        "latency_ms": 0, "error": "", "timeline": "", "blocker": "", "backlog": 0,
                        "region": None, "dialogue": False}
        self._ruled = None  # when the dialogue's hairline was last seen
        self._fuller = None  # (frame, mask, seen, serial): the line read last, with more of it printed

    def status(self):
        with self._lock:
            return dict(self._status)

    def _note_dialogue(self, frame, now):
        """Whether a dialogue is on screen. Camera cuts drop the hairline for up to 3 s."""
        if frame is not None and dialogue_rule(frame) > RULED:
            self._ruled = now
        self._status["dialogue"] = self._ruled is not None and now - self._ruled < DIALOGUE_LINGERS

    def where(self, profile: CaptureProfile):
        """(subtitle region, game window) for this profile now. An auto profile without a
        game window on screen gives (None, None); one framed by hand gives its numbers."""
        if not (profile.auto and self._locate):
            return profile.region(), None
        window = self._locate(profile.game_processes() or ["StarRail.exe"])
        return (subtitle_region(window), window) if window else (None, None)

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
                raise ValueError(f"「{self.remote_owner() or '另一个窗口'}」正在记录这个故事库，"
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

    def flush(self):
        """Save the line the reader is holding back now, so a note added to the story
        (a screen read) lands after it rather than before it."""
        with self._lock:
            if self._live:
                committer, profile, timeline = self._live
                done = committer.flush()
                if done:
                    self._commit(done, profile, timeline)

    def _run(self, profile, timeline):
        committer = None
        failed = []
        frames = queue.Queue(maxsize=BACKLOG)
        reader = None
        shooter_box = [None]

        def close_shooter():
            s, shooter_box[0] = shooter_box[0], None
            if s is not None:
                with contextlib.suppress(Exception):
                    s.close()

        def grab_region(box):
            if shooter_box[0] is None:
                shooter_box[0] = screen()
            try:
                return grab(box, shooter_box[0])
            except Exception:
                close_shooter()
                raise

        try:
            # Do not duplicate the last visible subtitle after pausing/restarting.
            previous = self.store.setting("capture_last", {})
            committer = LineCommitter(previous.get("text", "") if previous.get("timeline") == timeline else "",
                                      speakers=profile.cast.split("，"), people=_people())
            gate = FrameGate()
            engine = None if self._read else shared_ocr_engine()
            if self._read:
                read = self._read
            else:
                def read(frame):
                    return read_subtitle(frame, engine, profile.confidence)

            def bind(region, window):
                """What depends on where the subtitles are: the grab and the options' layout."""
                choices = self._choices
                if choices is None and profile.choices and not self._grab and region:
                    choices = ScreenChoices(region, engine, window, grab_region=grab_region)
                below = self._grab_caption
                if window and not self._grab:
                    below = below or (lambda: grab_region(caption_region(window)))
                return ((self._grab or (lambda: grab_region(region))), below, choices,
                        ChoiceWatch(choices.layout) if choices else None)

            region, window = self.where(profile)
            grab_frame, below, choices, watch = bind(region, window)
            looked = time.monotonic()
            with self._lock:
                self._live = (committer, profile, timeline)
                if not self._stop.is_set():
                    self._status["state"] = "running"
            games = profile.game_processes()
            reader = threading.Thread(target=self._read_loop,
                                      args=(frames, read, committer, profile, timeline, failed, choices),
                                      name="whatif-ocr", daemon=True)
            reader.start()
            last = None  # the previous sample: a line seen only there is read from it
            failing = choices_failing = None  # since when grabs have kept failing
            while not self._stop.is_set():
                started = time.monotonic()
                if region is None or (self._locate and profile.auto and started - looked >= FOLLOW_EVERY):
                    # An auto profile follows the game window: it opens, moves, changes size.
                    looked = started
                    found, found_window = self.where(profile)
                    if found != region:
                        region, window = found, found_window
                        grab_frame, below, choices, watch = bind(region, window)
                        gate.reset()
                        last = None
                        with self._lock:
                            self._fuller = None
                if region is None:  # the game is not open (or minimised) yet
                    with self._lock:
                        if self._stop.is_set():
                            break
                        self._status.update(state="waiting", blocker="")
                        self._note_dialogue(None, started)
                    failing = choices_failing = None
                    self._stop.wait(FOLLOW_EVERY)
                    continue
                # Single-screen play: when the browser covers the subtitles, OCR would
                # read the web page. Skip the frame (and its OCR cost) until the game shows.
                blocker = self._region_blocker(region, games) if self._region_blocker else None
                with self._lock:
                    if self._stop.is_set():
                        break
                    self._status.update(state="paused" if blocker else "running", blocker=blocker or "",
                                        region=region)
                    if blocker:
                        self._note_dialogue(None, started)
                        self._fuller = None
                if blocker:
                    gate.reset()
                    last = None
                    failing = choices_failing = None  # "keeps failing" counts only while capture runs
                    if watch:
                        watch.reset()
                    self._stop.wait(profile.interval)
                    continue
                try:
                    frame = grab_frame()
                except Exception:
                    # BitBlt fails for a moment while Windows shows the UAC desktop or the game
                    # switches display mode (four times in ten minutes of real play): skip the
                    # sample. Only a screen that stays unreadable ends capture with an error.
                    # A failed grab says nothing about the screen: keep the gate and the last
                    # sample, or a line seen once just before it would be lost.
                    failing = failing or time.monotonic()
                    if time.monotonic() - failing > GRAB_GIVE_UP:
                        raise
                    self._stop.wait(profile.interval)
                    continue
                failing = None
                frame = self._with_caption(frame, below, window, games)
                mask, rows = words_mask(frame)
                serial, decision = gate.serial, gate.check(mask, rows)
                seen = time.monotonic()
                shown = (frame, mask, seen)
                if decision == "glimpse" and self._ruled is not None and spoken(last[0]) < UNRULED:
                    decision = None  # running about, not clicking through lines (see RULED)
                fuller = None
                with self._lock:
                    if gate.fuller:
                        self._fuller = (*shown, serial)
                    elif decision:  # that line is gone, or this frame takes over from it
                        fuller, self._fuller = self._fuller if decision != "refresh" else None, None
                if decision == "glimpse":  # the previous sample's line is gone: read that sample
                    decision, (frame, mask, seen) = "read", last
                if decision == "refresh":
                    # Swap it for the line's frame still waiting for OCR (free), or queue it
                    # for the reader to read only if that frame read cut off or empty.
                    decision = None if _refresh(frames, frame, mask, gate.serial) else "maybe"
                    gate.refreshed(mask)
                with self._lock:
                    self._status["frames"] += 1
                    self._note_dialogue(shown[0], started)
                # A reply the player just picked comes before the line answering it.
                ended = None
                if watch:
                    try:
                        ended = watch.check(choices.grab(), choices.pointer())
                        choices_failing = None
                    except Exception:  # options are extra: a failing grab must not stop the subtitles
                        choices_failing = choices_failing or time.monotonic()
                        if time.monotonic() - choices_failing > GRAB_GIVE_UP:
                            watch = None  # it keeps failing: subtitles go on without options
                        # Otherwise keep the options already on record, as the subtitle gate
                        # does: a failed grab says nothing about the screen.
                for item in ((("maybe", *fuller),) if fuller else ()) + (
                        (("choice", ended, choices, seen, None),) if ended else ()) + (
                        ((decision, frame, mask, seen, gate.serial),) if decision else ()):
                    while not self._stop.is_set():
                        try:
                            frames.put(item, timeout=0.2)
                            break
                        except queue.Full:
                            continue
                last = shown
                with self._lock:
                    self._status["backlog"] = frames.qsize()
                self._stop.wait(max(0.0, profile.interval - (time.monotonic() - started)))
        except Exception as exc:
            failed.append(exc)
        finally:
            close_shooter()
            self._stop.set()
            if reader:
                reader.join()
            with self._lock:
                self._live = self._ruled = self._fuller = None
                self._status["dialogue"] = False
                try:
                    # The line on screen when Stop was pressed (or before a failure) was read: keep it.
                    done = committer.flush() if committer else None
                    if done:
                        self._commit(done, profile, timeline)
                except Exception as exc:
                    failed.append(exc)
                finally:
                    if failed:
                        self._status.update(state="error", backlog=0, error=capture_error(failed[0]))
                    else:
                        self._status.update(state="stopped", backlog=0)
                    self._process_lock.release()

    def _with_caption(self, frame, below, window, games):
        """The box as grabbed, or in its place the caption a cut-scene prints across its lower
        edge. An extra: whatever goes wrong down there leaves the dialogue as it is."""
        if below is None or layout(frame):
            return frame
        try:
            found = caption(below(), frame.shape)
            if found is not None and window and self._region_blocker and self._region_blocker(
                    caption_region(window), games):
                return frame  # something else covers that strip
        except Exception:
            return frame
        return frame if found is None else found

    def _read_loop(self, frames, read, committer, profile, timeline, failed, choices=None):
        """OCR queued frames in order; save lines as the committer releases them. After
        Stop, the frames already seen are still read, for up to ``DRAIN`` seconds."""
        deadline = None
        unsettled = {"serial": None, "left": 0}  # the line last read cut off or empty
        try:
            while True:
                if self._stop.is_set():
                    deadline = deadline or time.monotonic() + DRAIN
                    if failed or frames.empty() or time.monotonic() > deadline:
                        break
                try:
                    item = frames.get(timeout=profile.interval)
                except queue.Empty:
                    item = None
                if item and item[0] == "choice":
                    self._read_choice(item[1], item[2] or choices, committer, profile, timeline)
                    item = None
                if item is None and frames.empty():
                    item = self._last_look(committer, unsettled, time.monotonic())
                done = self._read_one(item, frames, read, committer, unsettled) if item else None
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
            if not choice:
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

    def _last_look(self, committer, unsettled, now):
        """What to read once more before a line that stops mid-sentence is saved: the last two or
        three characters change too few pixels to be offered as "maybe" ("冒充「" was saved while
        "冒充「神明」。" stood there for five seconds, second live playtest)."""
        with self._lock:
            fuller = self._fuller
            if not fuller or not committer.half(now) or unsettled["serial"] != fuller[3]:
                return None
            self._fuller = None
        unsettled["left"] = max(1, unsettled["left"])
        return ("maybe", *fuller)

    def _read_one(self, item, frames, read, committer, unsettled):
        decision, frame, mask, seen, serial = item
        if decision == "clear":
            with self._lock:  # no text pixels: the box is really gone
                return committer.clear()
        if decision == "maybe":  # a small settled change: worth OCR only if the line was not read in full
            if unsettled["serial"] != serial or unsettled["left"] <= 0:
                return None
            unsettled["left"] -= 1
        with frames.mutex:
            following = frames.queue[0] if frames.queue else None
        if following and following[0] == "read" and extends(mask, following[2]):
            return None  # a later frame shows more of the same line: this one is half of it
        began = time.perf_counter()
        subtitle = read(frame)
        latency = round((time.perf_counter() - began) * 1000)
        if not subtitle.line or cut_off(subtitle.line):
            # A paused reveal (its last characters may follow), or a box still fading in
            # (text pixels there, nothing readable yet): read what settles next, a few times.
            if unsettled["serial"] != serial:
                unsettled.update(serial=serial, left=RECHECKS)
        else:
            unsettled.update(serial=serial, left=0)
        with self._lock:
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


def replay_session(times, frame_at, read_frame=None, tail=2.0):
    """Play recorded subtitle frames through the real capture service, frame ``i`` on
    "screen" from ``times[i]`` seconds, then press Stop the way a player would; return
    ``(saved lines, status, peak backlog)``.

    A frame-by-frame replay checks layout rules; this checks what only shows when the
    gate, the reader queue and the committer run together at the player's pace (a half
    line saved because its last characters were never read, two lines glued together).
    """
    import bisect
    import tempfile

    clock = {}

    def grab():  # the frame on "screen" now; the first sample starts the playback
        start = clock.setdefault("start", time.monotonic())
        return frame_at(max(0, bisect.bisect_right(times, time.monotonic() - start) - 1))

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        service = CaptureService(Path(folder) / "replay.sqlite", grab_frame=grab, read_frame=read_frame)
        peak = 0

        def watch(until):
            nonlocal peak
            while until():
                peak = max(peak, service.status()["backlog"])
                time.sleep(0.1)

        try:
            service.start(CaptureProfile(cast="开拓者", interval=0.25))
            watch(lambda: "start" not in clock or time.monotonic() - clock["start"] < times[-1] + tail)
            service.stop()
            deadline = time.monotonic() + DRAIN + 5
            watch(lambda: service.running and time.monotonic() < deadline)  # what is queued is still read
        finally:
            service.close()
        lines = [node["content"] for node in service.store.nodes()]
        return lines, service.status(), peak
