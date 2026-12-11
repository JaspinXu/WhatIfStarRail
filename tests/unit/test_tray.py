from astral_agents import tray
from astral_agents.overlay import GAME_GONE, Leave


def test_the_orb_opens_once_per_game_start():
    watch = tray.Watch()
    assert not watch.step(False, False)
    assert watch.step(True, False)            # the game starts: open
    assert not watch.step(True, False)        # still running, the player closed the orb: leave it closed
    assert not watch.step(False, False)
    assert not watch.step(True, True)         # already open (opened by hand): nothing to do
    watch.step(False, False)
    assert not watch.step(True, False, popup=False)


def test_a_tray_started_mid_game_opens_the_orb():
    assert tray.Watch().step(True, False)


def test_an_overlay_opened_with_the_game_leaves_after_it_when_idle():
    leave = Leave()
    assert not leave.step(False, 0, idle=True)              # the game never ran: stay
    assert not leave.step(True, 1, idle=True)
    assert not leave.step(False, 2, idle=True)              # just closed
    assert not leave.step(False, 2 + GAME_GONE, idle=False)  # the player is reading the panel
    assert leave.step(False, 2 + GAME_GONE, idle=True)
    leave = Leave()
    leave.step(True, 0, idle=True)
    leave.step(False, 1, idle=True)
    leave.step(True, 5, idle=True)                          # restarted the game: the clock resets
    assert not leave.step(False, 6 + GAME_GONE - 1, idle=True)


def test_settings_survive_a_bad_file(tmp_path):
    path = tmp_path / "tray.json"
    assert tray.load_settings(path) == {}
    path.write_text("{not json", encoding="utf-8")
    assert tray.load_settings(path) == {}
    tray.save_settings({"popup": False}, path)
    assert tray.load_settings(path) == {"popup": False}


def test_everything_the_tray_starts_runs_without_a_console():
    assert tray.command("overlay")[1:] == ["-m", "astral_agents.cli", "overlay"]


def test_versions_compare_by_number():
    assert tray.version_key("v0.10.0") == (0, 10, 0)
    assert tray.newer("v0.10.0", "0.9.3")
    assert not tray.newer("v0.10.0", "0.10.0")
    assert not tray.newer("", "0.10.0")
    assert not tray.newer("nightly", "0.10.0")


def test_the_release_check_runs_once_a_day_and_never_blocks(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(tray, "latest_release", lambda: calls.append(1) or "v99.0.0")
    helper = tray.Tray(settings_path=tmp_path / "tray.json")
    helper.check_update(now=1_000_000)
    helper.check_update(now=1_000_000 + 3600)            # within the day: no second request
    assert calls == [1] and helper.update == "v99.0.0"
    monkeypatch.setattr(tray, "latest_release", lambda: "")  # offline: keep what we knew
    helper.check_update(now=1_000_000 + tray.CHECK_EVERY + 1)
    assert helper.update == "v99.0.0"
    assert tray.load_settings(tmp_path / "tray.json")["latest"] == "v99.0.0"


def test_the_menu_shows_the_update_only_when_there_is_one(tmp_path):
    try:
        import pystray
    except Exception:  # not installed, or no display backend (Linux CI)
        import pytest

        pytest.skip("pystray is not usable here")
    helper = tray.Tray(settings_path=tmp_path / "tray.json")
    items = list(helper.menu(pystray).items)
    visible = [i.text for i in items if i.visible and i.text]
    assert visible[0].startswith("星铁如果说 v") and not any(t.startswith("更新到") for t in visible)
    helper.settings["latest"] = "v99.0.0"
    assert any(i.text == "更新到 v99.0.0" and i.visible for i in items)
    popup = next(i for i in items if i.text == "游戏启动时弹出悬浮球")
    assert popup.checked
    helper.toggle_popup()
    assert not popup.checked and tray.load_settings(tmp_path / "tray.json")["popup"] is False
