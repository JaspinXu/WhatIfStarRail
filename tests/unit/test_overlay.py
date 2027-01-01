import sys
import threading
import time

import pytest

from astral_agents.capture_service import CaptureService, ProcessLock
from astral_agents.companion import StoryStore
from astral_agents.companion_models import CaptureProfile, IngestEvent
from astral_agents.overlay import FIGURES, PANEL, OverlayApi, _premise, parse_hotkey


def capture(store, text, n, cast="开拓者"):
    speaker = text.split("\n")[0] if "\n" in text else ""
    event = IngestEvent(source="desktop-ocr", event_id=f"e{n}", timeline="t", title=text[:20],
                        text=text, cast=f"{cast}，{speaker}" if speaker else cast)
    return store.ingest(event)[0]


class Recorder:
    def __init__(self):
        self.events = []
        self.finished = threading.Event()

    def __call__(self, kind, request, payload):
        self.events.append((kind, request, payload))
        if kind in {"done", "error"}:
            self.finished.set()


@pytest.fixture
def offline(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("ASTRAL_OPENAI_MODEL", "")


def make_api(tmp_path, emit=None):
    path = tmp_path / "overlay.sqlite"
    store = StoryStore(path)
    first = capture(store, "伊莉莎\n打住，你可别只捡好的说。", 1)
    second = capture(store, "蒂玛·声波\n之前苏鲁支送给我一叶书签。", 2)
    narration = capture(store, "尘灵们纷纷化作光芒。", 3)
    return OverlayApi(path, emit=emit), store, (first, second, narration)


def test_snapshot_follows_the_latest_line_and_keeps_the_scene_cast(tmp_path, offline):
    api, store, (first, second, narration) = make_api(tmp_path)
    snap = api.snapshot()
    assert snap["latest"] == narration and snap["node"]["id"] == narration
    assert snap["live"] is False and snap["capture"]["running"] is False
    # No model yet: the panel offers to connect one, until the player dismisses the offer.
    assert snap["offer_setup"] is True
    api.model_setup(dismiss=True)
    assert api.snapshot()["offer_setup"] is False
    # Narration has no speaker, but the people who just spoke are still in the scene,
    # newest first, and the player is never offered as a conversation partner.
    assert snap["node"]["cast"] == ["蒂玛·声波", "伊莉莎"]
    pinned = api.snapshot(first)
    assert pinned["node"]["speaker"] == "伊莉莎" and pinned["node"]["line"] == "打住，你可别只捡好的说。"


def test_snapshot_offers_lore_terms_and_the_recap(tmp_path, offline):
    from astral_agents.companion import CONTEXT_NODES, RECAP_EVERY

    path = tmp_path / "overlay.sqlite"
    store = StoryStore(path)
    for n in range(RECAP_EVERY + CONTEXT_NODES):
        last = capture(store, f"丹恒\n第{n}句。", n)
    store.save_recap(store.lineage(last)[RECAP_EVERY - 1]["id"], "列车组在空间站会合。")
    line = capture(store, "姬子\n星核猎手的卡芙卡还在黑塔空间站附近。", 999)
    node = OverlayApi(path).snapshot()["node"]
    assert node["id"] == line and node["recap"] == "列车组在空间站会合。"
    assert [t["name"] for t in node["terms"]] == ["姬子", "星核猎手", "卡芙卡", "空间站「黑塔」"]
    assert all(t["note"] and t["kind"] for t in node["terms"])


def test_name_chips_get_the_official_avatar_and_the_path(tmp_path, offline):
    from astral_agents.overlay import ART, AVATARS

    path = tmp_path / "overlay.sqlite"
    store = StoryStore(path)
    capture(store, "丹恒\n列车要跃迁了。", 1, cast="开拓者，帕姆")
    faces = OverlayApi(path).snapshot()["node"]["faces"]
    assert faces["丹恒"] == {"avatar": "avatars/dan-heng.webp", "art": "art/dan-heng.webp", "path": "the-hunt"}
    assert (AVATARS / "dan-heng.webp").is_file() and (ART / "dan-heng.webp").is_file()  # package-data
    assert faces["帕姆"] == {"avatar": "", "art": "", "path": ""}  # no avatar on the official site: the page shows the initial


def test_public_surface_hides_internals(tmp_path, offline):
    api, *_ = make_api(tmp_path)
    # pywebview exposes every public attribute to the page; only the API methods may be public.
    public = {name for name in dir(api) if not name.startswith("_")}
    assert public == {"snapshot", "chats", "group_chats", "ask", "ask_group", "whatif", "toggle_capture",
                      "toggle_panel", "collapse", "release_focus", "resize_start", "resize_by", "resize_end",
                      "drag_start", "drag_by", "drag_end", "open_studio", "quit", "read_screen", "undo_read",
                      "model_setup", "find_models", "connect_model", "open_key_page", "set_figure", "set_theme",
                      "set_perch"}


def test_the_player_picks_who_stands_at_the_edge(tmp_path, offline):
    api, store, _ = make_api(tmp_path)
    assert api.snapshot(brief=True)["figure"] == "elio"
    assert api.set_figure("march") == "march" and api.snapshot()["figure"] == "march"
    assert OverlayApi(tmp_path / "overlay.sqlite").snapshot()["figure"] == "march"  # remembered
    assert api.set_figure("../secret") == "march"  # only the drawn ones; it becomes a file name


def test_the_panel_is_light_until_the_player_picks_dark(tmp_path, offline):
    api, *_ = make_api(tmp_path)
    assert api.snapshot(brief=True)["theme"] == "light"
    assert api.set_theme("dark") == "dark" and api.snapshot(brief=True)["theme"] == "dark"
    assert OverlayApi(tmp_path / "overlay.sqlite").snapshot()["theme"] == "dark"  # remembered
    assert api.set_theme("sepia") == "dark"


def test_a_message_to_everyone_is_answered_in_turn(tmp_path, offline):
    recorder = Recorder()
    api, store, (first, second, narration) = make_api(tmp_path, recorder)
    started = api.ask_group(narration, "伊莉莎，你们怎么看那叶书签？", "rgroup01")
    assert started == {"ok": True, "request": "rgroup01"}
    assert recorder.finished.wait(5)
    kinds = [kind for kind, _, payload in recorder.events if kind != "chunk"]
    # The person the message names answers first, then the scene's latest speaker.
    assert kinds == ["speaker", "said", "speaker", "said", "done"]
    speakers = [payload for kind, _, payload in recorder.events if kind == "speaker"]
    assert speakers == ["伊莉莎", "蒂玛·声波"] and recorder.events[-1][2]["group"] is True
    # Each reply sits in the speaker's own history, so a later one-to-one chat remembers it.
    assert api.chats(narration, "伊莉莎")[0]["q"] == "（对大家）伊莉莎，你们怎么看那叶书签？"
    rounds = api.group_chats(narration)
    assert [r["q"] for r in rounds] == ["伊莉莎，你们怎么看那叶书签？"] and rounds[0]["here"] is True
    assert [r["who"] for r in rounds[0]["replies"]] == ["伊莉莎", "蒂玛·声波"]
    assert api.group_chats(second) == []  # an earlier point of the branch never sees it


def test_a_round_that_broke_off_goes_on_with_whoever_had_not_answered(tmp_path, monkeypatch, offline):
    recorder = Recorder()
    api, store, (_, _, narration) = make_api(tmp_path, recorder)
    question, broken, asked, recaps = "你们怎么看？", [True], [], []

    def answer(store, node, question, *, actor, live, mode, group):
        asked.append((actor, [s["name"] for s in group["just_now"]]))
        if actor == "伊莉莎" and broken[0]:
            raise ValueError("余额不足")
        yield f"{actor}的回答。"

    monkeypatch.setattr("astral_agents.overlay.stream_generate", answer)
    monkeypatch.setattr("astral_agents.overlay.refresh_recaps", lambda store, node: recaps.append((node, len(asked))))
    api.ask_group(narration, question, "rgroup01")
    assert recorder.finished.wait(5) and recorder.events[-1][0] == "error"
    broken[0] = False
    recorder.finished.clear()
    while not api._busy.acquire(timeout=5):  # the first round has let go
        pass
    api._busy.release()
    assert api.ask_group(narration, question, "rgroup02", "rgroup01")["ok"]
    assert recorder.finished.wait(5) and recorder.events[-1][0] == "done"
    # The first one is not asked (and paid for) twice; the second still hears what they said.
    assert asked == [("蒂玛·声波", []), ("伊莉莎", ["蒂玛·声波"]), ("伊莉莎", ["蒂玛·声波"])]
    rounds = api.group_chats(narration)
    assert [[r["who"] for r in one["replies"]] for one in rounds] == [["蒂玛·声波", "伊莉莎"]]
    while not api._busy.acquire(timeout=5):
        pass
    assert recaps == [(narration, 3)]  # written once, when everyone has answered: a free model takes one request at a time


def test_everyone_needs_two_people_in_the_scene(tmp_path, offline):
    store = StoryStore(tmp_path / "alone.sqlite")
    alone = capture(store, "伊莉莎\n打住。", 1)
    api = OverlayApi(tmp_path / "alone.sqlite")
    assert api.ask_group(alone, "大家好")["ok"] is False
    assert api.ask_group(alone, "  ")["error"] == "先写下你想说的话。"

def test_ask_streams_and_saves_the_reply_on_the_branch(tmp_path, offline):
    recorder = Recorder()
    api, store, (first, second, narration) = make_api(tmp_path, recorder)
    started = api.ask(second, "蒂玛·声波", "你现在在想什么？")
    assert started["ok"]
    assert recorder.finished.wait(5)
    kinds = [kind for kind, request, _ in recorder.events]
    assert kinds[-1] == "done" and "chunk" in kinds
    assert all(request == started["request"] for _, request, _ in recorder.events)
    done = recorder.events[-1][2]
    assert done["offline"] is True and done["answer"]
    # The conversation continues on later lines of the same branch, marked as earlier.
    later = api.chats(narration, "蒂玛·声波")
    assert [c["q"] for c in later] == ["你现在在想什么？"] and later[0]["here"] is False
    assert api.chats(second, "蒂玛·声波")[0]["here"] is True
    assert api.chats(first, "蒂玛·声波") == []  # an earlier point of the branch never sees it


def test_ask_validates_and_refuses_overlapping_requests(tmp_path, offline):
    recorder = Recorder()
    api, store, (_, second, _) = make_api(tmp_path, recorder)
    assert api.ask(second, "蒂玛·声波", "  ")["ok"] is False
    assert api.ask("missing", "蒂玛·声波", "在吗？")["ok"] is False
    api._busy.acquire()
    try:
        assert "还在生成" in api.ask(second, "蒂玛·声波", "在吗？")["error"]
    finally:
        api._busy.release()


def test_whatif_creates_a_fork_and_leaves_the_original(tmp_path, offline):
    recorder = Recorder()
    api, store, (_, second, _) = make_api(tmp_path, recorder)
    before = store.node(second)["content"]
    assert api.whatif(second, "如果苏鲁支没有离开")["ok"]
    assert recorder.finished.wait(5)
    fork = recorder.events[-1][2]["node"]
    node = store.node(fork)
    assert node["kind"] == "fork" and node["parent"] == second
    assert node["content"].startswith("如果苏鲁支没有离开\n")  # the player's own 如果, not "如果：如果…"
    assert store.node(second)["content"] == before
    view = api.snapshot(fork)["node"]
    assert view["kind"] == "fork" and view["line"] == "如果苏鲁支没有离开"
    assert view["story"] and not view["story"].startswith("如果")  # the story is read in the thread
    recorder.finished.clear()
    assert api.whatif(second, "苏鲁支留下了")["ok"]
    assert recorder.finished.wait(5)
    assert store.node(recorder.events[-1][2]["node"])["content"].startswith("如果：苏鲁支留下了\n")


def test_forks_saved_with_a_doubled_premise_read_cleanly():
    assert _premise("如果：如果苏鲁支没有离开\n\n故事") == ("如果苏鲁支没有离开", "故事")
    assert _premise("如果：他留下了\n\n故事") == ("如果：他留下了", "故事")
    assert _premise("只是续写") == ("", "只是续写")


def test_generation_errors_are_reported_not_saved(tmp_path, offline, monkeypatch):
    recorder = Recorder()
    api, store, (_, second, _) = make_api(tmp_path, recorder)

    def broken(*args, **kwargs):
        raise TimeoutError("slow")
        yield  # pragma: no cover

    monkeypatch.setattr("astral_agents.overlay.stream_generate", broken)
    assert api.ask(second, "蒂玛·声波", "在吗？")["ok"]
    assert recorder.finished.wait(5)
    assert recorder.events[-1][0] == "error" and "没有保存" in recorder.events[-1][2]
    assert api.chats(second, "蒂玛·声波") == []


def test_toggle_capture_explains_why_it_cannot_start(tmp_path, offline):
    api, store, _ = make_api(tmp_path)
    other = CaptureService(tmp_path / "overlay.sqlite", grab_frame=lambda: None, owner="工作室")
    assert other._process_lock.acquire()
    other.store.save_setting("capture_owner", {"owner": "工作室"})
    try:
        result = api.toggle_capture()
        assert result["ok"] is False and "工作室" in result["error"]
        assert api.snapshot()["capture"]["elsewhere"] == "工作室"
    finally:
        other._process_lock.release()
    assert api.snapshot()["capture"]["elsewhere"] == ""


def test_one_capture_worker_per_database(tmp_path):
    import numpy as np

    from astral_agents.subtitles import Subtitle

    def screen():
        return np.zeros((40, 100, 3), np.uint8)

    def read(image):
        return Subtitle("三月七", "出发吧。")

    path = tmp_path / "locked.sqlite"
    first = CaptureService(path, screen, read, owner="悬浮助手")
    second = CaptureService(path, screen, read, owner="工作室")
    try:
        first.start(CaptureProfile(interval=.25))
        with pytest.raises(ValueError, match="悬浮助手"):
            second.start(CaptureProfile(interval=.25))
        assert second.remote_owner() == "悬浮助手" and first.remote_owner() == ""
        first.close()
        assert second.remote_owner() == ""
        second.start(CaptureProfile(interval=.25))  # free again once the first stopped
    finally:
        first.close()
        second.close()


def test_process_lock_is_exclusive_and_released(tmp_path):
    one, two = ProcessLock(tmp_path / "x.lock"), ProcessLock(tmp_path / "x.lock")
    assert one.acquire()
    assert not two.acquire() and two.held_elsewhere()
    one.release()
    assert not two.held_elsewhere() and two.acquire()
    two.release()


@pytest.mark.parametrize(("text", "expected"), [
    ("Ctrl+Shift+X", (0x4000 | 0x2 | 0x4, ord("X"))),
    ("alt+F9", (0x4000 | 0x1, 0x78)),
    ("Ctrl+Space", (0x4000 | 0x2, 0x20)),
])
def test_parse_hotkey(text, expected):
    assert parse_hotkey(text) == expected


@pytest.mark.parametrize("text", ["X", "Hyper+X", "Ctrl+PrintScreen", ""])
def test_parse_hotkey_rejects_unusable_keys(text):
    with pytest.raises(ValueError):
        parse_hotkey(text)


@pytest.mark.skipif(sys.platform != "win32", reason="RegisterHotKey is Win32")
def test_hotkey_listener_calls_back_on_wm_hotkey():
    import ctypes

    from astral_agents.overlay import _listen_hotkeys

    first, second = threading.Event(), threading.Event()
    # A key that does not parse is skipped; the others still work (ids follow the order).
    bindings = {"Ctrl+Alt+Shift+F24": first.set, "Ctrl+Alt+Shift+F23": second.set, "Ctrl+Nope": first.set}
    for _ in range(20):
        stop, taken = threading.Event(), []
        thread = threading.Thread(target=_listen_hotkeys, args=(bindings, stop, taken))
        thread.start()
        try:
            # WM_HOTKEY, the second key; refused until the thread has a message queue.
            while not ctypes.windll.user32.PostThreadMessageW(thread.native_id, 0x0312, 2, 0) and thread.is_alive():
                time.sleep(.02)
            if second.wait(3) or not taken:
                break
        finally:
            stop.set()
            thread.join(3)
        time.sleep(.2)  # hotkeys are system-wide: a second test run holds these for a moment
    assert second.is_set() and not first.is_set()


def test_snapshot_steps_through_the_captured_lines(tmp_path, offline):
    api, store, (first, second, narration) = make_api(tmp_path)
    fork = store.add("如果", "蒂玛没有收下书签。", "蒂玛·声波", "fork", second)
    assert (api.snapshot()["node"]["prev"], api.snapshot()["node"]["next"]) == (second, None)
    middle = api.snapshot(second)["node"]
    assert (middle["prev"], middle["next"]) == (first, narration)  # the fork is not the next line
    assert api.snapshot(fork)["node"]["next"] is None and api.snapshot(first)["node"]["prev"] is None


def test_the_page_names_its_request_and_bad_ids_are_replaced(tmp_path, offline):
    recorder = Recorder()
    api, store, (first, second, narration) = make_api(tmp_path, recorder)
    # Offline replies finish within milliseconds, often before ask() returns to the page.
    assert api.ask(second, "蒂玛·声波", "你好", request="rpage0001")["request"] == "rpage0001"
    assert recorder.finished.wait(5)
    assert {request for _, request, _ in recorder.events} == {"rpage0001"}
    recorder.finished.clear()
    started = api.ask(second, "蒂玛·声波", "再说一次", request="x');alert(1)//")
    assert started["request"] != "x');alert(1)//" and recorder.finished.wait(5)


def test_collapsed_snapshot_skips_the_scene_and_punctuated_names_stay_speakers(tmp_path, offline):
    path = tmp_path / "overlay.sqlite"
    store = StoryStore(path)
    capture(store, "？？？\n我们走吧。", 1)
    capture(store, "@欢笑！怜悯！\n拜托了！", 2)
    api = OverlayApi(path)
    assert api.snapshot(brief=True)["node"] is None and api.snapshot(brief=True)["latest"]
    node = api.snapshot()["node"]
    assert (node["speaker"], node["line"]) == ("@欢笑！怜悯！", "拜托了！")
    assert node["cast"] == ["@欢笑！怜悯！", "？？？"]


class FakeWindow:
    x = y = 0

    def __init__(self):
        self.sizes = []

    def resize(self, *size):
        self.sizes.append(size)

    def move(self, x, y):
        pass

    def evaluate_js(self, code):
        pass


def windowed(tmp_path, monkeypatch):
    from astral_agents import overlay

    api, store, _ = make_api(tmp_path)
    api._window = FakeWindow()
    focused, front = [], {"hwnd": 222}  # 111 is the assistant, 222 the game
    monkeypatch.setattr(overlay, "_hwnd", lambda window: 111)
    monkeypatch.setattr(overlay, "_shape", lambda window, *shape: None)
    monkeypatch.setattr(overlay, "_focus_handle", focused.append)
    monkeypatch.setattr(overlay, "_foreground", lambda: front["hwnd"])
    return api, store, focused, front


def test_the_panel_never_keeps_the_keyboard_from_the_game(tmp_path, offline, monkeypatch):
    # First live playtest: opening the panel took the keyboard, so Star Rail went silent
    # (it mutes in the background) and WASD typed into the text box.
    api, _, focused, front = windowed(tmp_path, monkeypatch)
    api.snapshot(brief=True)  # the game is in front
    api.toggle_panel()  # the hotkey: the panel shows, the game keeps the keyboard
    assert api._expanded and focused == []
    assert api.snapshot(brief=True)["focused"] is False
    api.collapse()
    assert focused == []
    front["hwnd"] = 111  # clicking the orb made the assistant the foreground window
    api.toggle_panel()
    assert focused == [222]
    front["hwnd"] = 111  # the player typed and sent a message
    assert api.snapshot(brief=True)["focused"] is True
    api.release_focus()
    assert focused == [222, 222]
    front["hwnd"] = 222
    api.release_focus()  # already back in the game: nothing to do
    api.collapse()  # stepping aside while the player plays
    assert focused == [222, 222]
    # Opened over the browser, then the player went back to the game: sending a message
    # hands the keyboard to the game, not to the browser that was in front an hour ago.
    front["hwnd"] = 333
    api.toggle_panel()
    front["hwnd"] = 222
    api.snapshot(brief=True)
    front["hwnd"] = 111
    api.release_focus()
    assert focused[-1] == 222
    front["hwnd"] = None  # the UAC desktop: no foreground window, and nothing says it is ours
    api._own = None
    monkeypatch.setattr("astral_agents.overlay._hwnd", lambda window: None)
    assert api.snapshot(brief=True)["focused"] is False


def test_the_player_resizes_the_panel_and_it_stays_that_size(tmp_path, offline, monkeypatch):
    api, store, _, _ = windowed(tmp_path, monkeypatch)
    api._screen = (1920, 1080)
    framed = CaptureProfile(left=230, top=756, width=1459, height=259, auto=False)
    store.save_setting("capture_profile", framed.model_dump())
    api.toggle_panel()
    width, height = api._panel_size
    api.resize_start()
    api.resize_by(-400, 900)  # narrower than the minimum, taller than the screen
    assert api._panel_size == (320, 1080 - 24)
    api.resize_by(120, 200)
    api.resize_end()
    assert api._window.sizes[-1] == (width + 120, height + 200)
    assert store.setting("overlay_panel") == {"width": width + 120, "height": height + 200}
    api.collapse()
    # Next time it opens at that size, even where it now reaches over the subtitles.
    assert api._panel_rect()[2:] == (width + 120, height + 200)
    api.resize_by(50, 50)  # no drag in progress: nothing happens
    assert api._panel_size == (width + 120, height + 200)


class MovingWindow(FakeWindow):
    def move(self, x, y):
        self.x, self.y = x, y


def test_the_sticker_lies_on_the_line_of_the_dialogue(tmp_path, offline, monkeypatch):
    # Asked for in the second live playtest: "如果能选择顺势盘在对话框上就好了".
    from astral_agents import overlay

    api, store, _, _ = windowed(tmp_path, monkeypatch)
    shapes = []
    monkeypatch.setattr(overlay, "_shape", lambda window, kind, perch=None: shapes.append(perch))
    monkeypatch.setattr(overlay, "_scale", lambda window: 1)
    api._window = window = MovingWindow()
    api._screen = (1920, 1080)
    window.move(*api._orb_position())
    status = {"region": {"left": 230, "top": 756, "width": 1459, "height": 259}, "dialogue": True}
    monkeypatch.setattr(api._service, "status", lambda real=api._service.status: {**real(), **status})

    def drop(x, y):
        api.drag_start()
        api.drag_by(x - window.x, y - window.y)
        api.drag_end()
        return window.x, window.y

    api.snapshot(brief=True)
    assert (window.x, window.y) == (12, 540)  # only where the player puts it
    left = drop(290, 750)  # let go on the line: it settles at the nearer end, the line at its belly
    assert left == (250, 773) and api.snapshot(brief=True)["perched"] == "left" and shapes[-1] == ("left", 19)
    # What hangs below the line ends before the longest line of dialogue begins (275).
    assert all(left[0] + 6 - end + reach < 275 for end, reach in overlay.PERCH.values())
    assert set(overlay.PERCH) == set(FIGURES)
    api.set_figure("march")
    assert (window.x, window.y) == (232, 773) and shapes[-1] == ("left", 39)  # she sits a little further out
    api.set_figure("elio")

    api.toggle_panel()  # the panel opens where it always does, and closing goes back to the line
    assert window.x == 12
    api.collapse()
    assert (window.x, window.y) == left
    status["dialogue"] = False  # the dialogue is over: back to its own spot, and on the line next time
    assert api.snapshot(brief=True)["perched"] == "" and (window.x, window.y) == (12, 540) and shapes[-1] is None
    status["dialogue"] = True
    api.snapshot(brief=True)
    assert (window.x, window.y) == left

    assert drop(1500, 790) == (1590, 773) and store.setting("overlay_perch") == "right"
    assert drop(900, 300) == (900, 300) and store.setting("overlay_perch") == ""  # taken off, it stays off
    api.snapshot(brief=True)
    assert (window.x, window.y) == (900, 300)
    assert api.set_perch(True) == "left" and (window.x, window.y) == left  # the switch in the panel
    assert api.set_perch(False) == "" and (window.x, window.y) == (900, 300)


def test_the_orb_starts_left_and_the_panel_stays_above_the_subtitles(tmp_path, offline):
    api, store, _ = make_api(tmp_path)
    api._screen = (1920, 1080)
    # Star Rail keeps the left edge clear in dialogue; choices and the party list are on the right.
    assert api._orb_position() == (12, 540)
    x, y, w, h = api._panel_rect()
    assert (x, w, h) == (12, *PANEL) and y + h <= 1080 - 12
    framed = CaptureProfile(left=230, top=756, width=1459, height=259, auto=False)
    store.save_setting("capture_profile", framed.model_dump())
    x, y, w, h = api._panel_rect()
    assert (y, h) == (756 - 12 - PANEL[1], PANEL[1])  # clear of the game's own subtitle
    framed = CaptureProfile(left=100, top=500, width=1000, height=200, auto=False)
    store.save_setting("capture_profile", framed.model_dump())
    assert api._panel_rect()[1:] == (12, PANEL[0], 476)  # shorter rather than covering the line
    store.save_setting("overlay_orb", {"x": 1700, "y": 410})
    x, *_ = api._panel_rect()
    assert x == 1700 + 80 - PANEL[0]  # opens towards the middle, clear of the region on the right


def test_the_panel_opens_itself_only_on_the_very_first_launch(tmp_path, offline, monkeypatch):
    from types import SimpleNamespace

    api, store, focused, front = windowed(tmp_path, monkeypatch)
    api._window.events = SimpleNamespace(shown=SimpleNamespace(wait=lambda timeout: True))
    front["hwnd"] = 111  # a new window takes the foreground: the game gets it straight back
    api._welcome(before=222)
    assert focused == [222] and not api._expanded  # there is a story already: nothing to explain
    api._store = StoryStore(tmp_path / "new.sqlite")
    api._welcome(before=222, with_game=True)
    assert not api._expanded  # opened by the tray over the running game: never in the way
    api._welcome(before=222)
    assert api._expanded and api._store.setting("overlay_welcomed") is True
    api.collapse()
    api._welcome(before=222)
    assert not api._expanded


def test_reading_the_screen_saves_a_note_that_can_be_taken_back(tmp_path, offline, monkeypatch):
    import numpy as np

    api, store, (_, _, narration) = make_api(tmp_path)
    store.save_setting("capture_timeline", "t")  # set when capture starts: the read joins the live story
    screen = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    chat_window = [(100, 500), (148, 500)]  # a chat program over the left of the game
    monkeypatch.setattr(api, "_look", lambda *_: (screen, np.zeros((1080, 1920, 3), np.uint8), None, chat_window))

    def box(x, y, text, score=0.99):
        return [[[x, y], [x + 400, y], [x + 400, y + 30], [x, y + 30]], text, score]

    results = [box(888, 853, "#27鲁珀特"), box(625, 889, "天才俱乐部#27号会员，自号「帝皇」。"),
               box(37, 1041, "UID:100000001"), box(1709, 401, "大丽花"), box(56, 13, "生研院"), box(77, 960, "Enter"),
               box(60, 490, "今晚别忘了回我消息")]
    api._engine = lambda frame: (results, None)
    read = api.read_screen()
    assert read["ok"] and read["text"] == "#27鲁珀特\n天才俱乐部#27号会员，自号「帝皇」。"  # no UID, no HUD
    node = store.node(read["node"])
    assert node["parent"] == narration and node["content"].startswith("【画面】")
    view = api.snapshot()["node"]
    assert view["speaker"] == "画面文字" and view["line"].startswith("#27鲁珀特")
    assert "【画面】" not in view["cast"] and view["cast"][0] == "蒂玛·声波"  # a note is nobody to talk to
    assert api.undo_read(read["node"])["ok"] and store.latest("capture")["id"] == narration
    assert not api.undo_read(narration)["ok"]  # only this session's reads

    monkeypatch.setattr(api, "_look", lambda *_: (screen, None, "msedge.exe", []))
    blocked = api.read_screen()
    assert not blocked["ok"] and "Edge 浏览器" in blocked["error"]




def test_opening_the_assistant_starts_capture_unless_the_player_stopped_it(tmp_path, offline, monkeypatch):
    api, store, _ = make_api(tmp_path)
    started = []
    monkeypatch.setattr(api, "_start_capture", lambda: started.append(True))
    api._autostart()
    assert started == [True]
    # Stopping it by hand is remembered: the next launch leaves capture off.
    store.save_setting("capture_autostart", False)
    api._autostart()
    assert started == [True]


def test_toggling_capture_remembers_the_choice_for_next_launch(tmp_path, offline, monkeypatch):
    api, store, _ = make_api(tmp_path)
    running = {"on": False}
    monkeypatch.setattr(type(api._service), "running", property(lambda self: running["on"]))
    monkeypatch.setattr(api, "_start_capture", lambda: running.update(on=True))
    # The real service only asks its thread to stop: it is still running when stop() returns.
    monkeypatch.setattr(api._service, "stop", lambda: None)
    assert api.toggle_capture() == {"ok": True} and store.setting("capture_autostart") is True
    assert api.toggle_capture() == {"ok": True} and store.setting("capture_autostart") is False


def test_model_setup_lists_services_and_reports_errors_in_words(tmp_path, offline, monkeypatch):
    from astral_agents import model_setup

    api, store, _ = make_api(tmp_path)
    monkeypatch.setattr(model_setup, "ollama_models", lambda: None)
    info = api.model_setup()
    assert [p["id"] for p in info["providers"]] == ["deepseek", "zhipu", "qwen", "ollama", "custom"]
    assert [p["tag"] for p in info["providers"]][:2] == ["推荐", "免费"]
    assert info["current"]["has_key"] is False and info["ollama"] is None
    # Without a key nothing is sent anywhere, and the page gets a sentence, not a traceback.
    assert api.find_models("deepseek", "") == {"ok": False, "error": "先粘贴这个服务的密钥。"}
    assert api.connect_model("deepseek", " ") == {"ok": False, "error": "先粘贴这个服务的密钥。"}
    # Names this program knows by itself do not mean that the key works.
    free = list(model_setup.PROVIDERS["zhipu"]["free"])
    monkeypatch.setattr(model_setup, "find_models", lambda provider, key, base="": (free, free[0]))
    assert api.find_models("zhipu", "id.secret")["checked"] is False
    monkeypatch.setattr(model_setup, "find_models", lambda provider, key, base="": ([*free, "glm-5.4"], free[0]))
    assert api.find_models("zhipu", "id.secret")["checked"] is True
    opened = []
    monkeypatch.setattr("webbrowser.open", opened.append)
    api.open_key_page("deepseek")
    api.open_key_page("https://example.com")  # not a listed service: nothing opens
    assert opened == ["https://platform.deepseek.com/api_keys"]


def found(api, monkeypatch, **status):
    """The status of a capture service that found the game window."""
    status = {"region": {"left": 230, "top": 756, "width": 1459, "height": 259}, "dialogue": True, **status}
    monkeypatch.setattr(api._service, "status", lambda real=api._service.status: {**real(), **status})
    return status


def test_the_panel_stays_off_the_subtitles_capture_found(tmp_path, offline, monkeypatch):
    # Most players never frame the box by hand: only capture knows where it is.
    from astral_agents import overlay

    api, _, _, _ = windowed(tmp_path, monkeypatch)
    api._screen = (1920, 1080)
    monkeypatch.setattr(overlay, "_scale", lambda window: 1)
    found(api, monkeypatch)
    _, y, _, h = api._panel_rect()
    assert y + h <= 756 - 12
    # At 150 % the screen is 1280x720 to windows, while capture still counts physical pixels.
    monkeypatch.setattr(overlay, "_scale", lambda window: 1.5)
    api._screen = (1280, 720)
    _, y, _, h = api._panel_rect()
    assert (y + h) * 1.5 <= 756 - 12


def test_the_sticker_lives_on_the_monitor_it_was_dragged_to(tmp_path, offline, monkeypatch):
    from astral_agents import overlay

    api, store, _, _ = windowed(tmp_path, monkeypatch)
    monkeypatch.setattr(overlay, "_scale", lambda window: 1)
    api._window = window = MovingWindow()
    api._screen, api._screens = (1920, 1080), [(0, 0, 1920, 1080), (1920, -200, 2560, 1440)]
    window.move(1800, 500)
    api.drag_start()
    api.drag_by(500, -600)
    api.drag_end()
    assert (window.x, window.y) == (2300, -100) and store.setting("overlay_orb") == {"x": 2300, "y": -100}
    x, y, w, h = api._panel_rect()  # and the panel opens there too
    assert x == 2300 and y >= -200 + 12 and y + h <= 1240 - 12
    # Dialogue on that monitor: the sticker stays on the line when it is nudged along it.
    found(api, monkeypatch, region={"left": 2150, "top": 756, "width": 1459, "height": 259})
    assert api.set_perch(True) == "left"
    at = window.x, window.y
    api.drag_start()
    api.drag_by(20, 0)
    api.drag_end()
    assert (window.x, window.y) == at and store.setting("overlay_perch") == "left"
    api._screens = [(0, 0, 1920, 1080)]  # the second monitor was unplugged
    assert api._orb_position() == (1840, 0)


def test_the_sticker_follows_the_line_when_the_game_window_moves(tmp_path, offline, monkeypatch):
    from astral_agents import overlay

    api, store, _, _ = windowed(tmp_path, monkeypatch)
    monkeypatch.setattr(overlay, "_scale", lambda window: 1)
    api._window = window = MovingWindow()
    window.move(12, 540)
    status = found(api, monkeypatch)
    store.save_setting("overlay_perch", "left")
    api.snapshot(brief=True)
    x, y = window.x, window.y
    status["region"] = {**status["region"], "left": 330, "top": 700}
    api.snapshot(brief=True)
    assert (window.x, window.y) == (x + 100, y - 56)


def test_a_second_overlay_leaves_instead_of_opening_another_sticker(tmp_path, monkeypatch, capsys):
    import types

    from astral_agents import overlay, tray

    opened = []
    webview = types.SimpleNamespace(screens=[], create_window=lambda *a, **k: opened.append(a))
    monkeypatch.setitem(sys.modules, "webview", webview)
    monkeypatch.setattr(tray, "_first_instance", lambda name=tray.MUTEX: None)
    overlay.launch(tmp_path / "s.sqlite")
    assert not opened and "已经开着" in capsys.readouterr().err


def test_emit_ignores_errors_and_stops_after_quit(tmp_path, offline):
    calls = []

    class FlakyWindow(FakeWindow):
        def evaluate_js(self, code):
            calls.append(code)
            raise RuntimeError("window gone")

        def destroy(self):
            pass

    api, *_ = make_api(tmp_path)
    api._window = FlakyWindow()
    api._emit("chunk", "r1", "hello")  # error swallowed
    assert len(calls) == 1
    api.quit()
    api._emit("chunk", "r1", "after-quit")  # silent no-op after quit
    assert len(calls) == 1


@pytest.mark.parametrize(("main", "physical", "shown", "corner"), [
    # The game on a 200 % monitor to the right of a 100 % one: Windows shows this process that
    # monitor at 1920x1080. Its left edge stays where it is; everything inside it is half as far in.
    (1, (1920, 0, 3840, 2160), (1920, 0, 1920, 1080), (1920, 0)),
    # The other way round: a 150 % laptop screen with a 100 % monitor beside it.
    (1.5, (1920, 0, 1920, 1080), (1920, 0, 2880, 1620), (1280, 0)),
    (1.5, (0, 0, 1920, 1080), (0, 0, 1920, 1080), (0, 0)),  # one monitor: just its scale
])
def test_the_subtitles_are_found_on_a_monitor_with_another_scaling(
        tmp_path, offline, monkeypatch, main, physical, shown, corner):
    from astral_agents import overlay

    api, _, _, _ = windowed(tmp_path, monkeypatch)
    monkeypatch.setattr(overlay, "_hwnd", lambda window: 1)
    monkeypatch.setattr(overlay, "_scale", lambda window: main)
    asked = []
    monkeypatch.setattr(overlay, "_monitor_rects", lambda x, y: asked.append((x, y)) or (physical, shown))
    px, py, pw, ph = physical
    found(api, monkeypatch, region={"left": px + pw // 4, "top": py + ph // 2, "width": pw // 2, "height": ph // 4})
    at = api._subtitle_region()
    assert asked == [(px + pw // 2, py + ph // 2 + ph // 8)]
    width, height = shown[2] / main, shown[3] / main  # that monitor in the coordinates windows move in
    assert at == pytest.approx({"left": corner[0] + width / 4, "top": corner[1] + height / 2,
                                "width": width / 2, "height": height / 4})


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_windows_gives_the_main_monitor_in_both_coordinates():
    from astral_agents import overlay

    physical, shown = overlay._monitor_rects(10, 10)
    assert physical[:2] == shown[:2] == (0, 0) and physical[2] >= shown[2] > 0


def test_shared_ocr_engine_reuses_one_instance(tmp_path, offline, monkeypatch):
    from astral_agents import subtitles

    created = []
    monkeypatch.setattr(subtitles, "_SHARED_OCR", None)
    monkeypatch.setattr(subtitles, "ocr_engine", lambda: created.append(1) or (lambda img: ([], 0.0)))
    api_one, *_ = make_api(tmp_path)
    api_two, *_ = make_api(tmp_path)
    assert api_one._ocr() is api_two._ocr()
    assert len(created) == 1


def test_only_the_game_window_is_read_and_other_windows_over_it_are_marked(tmp_path, offline, monkeypatch):
    from types import SimpleNamespace

    from astral_agents import overlay, screen_owner

    api, *_ = make_api(tmp_path)
    monkeypatch.setattr("astral_agents.choices.screen_of", lambda region: {"left": 0, "top": 0, "width": 1920, "height": 1080})
    monkeypatch.setattr(overlay, "covering_program", lambda *a: None)
    monkeypatch.setattr(overlay, "grab", lambda region: region)
    monkeypatch.setattr(overlay, "foreign_spots", lambda region, games: [(1, 2)])
    profile = SimpleNamespace(game_processes=lambda: ["StarRail.exe"])
    window = {"left": 400, "top": 200, "width": 1600, "height": 900}  # hangs over the right and bottom edges
    screen, frame, blocker, foreign = api._look(profile, None, window)
    assert screen == frame == {"left": 400, "top": 200, "width": 1520, "height": 880}
    assert blocker is None and foreign == [(1, 2)]

    region = {"left": 100, "top": 50, "width": 192, "height": 96}
    owners = lambda points: ["weixin.exe" if x < 148 else "StarRail.exe" for x, _ in points]  # noqa: E731
    assert screen_owner.foreign_spots(region, ["starrail.exe"], owners=owners) == [(24, 24), (24, 72)]
    assert screen_owner.foreign_spots(region, ["starrail.exe"], owners=lambda points: None) == []
