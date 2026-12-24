import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from astral_agents.capture_service import CaptureService, replay_session
from astral_agents.companion import StoryStore
from astral_agents.companion_models import CaptureProfile, CharacterCard, IngestEvent
from astral_agents.screen_owner import covering_program, probe_points, region_owners
from astral_agents.subtitles import Subtitle, dialogue_rule, extends, layout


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
    assert len(points) == 15 == len(set(points))
    assert points[0] == (230 + 1459 // 2, 756 + 259 // 2)
    for x, y in points:
        assert 230 <= x < 230 + 1459
        assert 756 <= y < 756 + 259


def test_a_window_over_only_the_top_strip_is_still_seen():
    # Real play: a launcher window covered x 450-1470 of the region's top 75 px, between
    # the old probes at 10% from the corners, and its ad text was saved as a line.
    hits = [p for p in probe_points(REGION) if 450 <= p[0] < 1470 and 756 <= p[1] < 756 + 75]
    assert hits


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


def test_the_subtitle_box_is_found_from_the_game_window():
    from astral_agents.screen_owner import subtitle_region

    # The box a player framed by hand on a 1920x1080 screen.
    assert subtitle_region({"left": 0, "top": 0, "width": 1920, "height": 1080}) == {
        "left": 230, "top": 756, "width": 1459, "height": 259}
    # A window on a second monitor: the same box, moved with it.
    window = subtitle_region({"left": 2000, "top": 100, "width": 1280, "height": 720})
    assert window == {"left": 2000 + 154, "top": 100 + 504, "width": 973, "height": 173}
    # Ultrawide: the dialogue stays in the middle 16:9 of the picture.
    wide = subtitle_region({"left": 0, "top": 0, "width": 2560, "height": 1080})
    assert wide["left"] == 320 + 230 and wide["width"] == 1459


def test_new_profiles_find_the_subtitles_and_old_ones_keep_their_frame():
    assert CaptureProfile().auto is True
    assert CaptureProfile.model_validate({}).auto is True
    framed = CaptureProfile.model_validate({"left": 230, "top": 756, "width": 1459, "height": 259, "gate": 3})
    assert framed.auto is False and framed.region()["left"] == 230
    assert CaptureProfile.model_validate(CaptureProfile().model_dump()).auto is True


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


def wait_until(condition, timeout=30):
    """Generous on purpose: it returns as soon as the condition holds (a few seconds here), but a
    busy CI runner has stalled for over 6 s. 150 runs under 48-way load never lost a line."""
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
        assert wait_until(lambda: service.status()["saved"] == 3), [n["content"] for n in service.store.nodes()]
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



def test_a_screen_grab_that_fails_for_a_moment_does_not_stop_capture(tmp_path, monkeypatch):
    # BitBlt fails while Windows shows the UAC desktop or a game switches display mode:
    # seen four times in ten minutes of real play. Skip those samples and carry on.
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    clock = Clock(.75, 1, 2, 2)
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] in {2, 3, 7}:
            raise OSError("BitBlt: 系统找不到指定的文件。")
        return clock()

    service = CaptureService(tmp_path / "flaky.sqlite", flaky, lambda image: LINES[int(image[0, 0, 0])])
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 2)
        assert service.status()["state"] == "running" and not service.status()["error"]
    finally:
        service.close()


def dialogue(height=259, width=1459, end=.983):
    """The subtitle box during a dialogue: a hairline under the speaker's name, a bright scene behind."""
    image = np.linspace(60, 200, width, dtype=np.uint8)[None, :, None].repeat(height, 0).repeat(3, 2)
    image[round(height * 93 / 259), round(width * .018):round(width * end)] += 25
    return image


def test_a_dialogue_is_known_by_its_hairline(tmp_path):
    for size in ((259, 1459), (173, 973), (518, 2918)):  # 1080p, 720p, 4K
        assert dialogue_rule(dialogue(*size)) > .95
        assert dialogue_rule(dialogue(*size, end=.4)) < .5  # the edge of a table, not the line
        assert dialogue_rule(np.zeros((*size, 3), np.uint8)) == 0
    assert dialogue_rule(np.zeros((8, 8, 3), np.uint8)) == 0

    service = CaptureService(tmp_path / "rule.sqlite", lambda: None, lambda image: Subtitle())
    seen = []
    for frame, now in ((None, 0), (dialogue(), 10), (np.zeros((259, 1459, 3), np.uint8), 12.8), (None, 13.9), (None, 14)):
        service._note_dialogue(frame, now)
        seen.append(service.status()["dialogue"])
    assert seen == [False, True, True, True, False]  # a camera cut hides the line for up to 2.8 s


