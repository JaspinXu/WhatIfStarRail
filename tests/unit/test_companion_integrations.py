import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from astral_agents.capture_service import CaptureService, _revealing
from astral_agents.companion import StoryStore
from astral_agents.companion_models import CaptureProfile, CharacterCard, IngestEvent
from astral_agents.screen_owner import covering_program, probe_points, region_owners
from astral_agents.subtitles import Subtitle


def event(**overrides):
    return IngestEvent(**({"source": "test", "timeline": "one", "event_id": "001",
                          "title": "开局", "text": "三月七：出发吧。", "cast": "三月七"} | overrides))


def test_ingest_idempotency_conflict_and_timeline_isolation(tmp_path):
    store = StoryStore(tmp_path / "story.sqlite")
    one, created = store.ingest(event())
    assert created
    assert store.ingest(event()) == (one, False)
    with pytest.raises(ValueError):
        store.ingest(event(text="冲突内容"))
    two, _ = store.ingest(event(event_id="002", text="下一句"))
    separate, _ = store.ingest(event(event_id="003", timeline="two"))
    assert [n["id"] for n in store.lineage(two)] == [one, two]
    assert len(store.lineage(separate)) == 1
    assert len(store.nodes()) == 3


def test_concurrent_delivery_creates_one_node(tmp_path):
    store = StoryStore(tmp_path / "concurrent.sqlite")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: store.ingest(event()), range(8)))
    assert sum(created for _, created in results) == 1
    assert len({node_id for node_id, _ in results}) == 1


def test_archive_import_remaps_ids_and_preserves_chat(tmp_path):
    store = StoryStore(tmp_path / "archive.sqlite")
    root = store.add("开局", "选择", "三月七")
    leaf = store.add("分支", "留下", "三月七", "fork", root)
    store.chat(leaf, "三月七", "为什么", "因为你还在这里")
    imported = store.import_archive(store.export(leaf))
    assert imported != leaf
    assert len(store.nodes()) == 4
    assert store.lineage(imported)[0]["id"] != root
    assert store.chats(imported, "三月七")[0]["answer"] == "因为你还在这里"


@pytest.mark.parametrize("corrupt", ["duplicate", "cycle", "dangling", "chat", "version"])
def test_import_rejects_invalid_graph_without_partial_writes(tmp_path, corrupt):
    store = StoryStore(tmp_path / "invalid.sqlite")
    root = store.add("开局", "选择", "三月七")
    data = json.loads(store.export(root))
    if corrupt == "duplicate":
        data["nodes"].append(data["nodes"][0])
    elif corrupt in {"cycle", "dangling"}:
        data["nodes"][0]["parent"] = root if corrupt == "cycle" else "missing"
    elif corrupt == "chat":
        data["chats"] = [{"node": "missing", "actor": "三月七", "question": "?", "answer": "!"}]
    else:
        data["version"] = 99
    with pytest.raises(ValueError):
        store.import_archive(json.dumps(data))
    assert len(store.nodes()) == 1


def test_settings_and_cards_persist(tmp_path):
    path = tmp_path / "settings.sqlite"
    store = StoryStore(path)
    profile = CaptureProfile(left=-1500, cast="三月七, 丹恒")
    store.save_setting("capture_profile", profile.model_dump())
    store.save_card(CharacterCard(name="丹恒", voice="简短、克制"))
    reopened = StoryStore(path)
    assert reopened.setting("capture_profile")["left"] == -1500
    assert reopened.cards()[0]["voice"] == "简短、克制"


REGION = {"left": 230, "top": 756, "width": 1459, "height": 259}


