import time

import numpy as np

from astral_agents.capture_service import CaptureService
from astral_agents.choices import Choice, ChoiceWatch, Layout, pick, player_name
from astral_agents.companion_models import CaptureProfile
from astral_agents.subtitles import Subtitle

SCREEN = {"left": 0, "top": 0, "width": 1920, "height": 1080}
LAYOUT = Layout(SCREEN)
ROWS = (354, 436)  # option middles in the region, as measured in the game


def view(*rows, framed=None, sparkle=False):
    """A choice region showing an icon (and nothing else) at each row."""
    frame = np.zeros((LAYOUT.region["height"], LAYOUT.region["width"], 3), np.uint8)
    x0 = LAYOUT.icon[0]
    for row in rows:
        frame[row - 7: row + 7, x0 + 5: x0 + 35] = 255
    if framed is not None:
        row = rows[framed]
        frame[row - 25, LAYOUT.frame[0]: LAYOUT.frame[1]] = 200
        frame[row + 25, LAYOUT.frame[0]: LAYOUT.frame[1]] = 200
    if sparkle:
        frame[100:114, LAYOUT.icon[0]: LAYOUT.icon[1]] = 255
    return frame


def ocr(*texts):
    """OCR results for option texts at ROWS, starting at the option column."""
    x = LAYOUT.text + 2
    return [[[[x, row - 15], [x + 300, row - 15], [x + 300, row + 15], [x, row + 15]], text, 0.99]
            for row, text in zip(ROWS, texts, strict=False)]


def test_icons_are_found_and_sparkles_are_not():
    assert LAYOUT.icons(view(*ROWS)) == [354.0, 436.0]
    assert LAYOUT.icons(view(sparkle=True)) == []


def test_the_framed_option_is_the_reply_and_the_pointer_breaks_ties():
    results = ocr("宝宝宝宝，我要给你一个家。", "那么，在哪儿可以买到呢？")
    assert pick(LAYOUT, results, list(ROWS), view(*ROWS, framed=1)) == Choice(
        ("宝宝宝宝，我要给你一个家。", "那么，在哪儿可以买到呢？"), 1)
    # No frame drawn (a keyboard pick, or the frame not rendered yet): the pointer decides.
    region = LAYOUT.region
    over_first = (region["left"] + LAYOUT.text + 50, region["top"] + ROWS[0])
    assert pick(LAYOUT, results, list(ROWS), view(*ROWS), over_first).picked == 0
    assert pick(LAYOUT, results, list(ROWS), view(*ROWS), (5, 5)) is None  # unsure: nothing saved
    # One option is the reply whatever the frame; text beside no icon is not an option.
    assert pick(LAYOUT, ocr("介绍下现场其他活动吧。"), [ROWS[0]], view(ROWS[0])).reply == "介绍下现场其他活动吧。"
    assert pick(LAYOUT, ocr("大丽花"), [], view()) is None


def test_ocr_splits_and_dots_are_mended():
    x = LAYOUT.text + 2
    results = [[[[x, 340], [x + 120, 340], [x + 120, 368], [x, 368]], "它们看着", 0.99],
               [[[x + 130, 340], [x + 260, 340], [x + 260, 368], [x + 130, 368]], "好眼熟..", 0.99]]
    assert pick(LAYOUT, results, [ROWS[0]], view(ROWS[0])).reply == "它们看着好眼熟……"


def test_watch_hands_over_the_last_frame_once_the_options_leave():
    watch = ChoiceWatch(LAYOUT)
    assert watch.check(view(*ROWS)) is None            # appearing
    assert watch.check(view(*ROWS)) is None            # settled
    hovered = view(*ROWS, framed=0)
    assert watch.check(hovered, (1, 2)) is None        # still up, the player hovers
    last, rows, pointer = watch.check(view())          # clicked: gone
    assert last is hovered and rows == [354.0, 436.0] and pointer == (1, 2)
    assert watch.check(view()) is None
    watch.check(view(*ROWS))
    watch.reset()  # covered by another window meanwhile: forget
    assert watch.check(view()) is None


def test_player_name_comes_from_the_cast():
    assert player_name("开拓者，三月七") == "开拓者"
    assert player_name("三月七，星") == "星"
    assert player_name("三月七") == "开拓者"


class FakeChoices:
    """Options shown for a few samples, then gone after the player picks the second."""

    layout = LAYOUT

    def __init__(self):
        self.samples = 0

    def grab(self):
        self.samples += 1
        return view(*ROWS, framed=1) if 3 <= self.samples <= 6 else view()

    def read(self, frame):
        return ocr("宝宝宝宝，我要给你一个家。", "那么，在哪儿可以买到呢？")

    @staticmethod
    def pointer():
        return None


def test_capture_saves_the_reply_between_the_lines(tmp_path, monkeypatch):
    monkeypatch.setattr("astral_agents.subtitles.HOLD", .2)
    before, after = Subtitle("帕姆", "一定很可爱很温馨吧！"), Subtitle("帕姆", "那就去星际幻宠乐园吧。")
    choices = FakeChoices()

    def screen():
        image = np.zeros((40, 100, 3), np.uint8)
        line = 1 if choices.samples < 8 else 2
        image[10:30, 30 * line: 30 * line + 20] = 255
        image[0, 0] = line
        return image

    service = CaptureService(tmp_path / "choice.sqlite", screen,
                             lambda image: before if image[0, 0, 0] == 1 else after, choices=choices)
    try:
        service.start(CaptureProfile(interval=.25, cast="开拓者"))
        deadline = time.monotonic() + 10
        while service.status()["saved"] < 3 and time.monotonic() < deadline:
            time.sleep(.05)
        nodes = service.store.nodes()
        assert [n["content"] for n in nodes] == [before.text, "开拓者\n那么，在哪儿可以买到呢？", after.text]
        assert service.store.capture_options(nodes[1]["id"]) == ["宝宝宝宝，我要给你一个家。"]
        assert service.store.capture_options(nodes[0]["id"]) == []
    finally:
        service.close()