def test_scenery_rushing_past_is_not_read(tmp_path, monkeypatch):
    # Every sample of a moving scene looks like a line replaced before it held still.
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    reads, frames, talk = [], [], dialogue()
    talk[106:130, 500:900] = 255
    for n in range(8):  # bright shapes that never hold still
        scene = np.zeros((259, 1459, 3), np.uint8)
        scene[40:200, 150 * n:150 * n + 140] = 250
        frames.append(scene)
    script = [talk] * 3 + frames + [talk] * 3

    def read(image):
        reads.append(bool(dialogue_rule(image) > .75))
        return LINES[1]

    service = CaptureService(tmp_path / "scenery.sqlite", lambda: script.pop(0) if len(script) > 1 else script[0], read)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: len(script) == 1 and service.status()["saved"])
        assert reads and all(reads)
    finally:
        service.close()


def test_capture_says_when_a_dialogue_is_on_screen(tmp_path):
    service = CaptureService(tmp_path / "dialogue.sqlite", dialogue, lambda image: Subtitle())
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["dialogue"])
    finally:
        service.close()
    assert service.status()["dialogue"] is False


def test_lines_clicked_through_faster_than_ocr_are_all_saved(tmp_path, monkeypatch):
    import time

    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)

    def read(image):
        time.sleep(.9)  # OCR while the game runs: slower than the player clicks
        return LINES[int(image[0, 0, 0])]

    service = CaptureService(tmp_path / "fast.sqlite", Clock(.75, 1, 2, 3, 0), read)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 3)
        assert [n["content"] for n in service.store.nodes()] == [LINES[n].text for n in (1, 2, 3)]
    finally:
        service.close()


def typed(marker, width):
    """A line as wide as it is typed out (4 and 5 are the same one). Each line has a gap of its
    own, as glyphs do: without it a longer line contained the one before it, which was then
    skipped as a half-typed frame whenever the machine stalled for 0.2 s."""
    image = np.zeros((40, 100, 3), np.uint8)
    image[10:30, :width] = 255
    gap = {1: 4, 4: 14, 5: 14}.get(marker, 30)
    image[10:30, gap:gap + 8] = 0
    image[0, 0] = marker
    return image


def test_a_fuller_frame_replaces_its_half_line_while_it_waits_for_ocr(tmp_path, monkeypatch):
    import time

    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    said = {1: LINES[1], 4: Subtitle("三月七", "我们去"), 5: Subtitle("三月七", "我们去观景车厢吧。"), 2: LINES[2]}
    # The typewriter paused on "我们去" and then printed two more characters: the mask moved
    # by less than NEW. OCR is busy with the line before, so the half line is still queued.
    script = [typed(1, 24)] * 2 + [typed(4, 50)] * 2 + [typed(5, 52)] * 2 + [typed(2, 90)]

    class Player:
        def __call__(self):
            return script.pop(0) if len(script) > 1 else script[0]

    def read(image):
        time.sleep(1.2)
        return said[int(image[0, 0, 0])]

    service = CaptureService(tmp_path / "typed.sqlite", Player(), read)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 3), [n["content"] for n in service.store.nodes()]
        assert [n["content"] for n in service.store.nodes()] == [said[n].text for n in (1, 5, 2)]
    finally:
        service.close()


@pytest.mark.parametrize("wait", [True, False])
def test_the_last_characters_are_looked_at_before_half_a_line_is_saved(tmp_path, monkeypatch, wait):
    # Second live playtest: "冒充「神明」。" stood on screen for five seconds and "冒充「" was saved,
    # because the last characters moved the mask by less than RECHECK. Read once more when the
    # line is about to be saved, or when the player clicks on before that.
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .6)
    said = {1: LINES[1], 4: Subtitle("三月七", "它们竟也能冒充「"), 5: Subtitle("三月七", "它们竟也能冒充「神明」。"), 2: LINES[2]}
    full = typed(5, 50)
    full[20:22, 60:62] = 255  # one more lit pixel of the mask: 0.1%
    script = [typed(1, 24)] * 2 + [typed(4, 50)] * 3 + [full] * (12 if wait else 2) + [typed(2, 90)]
    reads = []

    def read(image):
        reads.append(int(image[0, 0, 0]))
        return said[reads[-1]]

    service = CaptureService(tmp_path / "tail.sqlite", lambda: script.pop(0) if len(script) > 1 else script[0], read)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 3), [n["content"] for n in service.store.nodes()]
        assert [n["content"] for n in service.store.nodes()] == [said[n].text for n in (1, 5, 2)]
        assert reads == [1, 4, 5, 2]  # one extra look, and only for the line that stopped short
    finally:
        service.close()