def test_probe_points_stay_inside_the_region():
    points = probe_points(REGION)
    assert len(points) == 5
    assert points[0] == (230 + 1459 // 2, 756 + 259 // 2)
    for x, y in points:
        assert 230 <= x < 230 + 1459
        assert 756 <= y < 756 + 259


def test_covering_program_blocks_only_when_another_program_shows():
    def owners_of(*names):
        return lambda region: list(names)

    games = ["StarRail.exe"]
    assert covering_program(REGION, games, owners_of(*["StarRail.exe"] * 5)) is None
    # Case-insensitive, and any other program anywhere in the region blocks.
    assert covering_program(REGION, games, owners_of("starrail.EXE")) is None
    assert covering_program(REGION, games, owners_of("StarRail.exe", "msedge.exe")) == "msedge.exe"
    assert covering_program(REGION, games, owners_of("chrome.exe")) == "chrome.exe"
    # Unknown owners (other OS, failed call) and an empty game list never block.
    assert covering_program(REGION, games, lambda region: None) is None
    assert covering_program(REGION, [], owners_of("chrome.exe")) is None


@pytest.mark.skipif(sys.platform != "win32", reason="Win32 window probing")
def test_region_owners_calls_win32_without_raising():
    owners = region_owners(REGION)
    assert owners is None or all(name.lower().endswith(".exe") for name in owners)


def test_capture_profile_parses_game_processes():
    profile = CaptureProfile(game_process=" StarRail.exe，云·星穹铁道.exe;  ")
    assert profile.game_processes() == ["StarRail.exe", "云·星穹铁道.exe"]
    assert CaptureProfile(game_process="").game_processes() == []
    # Profiles saved before the field existed keep working and check for the game.
    legacy = CaptureProfile.model_validate({"left": 0, "top": 0, "width": 800, "height": 200})
    assert legacy.game_processes() == ["StarRail.exe"]


LINES = {1: Subtitle("三月七", "出发吧。"), 2: Subtitle("丹恒", "该走了。"), 3: Subtitle("", "列车驶离了站台。")}


def frame(line):
    """A synthetic subtitle region: line 0 is an empty box, others a white block of their own width."""
    image = np.zeros((40, 100, 3), np.uint8)
    image[10:30, :12 * line] = 255
    image[0, 0] = line  # too dark to count as text; tells the fake OCR which line this is
    return image


class Screen:
    """Plays a script of lines, one per sample, then keeps showing the last one."""

    def __init__(self, *script):
        self.script = list(script)
        self.samples = 0

    def __call__(self):
        self.samples += 1
        return frame(self.script.pop(0) if len(self.script) > 1 else self.script[0])


def wait_until(condition, timeout=6):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(.02)
    return False


def fast_profile():
    return CaptureProfile(interval=.25, cast="开拓者")


def test_worker_reads_each_line_once_and_saves_it(tmp_path, monkeypatch):
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    reads = []

    def read(image):
        reads.append(int(image[0, 0, 0]))
        return LINES.get(reads[-1], Subtitle())

    service = CaptureService(tmp_path / "lines.sqlite", Screen(1, 1, 1, 1, 2, 2, 2, 0, 0, 3), read)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 3)
        nodes = service.store.nodes()
        assert [n["content"] for n in nodes] == [LINES[1].text, LINES[2].text, LINES[3].text]
        assert "三月七" in nodes[0]["cast"] and "丹恒" in nodes[1]["cast"]
        # The gate reads a settled frame once, however long it stays on screen.
        assert reads == [1, 2, 3]
        with pytest.raises(ValueError):
            service.start(fast_profile())
    finally:
        service.close()


class Clock:
    """Shows each line for ``step`` seconds of wall time, however often it is sampled."""

    def __init__(self, step, *script):
        self.step, self.script, self.started = step, script, None

    def __call__(self):
        import time

        now = time.monotonic()
        self.started = self.started or now
        line = self.script[min(int((now - self.started) / self.step), len(self.script) - 1)]
        image = np.zeros((40, 100, 3), np.uint8)
        if line:
            image[10:30, 24 * line: 24 * line + 20] = 255  # each line in its own place
        image[0, 0] = line
        return image


def test_lines_clicked_through_faster_than_ocr_are_all_saved(tmp_path, monkeypatch):
    import time

    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)

    def read(image):
        time.sleep(.9)  # OCR while the game runs: slower than the player clicks
        return LINES[int(image[0, 0, 0])]

    service = CaptureService(tmp_path / "fast.sqlite", Clock(.75, 1, 2, 3, 0), read)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 3, timeout=12)
        assert [n["content"] for n in service.store.nodes()] == [LINES[n].text for n in (1, 2, 3)]
    finally:
        service.close()


def test_a_frame_the_typewriter_is_still_printing_is_skipped_when_a_fuller_one_waits():
    line = np.zeros((10, 40), bool)
    line[2:8, :10] = True
    more = line.copy()
    more[2:8, 10:20] = True
    other = np.zeros((10, 40), bool)
    other[2:8, 22:30] = True
    assert _revealing(line, more)
    assert not _revealing(more, line) and not _revealing(line, other) and not _revealing(line, line)


