import sys
import threading
import time

import pytest

from astral_agents.capture_service import CaptureService, ProcessLock
from astral_agents.companion import StoryStore
from astral_agents.companion_models import CaptureProfile, IngestEvent
from astral_agents.overlay import OverlayApi, parse_hotkey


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
    assert snap["capture"]["configured"] is False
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
    assert [t["name"] for t in node["terms"]] == ["姬子", "星核猎手", "卡芙卡", "黑塔空间站"]
    assert all(t["note"] and t["kind"] for t in node["terms"])


def test_public_surface_hides_internals(tmp_path, offline):
    api, *_ = make_api(tmp_path)
    # pywebview exposes every public attribute to the page; only the API methods may be public.
    public = {name for name in dir(api) if not name.startswith("_")}
    assert public == {"snapshot", "chats", "ask", "whatif", "toggle_capture", "toggle_panel", "collapse",
                      "drag_start", "drag_by", "drag_end", "open_studio", "quit"}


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
    assert node["content"].startswith("如果：如果苏鲁支没有离开")
    assert store.node(second)["content"] == before
    assert api.snapshot(fork)["node"]["kind"] == "fork"


def test_generation_errors_are_reported_not_saved(tmp_path, offline, monkeypatch):
    recorder = Recorder()
    api, store, (_, second, _) = make_api(tmp_path, recorder)

    def broken(*args, **kwargs):
        raise TimeoutError("slow")
        yield  # pragma: no cover

    monkeypatch.setattr("astral_agents.overlay.stream_generate", broken)
    assert api.ask(second, "蒂玛·声波", "在吗？")["ok"]
    assert recorder.finished.wait(5)
    assert recorder.events[-1][0] == "error" and "记录未写入" in recorder.events[-1][2]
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

    from astral_agents.overlay import _listen_hotkey

    called, stop = threading.Event(), threading.Event()
    thread = threading.Thread(target=_listen_hotkey, args=("Ctrl+Alt+Shift+F24", called.set, stop))
    thread.start()
    try:
        time.sleep(.3)
        ctypes.windll.user32.PostThreadMessageW(thread.native_id, 0x0312, 1, 0)  # WM_HOTKEY
        assert called.wait(3)
    finally:
        stop.set()
        thread.join(3)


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


def test_collapsing_returns_focus_to_the_window_before_the_orb_click(tmp_path, offline, monkeypatch):
    from astral_agents import overlay

    class Window:
        x = y = 0
        def resize(self, *size): pass
        def move(self, x, y): pass
        def evaluate_js(self, code): pass

    api, *_ = make_api(tmp_path)
    api._window = Window()
    focused = []
    monkeypatch.setattr(overlay, "_hwnd", lambda window: 111)
    monkeypatch.setattr(overlay, "_shape", lambda window, shape: None)
    monkeypatch.setattr(overlay, "_focus", lambda window: None)
    monkeypatch.setattr(overlay, "_focus_handle", focused.append)
    monkeypatch.setattr(overlay, "_foreground", lambda: 222)  # the game
    api.snapshot(brief=True)
    monkeypatch.setattr(overlay, "_foreground", lambda: 111)  # clicking the orb focused us
    api.toggle_panel()
    api.collapse()
    assert focused == [222]