def test_a_line_whose_first_frame_read_empty_is_read_again(tmp_path, monkeypatch):
    # The box fades in: its first still frame already holds most of the text pixels, but OCR
    # reads nothing in it; the clear frame after it differs by less than NEW, and it is gone
    # before that OCR finishes. Seen in both recordings, where whole lines were lost this way.
    import time

    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    said = {1: LINES[1], 4: Subtitle("", ""), 5: Subtitle("三月七", "我们去观景车厢吧。"), 2: LINES[2]}
    script = [typed(1, 24)] * 2 + [typed(4, 50)] * 2 + [typed(5, 52)] * 2 + [typed(2, 90)]

    class Player:
        def __call__(self):
            return script.pop(0) if len(script) > 1 else script[0]

    def read(image):
        marker = int(image[0, 0, 0])
        time.sleep(.8 if marker == 4 else 0)
        return said[marker]

    service = CaptureService(tmp_path / "faded.sqlite", Player(), read)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 3), [n["content"] for n in service.store.nodes()]
        assert [n["content"] for n in service.store.nodes()] == [said[n].text for n in (1, 5, 2)]
    finally:
        service.close()


def test_shimmer_on_a_line_read_in_full_costs_no_ocr(tmp_path, monkeypatch):
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    script = [typed(1, 24)] * 2 + [typed(1, 26)] * 3 + [typed(2, 90)] * 2
    reads = []

    class Player:
        def __call__(self):
            return script.pop(0) if len(script) > 1 else script[0]

    def read(image):
        reads.append(int(image[0, 0, 0]))
        return LINES[reads[-1]]

    service = CaptureService(tmp_path / "shimmer.sqlite", Player(), read)
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 2)
        assert reads == [1, 2]
    finally:
        service.close()


def spot(marker, start):
    image = np.zeros((40, 100, 3), np.uint8)
    image[10:30, start:start + 24] = 255
    image[0, 0] = marker
    return image


def test_lines_on_screen_for_one_sample_each_are_still_saved(tmp_path, monkeypatch):
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    said = {1: LINES[1], 2: LINES[2], 4: Subtitle("三月七", "走吧，去观景车厢。"), 5: LINES[3]}
    script = [spot(1, 0)] * 2 + [spot(2, 30), spot(4, 60)] + [spot(5, 10)] * 3

    class Player:
        def __call__(self):
            return script.pop(0) if len(script) > 1 else script[0]

    service = CaptureService(tmp_path / "quick.sqlite", Player(), lambda image: said[int(image[0, 0, 0])])
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 4)
        assert [n["content"] for n in service.store.nodes()] == [said[n].text for n in (1, 2, 4, 5)]
    finally:
        service.close()


def test_a_recorded_session_replays_through_the_whole_pipeline():
    script = [1, 1, 2, 2, 3, 3]
    lines, status, peak = replay_session([i * .3 for i in range(len(script))], lambda i: frame(script[i]),
                                         read_frame=lambda image: LINES[int(image[0, 0, 0])], tail=.5)
    assert lines == [LINES[n].text for n in (1, 2, 3)]
    assert status["state"] == "stopped" and peak >= 0


def test_a_frame_the_typewriter_is_still_printing_is_skipped_when_a_fuller_one_waits():
    line = np.zeros((10, 40), bool)
    line[2:8, :10] = True
    more = line.copy()
    more[2:8, 10:20] = True
    other = np.zeros((10, 40), bool)
    other[2:8, 22:30] = True
    assert extends(line, more)
    assert not extends(more, line) and not extends(line, other) and not extends(line, line)
    # Seen in a full-screen recording: scenery lit above the box in both frames, and a
    # longer next line whose glyphs overlap the short one at half resolution.
    band = np.zeros((10, 40), bool)
    band[0, :] = True
    short, longer = band.copy(), band.copy()
    short[4:8, 2:12:2] = True
    longer[4:8, 3:30:2] = True
    longer[4:8, 2:10:2] = True
    assert (short & ~longer).sum() <= 0.1 * short.sum()  # the old containment test was fooled
    assert not extends(short, longer)