def test_worker_never_saves_a_frame_read_after_stop(tmp_path):
    entered, release = threading.Event(), threading.Event()

    def read(image):
        line = int(image[0, 0, 0])
        if line == 2:
            entered.set()
            assert release.wait(4)
        return LINES[line]

    service = CaptureService(tmp_path / "worker.sqlite", Screen(1, 1, 2), read)
    try:
        service.start(fast_profile())
        assert entered.wait(4)
        service.stop()
        release.set()
        service.close()
        assert service.status()["state"] == "stopped"
        # Line 1 was fully on screen before Stop and is kept; the in-flight read is not.
        assert [n["content"] for n in service.store.nodes()] == [LINES[1].text]
    finally:
        release.set()
        service.close()


def test_worker_errors_are_observable(tmp_path):
    def read(image):
        raise RuntimeError("unavailable")

    service = CaptureService(tmp_path / "failure.sqlite", Screen(1), read)
    service.start(fast_profile())
    assert wait_until(lambda: service.status()["state"] == "error")
    assert "RuntimeError" in service.status()["error"]
    assert service.store.nodes() == []


def test_worker_pauses_while_the_region_shows_another_program(tmp_path):
    blocked = threading.Event()
    blocked.set()
    screen = Screen(1)

    def blocker(region, games):
        return "msedge.exe" if blocked.is_set() else None

    service = CaptureService(tmp_path / "paused.sqlite", screen, lambda image: LINES[1], blocker)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["state"] == "paused")
        status = service.status()
        assert status["blocker"] == "msedge.exe"
        assert status["frames"] == 0 and screen.samples == 0
        assert service.running

        blocked.clear()
        assert wait_until(lambda: service.status()["reads"] == 1)
        assert service.status()["state"] == "running"
        assert service.status()["blocker"] == ""
        service.stop()
        service.close()
        assert len(service.store.nodes()) == 1
    finally:
        service.close()


def test_worker_does_not_repeat_the_last_line_after_restart(tmp_path, monkeypatch):
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    service = CaptureService(tmp_path / "restart.sqlite", Screen(1), lambda image: LINES[1])
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 1)
        service.close()
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["reads"] == 1)
        service.close()
        assert len(service.store.nodes()) == 1
    finally:
        service.close()


def test_start_releases_the_process_lock_when_setup_fails(tmp_path, monkeypatch):
    service = CaptureService(tmp_path / "leak.sqlite", Screen(1), lambda image: LINES[1])
    other = CaptureService(tmp_path / "leak.sqlite", Screen(1), lambda image: LINES[1])
    monkeypatch.setattr(service.store, "save_setting", lambda *a, **k: (_ for _ in ()).throw(OSError("disk")))
    with pytest.raises(OSError):
        service.start(fast_profile())
    assert other.remote_owner() == ""  # the lock is free, not "another window"
    try:
        other.start(fast_profile())
        assert other.running
    finally:
        other.close()


def test_start_retries_while_another_process_probes_the_lock(tmp_path, monkeypatch):
    service = CaptureService(tmp_path / "probe.sqlite", Screen(1), lambda image: LINES[1])
    real, calls = service._process_lock.acquire, []

    def flaky():
        calls.append(1)
        return len(calls) > 2 and real()

    monkeypatch.setattr(service._process_lock, "acquire", flaky)
    try:
        service.start(fast_profile())
        assert len(calls) == 3
    finally:
        service.close()


def test_legacy_capture_profile_interval_is_migrated_once():
    legacy = CaptureProfile.model_validate({"left": 0, "top": 0, "width": 800, "height": 200, "interval": 2.0})
    assert legacy.interval == 0.25
    # Gate 2 profiles left on that version's 0.5 s default look twice as often now.
    assert CaptureProfile.model_validate({"interval": 0.5, "gate": 2}).interval == 0.25
    assert CaptureProfile.model_validate({"interval": 1.0, "gate": 2}).interval == 1.0
    saved = CaptureProfile(interval=1.5).model_dump()
    assert CaptureProfile.model_validate(saved).interval == 1.5  # new profiles are not re-migrated
    assert CaptureProfile.model_validate({**saved, "interval": 10}).interval == 2.0  # clamped to the slider


def test_click_through_overlays_are_skipped_in_the_window_walk():
    from astral_agents.screen_owner import click_through

    assert click_through(0x80000 | 0x20 | 0x8)
    assert not click_through(0x80000) and not click_through(0x20) and not click_through(0)


def test_covering_windows_get_names_players_know():
    from astral_agents.screen_owner import friendly_name

    assert friendly_name("WindowsTerminal.exe") == "终端"
    assert friendly_name("explorer.exe") == "桌面或文件夹窗口"
    assert friendly_name("SomeTool.exe") == "SomeTool"
    assert friendly_name("") == ""