def test_frames_seen_before_stop_are_still_read(tmp_path):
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
        # Both lines were on screen before Stop: the read in flight finishes and is kept.
        assert [n["content"] for n in service.store.nodes()] == [LINES[1].text, LINES[2].text]
    finally:
        release.set()
        service.close()


class BrokenChoices:
    """The options grab fails (a display change, a lost device context)."""

    def __init__(self):
        from astral_agents.choices import Layout

        self.layout = Layout({"left": 0, "top": 0, "width": 1920, "height": 1080})

    def grab(self):
        raise OSError("display changed")

    def pointer(self):
        return None


def test_a_failing_options_grab_leaves_subtitle_capture_running(tmp_path, monkeypatch):
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    service = CaptureService(tmp_path / "options.sqlite", Screen(1), lambda image: LINES[1], choices=BrokenChoices())
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["saved"] == 1)
        assert service.status()["state"] == "running"
    finally:
        service.close()


def test_flush_saves_the_held_line_now(tmp_path):
    service = CaptureService(tmp_path / "flush.sqlite", Screen(1), lambda image: LINES[1])
    try:
        service.start(fast_profile())
        assert wait_until(lambda: service.status()["reads"] == 1)
        assert service.store.nodes() == []  # held: it might still grow
        service.flush()
        assert [n["content"] for n in service.store.nodes()] == [LINES[1].text]
    finally:
        service.close()
    assert len(service.store.nodes()) == 1  # and not saved again at Stop


def test_a_failure_while_saving_at_stop_ends_in_error_and_frees_the_lock(tmp_path, monkeypatch):
    service = CaptureService(tmp_path / "stopping.sqlite", Screen(1), lambda image: LINES[1])
    service.start(fast_profile())
    assert wait_until(lambda: service.status()["reads"] == 1)

    def locked(event):
        raise RuntimeError("database is locked")

    monkeypatch.setattr(service.store, "ingest", locked)
    service.close()
    assert service.status()["state"] == "error"
    monkeypatch.undo()
    service.start(fast_profile())  # the process lock was released
    service.close()


def test_worker_errors_are_observable(tmp_path):
    def read(image):
        raise RuntimeError("unavailable")

    service = CaptureService(tmp_path / "failure.sqlite", Screen(1), read)
    service.start(fast_profile())
    assert wait_until(lambda: service.status()["state"] == "error")
    error = service.status()["error"]
    assert "RuntimeError" not in error and "重试" in error  # a next step for the player; the class goes to the log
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


def test_capture_waits_for_the_game_window_and_follows_it(tmp_path):
    from astral_agents.screen_owner import subtitle_region

    window = {"at": None}
    service = CaptureService(tmp_path / "follow.sqlite", Screen(1), lambda image: LINES[1],
                             locate_game=lambda games: window["at"])
    try:
        service.start(fast_profile())  # an auto profile: no region of its own
        assert wait_until(lambda: service.status()["state"] == "waiting")
        assert service.status()["frames"] == 0
        window["at"] = {"left": 0, "top": 0, "width": 1920, "height": 1080}
        assert wait_until(lambda: service.status()["reads"] == 1)
        assert service.status()["region"] == subtitle_region(window["at"])
        window["at"] = {"left": 100, "top": 50, "width": 1280, "height": 720}  # moved and resized
        assert wait_until(lambda: service.status()["region"] == subtitle_region(window["at"]))
        window["at"] = None  # closed or minimised: wait again rather than stop
        assert wait_until(lambda: service.status()["state"] == "waiting")
        assert service.running
    finally:
        service.close()
    # A profile framed by hand never asks where the window is.
    manual = CaptureProfile(left=10, top=20, width=800, height=200, auto=False)
    assert service.where(manual) == (manual.region(), None)


def test_a_cut_scene_caption_below_the_box_is_saved_and_dialogue_comes_first(tmp_path):
    from test_subtitles import caption_strip, scene

    shown = {"box": np.full((259, 1459, 3), 40, np.uint8), "strip": caption_strip()}
    service = CaptureService(tmp_path / "caption.sqlite", lambda: shown["box"],
                             lambda frame: (LINES[2] if layout(frame) else  # a caption stands alone on black
                                            LINES[3] if frame.any(axis=2).mean() < .5 else Subtitle()),
                             grab_caption=lambda: shown["strip"])
    saved = lambda: [node["content"] for node in service.store.nodes()]  # noqa: E731
    try:
        service.start(fast_profile())
        assert wait_until(lambda: LINES[3].text in saved()), service.status()
        shown["box"] = scene()  # a dialogue: the strip is not looked at, whatever it shows
        assert wait_until(lambda: LINES[2].text in saved()), service.status()
        assert saved() == [LINES[3].text, LINES[2].text]
    finally:
        service.close()

    def broken():
        raise OSError("BitBlt")

    dark = np.zeros((259, 1459, 3), np.uint8)
    assert service._with_caption(dark, broken, None, []) is dark  # an extra: never an error


def test_a_window_over_the_caption_strip_is_not_read(tmp_path):
    from test_subtitles import caption_strip

    window, box = {"left": 0, "top": 0, "width": 1920, "height": 1080}, np.full((259, 1459, 3), 40, np.uint8)
    for owner in ("chrome.exe", None):
        service = CaptureService(tmp_path / f"{owner}.sqlite", lambda: box, lambda frame: Subtitle(),
                                 region_blocker=lambda region, games, owner=owner: owner)
        assert (service._with_caption(box, caption_strip, window, ["StarRail.exe"]) is box) == bool(owner)


def test_capture_errors_tell_the_player_what_to_do():
    from astral_agents.capture_service import capture_error

    assert "安装命令" in capture_error(ModuleNotFoundError("No module named 'rapidocr'"))
    assert "联网" in capture_error(OSError("urlopen error: connection refused"))
    assert "切回游戏" in capture_error(Exception("ScreenShotError: gdi32.GetDIBits() failed"))


def test_fuller_and_last_look_are_thread_safe(tmp_path):
    from astral_agents.subtitles import LineCommitter

    service = CaptureService(tmp_path / "race.sqlite", lambda: None, lambda img: Subtitle())
    committer = LineCommitter()
    committer.offer(Subtitle("三月七", "它们竟也能冒充「"), 0.0)
    unsettled = {"serial": 1, "left": 0}
    errors = []

    def writer():
        try:
            for i in range(400):
                with service._lock:
                    service._fuller = (None, None, float(i), 1) if i % 2 == 0 else None
        except Exception as exc:
            errors.append(exc)

    def reader():
        try:
            for _ in range(400):
                service._last_look(committer, unsettled, 10.0)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=writer), threading.Thread(target=reader)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(5)
    assert not errors


def test_capture_reuses_one_mss_shooter_and_rebuilds_on_error(tmp_path, monkeypatch):
    from astral_agents import capture_service

    created = []
    closed = []

    class FakeShooter:
        def __init__(self):
            self.calls = 0
            created.append(self)

        def grab(self, region):
            self.calls += 1
            if len(created) == 1 and self.calls == 2:
                raise OSError("BitBlt lost")
            return frame(1)

        def close(self):
            closed.append(self)

    monkeypatch.setattr(capture_service, "screen", FakeShooter)
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .3)
    service = CaptureService(tmp_path / "reuse.sqlite", read_frame=lambda img: LINES[1],
                             region_blocker=lambda r, g: None)
    try:
        profile = CaptureProfile(interval=.25, auto=False, choices=False)
        service.start(profile)
        assert wait_until(lambda: service.status()["saved"] == 1 and len(created) >= 2)
    finally:
        service.close()
    assert len(created) == 2 and len(closed) == 2


def test_screen_owner_process_name_cache_refreshes_on_unknown_pid(monkeypatch):
    from astral_agents import screen_owner

    snapshots = iter([{10: "StarRail.exe"}, {10: "StarRail.exe", 20: "msedge.exe"}])
    calls = []
    monkeypatch.setattr(screen_owner, "_WIN32", (None, None, None, None))
    monkeypatch.setattr(screen_owner, "_PROC_CACHE", (0.0, {}))
    monkeypatch.setattr(screen_owner, "_process_names", lambda *a: calls.append(1) or next(snapshots))
    assert screen_owner._cached_process_names([10])[10] == "StarRail.exe"
    assert screen_owner._cached_process_names([10])[10] == "StarRail.exe"
    assert len(calls) == 1
    assert screen_owner._cached_process_names([20])[20] == "msedge.exe"
    assert len(calls) == 2
