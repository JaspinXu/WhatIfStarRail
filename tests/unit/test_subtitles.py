import numpy as np
import pytest

from astral_agents.subtitles import (
    FrameGate,
    LineCommitter,
    Subtitle,
    assemble,
    canonical_speaker,
    caption,
    meaningful,
    normalize_line,
    normalize_name,
    read_subtitle,
    replay,
    replay_changes,
    spoken,
    text_mask,
    words_mask,
)

W, H = 1459, 259  # the capture strip measured in the live playtest


def box(text, cx, cy, w, h, score=0.99):
    """An OCR result row: 4-point box (fractions of the strip), text, confidence."""
    x0, x1, y0, y1 = (cx - w / 2) * W, (cx + w / 2) * W, cy * H - h / 2, cy * H + h / 2
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]], text, score


def test_speaker_comes_from_layout_not_punctuation():
    # A real name with full-width punctuation that the old "名字：台词" heuristic missed.
    results = [box("@欢笑！怜悯！", .49, .25, .16, 40), box("拜托了！那家伙长得凶神恶煞的", .50, .46, .83, 30)]
    assert assemble(results, W, H)[0] == Subtitle("@欢笑！怜悯！", "拜托了！那家伙长得凶神恶煞的")


def test_off_centre_ui_is_dropped_and_wrapped_lines_join():
    results = [box("奖励预览", .29, .25, .06, 27), box("停止追踪", .90, .83, .07, 32),
               box(".好像有隐情啊。", .85, .05, .12, 26),  # a choice button on the right
               box("蒂玛·声波", .50, .25, .11, 38), box("我明白了。到千愿之荫，", .50, .46, .60, 31),
               box("找他吧。", .50, .60, .10, 31)]
    assert assemble(results, W, H)[0] == Subtitle("蒂玛·声波", "我明白了。到千愿之荫，找他吧。")


def test_narration_without_a_name_has_no_speaker():
    results = [box("尘灵们纷纷化作光芒，飘向了「千愿之荫」的枝梢。", .50, .46, .70, 30)]
    assert assemble(results, W, H)[0] == Subtitle("", "尘灵们纷纷化作光芒，飘向了「千愿之荫」的枝梢。")


def test_faint_short_line_under_a_name_is_kept():
    results = [box("暗布雷拉", .50, .25, .10, 44, .997), box("呵...", .49, .45, .03, 35, .746)]
    assert assemble(results, W, H, .75)[0] == Subtitle("暗布雷拉", "呵...")
    # Without a confident name above it, the same faint text is not trusted.
    assert assemble([box("呵...", .49, .45, .03, 35, .746)], W, H, .75)[0] == Subtitle()


def test_lone_name_asks_for_a_zoomed_read():
    subtitle, zoom_from = assemble([box("伊莉莎", .50, .25, .08, 42)], W, H)
    assert subtitle == Subtitle("伊莉莎", "") and zoom_from == pytest.approx(.25 * H + 21)


def test_tutorial_hint_frames_are_not_dialogue():
    results = [box("鼠标右键和键盘R键可以快速旋转芯片", .50, .20, .40, 22), box("完成设计", .50, .80, .08, 30)]
    assert assemble(results, W, H)[0] == Subtitle()


def test_read_subtitle_zooms_once_and_rejects_name_only_frames():
    calls = []

    def engine(image):
        calls.append(image.shape)
        if len(calls) == 1:
            return [box("伊莉莎", .50, .25, .08, 42)], None
        return [], None

    frame = np.zeros((H, W, 3), np.uint8)
    assert read_subtitle(frame, engine) == Subtitle()  # a name with no line is not saved
    assert len(calls) == 2 and calls[1][1] == 2 * (W - 2 * (W // 4))


def dotted(*marks):
    """A strip with white marks drawn in: (x, y, w, h) in pixels."""
    frame = np.zeros((H, W, 3), np.uint8)
    for x, y, w, h in marks:
        frame[y:y + h, x:x + w] = 255
    return frame


def name_then_nothing(image):
    """The detector finds the gold name and nothing under it, even zoomed."""
    return ([box("知更鸟", .50, 64 / H, .06, 46)] if image.shape[1] == W else []), None


def test_a_line_of_only_dots_is_saved_as_an_ellipsis():
    # Live playtest: 知更鸟 and 沧海 fell silent ("……") and both lines were lost: OCR
    # sees no text in six 3-px dots. Measured there: dots 33 px under an 87-px name bottom.
    six = [(712 + round(6.5 * k), 87 + 33, 3, 3) for k in range(6)]
    assert read_subtitle(dotted(*six), name_then_nothing) == Subtitle("知更鸟", "……")
    assert read_subtitle(dotted(*six[:3]), name_then_nothing) == Subtitle("知更鸟", "……")  # "…"


@pytest.mark.parametrize("marks", [
    [(722 + 7 * k, 87 + 160, 6, 6) for k in range(3)],  # the page dots at the bottom of the box
    [(724, 87 + 6, 4, 5), (733, 87 + 11, 3, 2)],  # the ornament right under the name
    [(712 + round(6.5 * k), 87 + 33, 3, 3) for k in range(6)] + [(500, 87 + 30, 40, 22)],  # dots and a glyph
    [(312 + round(6.5 * k), 87 + 33, 3, 3) for k in range(6)],  # dots far off centre
    [(712, 87 + 33, 3, 3), (760, 87 + 33, 3, 3), (808, 87 + 33, 3, 3)],  # too far apart
])
def test_other_marks_under_a_name_are_not_an_ellipsis(marks):
    assert read_subtitle(dotted(*marks), name_then_nothing) == Subtitle()


def test_a_bare_pause_needs_a_speaker():
    assert meaningful(Subtitle("知更鸟", "……")) and meaningful(Subtitle("沧海", "？！"))
    assert not meaningful(Subtitle("", "……")) and not meaningful(Subtitle("知更鸟", ""))


def screen_box(x, y, w, text, h=30):
    return [[x, y], [x + w, y], [x + w, y + h], [x, y + h]], text, .99


def test_a_two_column_page_is_read_column_by_column():
    from astral_agents.subtitles import screen_lines

    # A menu card in the live playtest: two columns whose rows line up. Read straight
    # across it came out as half a line from each column.
    left = [screen_box(300, 300 + 44 * k, 420, f"左栏第{k}行的菜名与介绍") for k in range(4)]
    right = [screen_box(980, 300 + 44 * k, 420, f"右栏第{k}行的菜名与介绍") for k in range(4)]
    title = [screen_box(560, 220, 600, "倒悬餐厅·夏日珍味餐品单")]
    lines = screen_lines(title + right + left, 1920, 1080)
    assert lines == ["倒悬餐厅·夏日珍味餐品单"] + [f"左栏第{k}行的菜名与介绍" for k in range(4)] \
        + [f"右栏第{k}行的菜名与介绍" for k in range(4)]


def test_phone_messages_are_read_bubble_by_bubble():
    from astral_agents.subtitles import screen_lines

    # Messages alternate sides and overlap across the middle: no column gutter, so
    # each bubble (with its sender above it) is read in turn, top to bottom.
    shown = [screen_box(1150, 200, 120, "舒翁"), screen_box(1150, 236, 500, "沧海，我看到你了"),
             screen_box(1450, 320, 330, "你怎么知道我在找她？"),
             screen_box(1150, 404, 120, "舒翁"), screen_box(1150, 440, 520, "没想到吧？我现在是她的临时助理")]
    assert screen_lines(shown, 1920, 1080) == ["舒翁", "沧海，我看到你了", "你怎么知道我在找她？",
                                                "舒翁", "没想到吧？我现在是她的临时助理"]


@pytest.mark.parametrize(("raw", "clean"), [("蒂玛··声波", "蒂玛·声波"), ("蒂玛· 声波", "蒂玛·声波"),
                                            ("蒂玛.声波", "蒂玛·声波"), ("三月七", "三月七"), ("Dr. Ratio", "Dr. Ratio")])
def test_normalize_name(raw, clean):
    assert normalize_name(raw) == clean


def test_canonical_speaker_snaps_ocr_variants_only():
    known = ["@欢笑！怜悯！", "尘灵H", "尘灵A"]
    assert canonical_speaker("@欢笑！怜！", known) == "@欢笑！怜悯！"
    assert canonical_speaker("尘灵B", known) == "尘灵B"  # a different extra, not a misread
    assert canonical_speaker("伊莉莎", known) == "伊莉莎"


def test_meaningful_rejects_junk():
    assert not meaningful(Subtitle("", "D"))
    assert not meaningful(Subtitle("", "……"))
    assert not meaningful(Subtitle("", "5000"))
    assert meaningful(Subtitle("暗布雷拉", "呵…"))
    assert meaningful(Subtitle("", "老板好认真呀"))


def strip(width):
    image = np.zeros((40, 100, 3), np.uint8)
    image[10:30, :width] = 255
    return text_mask(image)


def test_frame_gate_reads_settled_new_text_once():
    gate = FrameGate()
    assert gate.check(strip(10)) is None  # first sight: may still be revealing
    assert gate.check(strip(20)) is None  # typewriter still moving
    assert gate.check(strip(20)) == "read"
    assert gate.check(strip(20)) is None  # same text, already read
    assert gate.check(strip(0)) is None
    assert gate.check(strip(0)) == "clear"
    assert gate.check(strip(0)) is None
    assert gate.check(strip(20)) is None
    assert gate.check(strip(20)) == "read"  # the same line again after the box cleared


def block(start, width):
    image = np.zeros((40, 100, 3), np.uint8)
    image[10:30, start:start + width] = 255
    return text_mask(image)


def test_frame_gate_reads_a_line_replaced_before_it_held_still():
    # Clicking twice a second, a line can be on screen for a single sample. The gate waits
    # for text to hold still (a typewriter keeps changing), so that line was never read:
    # once another line replaces it, its one sample is read ("glimpse").
    gate = FrameGate()
    assert gate.check(block(0, 30)) is None
    assert gate.check(block(0, 30)) == "read"
    first = gate.serial
    assert gate.check(block(50, 30)) is None  # B, seen once
    assert gate.check(block(10, 30)) == "glimpse" and gate.serial == first + 1  # C replaced B
    assert gate.check(block(10, 30)) == "read" and gate.serial == first + 2
    # A typewriter adding to its own line is not a replacement.
    assert gate.check(block(60, 6)) is None
    assert gate.check(block(60, 20)) is None
    assert gate.check(block(60, 34)) is None
    assert gate.check(block(60, 34)) == "read"
    # Nor is the line just read fading out before the next one types in.
    assert gate.check(block(60, 16)) is None
    assert gate.check(block(0, 8)) is None
    assert gate.check(block(0, 20)) is None
    assert gate.check(block(0, 20)) == "read"
    # A line seen once before the box closes is read before the box counts as gone.
    assert gate.check(block(40, 30)) is None
    assert gate.check(block(0, 0)) == "glimpse"
    assert gate.check(block(0, 0)) == "clear"


def test_frame_gate_offers_small_settled_changes_as_refresh():
    # The last few characters of a paused reveal change the mask by less than NEW
    # ("…陪你漫游宇宙的" → "…的好伙伴～"), and so does shimmer behind the box. The gate
    # offers such a change as "refresh"; whether it is worth OCR is up to the reader, which
    # by then knows whether the line it read stopped mid-sentence.
    gate = FrameGate()
    assert gate.check(strip(20)) is None
    assert gate.check(strip(20)) == "read"
    line = gate.serial
    assert gate.check(strip(21)) is None
    assert gate.check(strip(21)) == "refresh"
    assert gate.check(strip(21)) == "refresh"  # offered until the sampler takes it
    gate.refreshed(strip(21))
    assert gate.check(strip(21)) is None
    # Losing ink is the line fading out, not settling: never swap it for a queued frame
    # (seen in a full-screen recording, where a whole line was replaced by its fade-out).
    assert gate.check(strip(20)) is None
    assert gate.check(strip(20)) is None
    assert gate.check(strip(60)) is None
    assert gate.check(strip(60)) == "read" and gate.serial == line + 1

def test_committer_merges_typewriter_pauses_and_drops_rereads():
    committer = LineCommitter()
    assert committer.offer(Subtitle("暗布雷拉", "说到评理……或"), 0) is None
    assert committer.offer(Subtitle("暗布雷拉", "说到评理……或许该问问他们自己。"), .5) is None
    assert committer.due(1.0) is None
    saved = committer.due(2.1)
    assert saved == Subtitle("暗布雷拉", "说到评理……或许该问问他们自己。")
    assert committer.offer(Subtitle("暗布雷拉", "说到评理……或许该问问他们自己"), 3) is None  # re-read
    assert committer.offer(Subtitle("伊莉莎", "打住。"), 4) is None
    assert committer.clear() == Subtitle("伊莉莎", "打住。")  # box cleared: save now


def test_empty_read_is_not_a_clear_so_a_lingering_line_is_saved_once():
    committer = LineCommitter()
    line = Subtitle("三月七", "出发吧。")
    assert committer.offer(line, 0) is None
    assert committer.due(2) == line
    assert committer.offer(Subtitle(), 2.5) is None  # a flash / dropped hint: no reading
    assert committer.offer(line, 3) is None
    assert committer.due(5) is None  # still the same line: not saved twice
    committer.clear()  # the gate saw the box really disappear
    assert committer.offer(line, 6) is None
    assert committer.due(8) == line


def test_committer_saves_previous_line_when_the_next_arrives():
    committer = LineCommitter(speakers=["@欢笑！怜悯！"])
    assert committer.offer(Subtitle("@欢笑！怜！", "拜托了！"), 0) is None
    assert committer.offer(Subtitle("蒂玛·声波", "我明白了。"), .8) == Subtitle("@欢笑！怜悯！", "拜托了！")
    assert committer.flush() == Subtitle("蒂玛·声波", "我明白了。")
    assert committer.flush() is None


@pytest.mark.parametrize(("raw", "clean"), [
    ("一一可是我的自行车被抢了啊！", "——可是我的自行车被抢了啊！"),
    ("哼..最好真的是这样！", "哼……最好真的是这样！"),
    ("可是...这不正说明", "可是……这不正说明"),
    ("我会一一检查。", "我会一一检查。"),  # the word "one by one" stays
    ("打住，一一你可别只捡好的说。", "打住，——你可别只捡好的说。"),
])
def test_normalize_line(raw, clean):
    assert normalize_line(raw) == clean


def test_replay_snaps_speakers_and_reports_changed_frames():
    reads = iter([[box("蒂玛·声波", .5, .25, .08, 42), box("之前苏鲁支送给我一叶书签。", .5, .6, .3, 34)],
                  [box("蒂玛··声波", .5, .25, .08, 42), box("上面写着这样的诗句。", .5, .6, .3, 34)]])
    frames = [np.zeros((H, W, 3), np.uint8)] * 2
    results, seconds = replay(frames, lambda image: (next(reads), None))
    assert [r["speaker"] for r in results] == ["蒂玛·声波", "蒂玛·声波"] and len(seconds) == 2
    edited = [results[0], {"speaker": "蒂玛·声波", "line": "上面写着别的诗句。"}]
    assert [i for i, *_ in replay_changes(results, edited)] == [1]


def test_a_line_split_over_two_pages_is_saved_once():
    committer = LineCommitter()
    first = Subtitle("绯英", "重要的是，要经营好这家「神的甜品店」，咱们至少")
    assert committer.offer(first, 0) is None
    assert committer.due(2.0) is None  # stops mid-sentence: wait for the second page
    assert committer.offer(Subtitle("绯英", "得先让这个没有人烟的小店重新开张。"), 3.5) is None
    assert committer.offer(Subtitle("绯英", "得先让这个没有人烟的小店重新开张"), 4.0) is None  # re-read
    assert committer.due(5.5) == Subtitle("绯英", "重要的是，要经营好这家「神的甜品店」，咱们至少得先让这个没有人烟的小店重新开张。")
    assert committer.offer(Subtitle("绯英", "得先让这个没有人烟的小店重新开张。"), 6) is None  # lingering page
    assert committer.due(9) is None
    # A line ending on a particle is complete; a different speaker never continues it.
    assert committer.offer(Subtitle("", "也接收到了二维马老师的「邀请函」吧"), 10) is None
    assert committer.due(11.6) == Subtitle("", "也接收到了二维马老师的「邀请函」吧")
    assert committer.offer(Subtitle("幻太子", "咱们速速签字拿走"), 12) is None
    assert committer.offer(Subtitle("绯英", "不行。"), 13) == Subtitle("幻太子", "咱们速速签字拿走")
    assert committer.due(20) == Subtitle("绯英", "不行。")


def test_a_better_read_of_the_held_page_replaces_it_instead_of_continuing_it():
    # A frame caught while the box redrew reads a jumbled middle of the line; the next
    # read holds most of it: the same line read better, not its second page.
    committer = LineCommitter()
    assert committer.offer(Subtitle("帕姆", "星际幻宠，的线下快闪活动帕。除了当期限定的"), 0) is None
    full = Subtitle("帕姆", "公司在千星城的生研院举办了「星际幻宠」的线下快闪活动帕。除了当期限定的星际幻宠，还有活动呢。")
    assert committer.offer(full, 1) is None
    assert committer.flush() == full


def test_short_or_late_lines_are_not_glued_as_pages():
    # Two complete lines without punctuation: a short first line is not a page break.
    committer = LineCommitter()
    assert committer.offer(Subtitle("三月七", "这个我可不知道"), 0) is None
    assert committer.offer(Subtitle("三月七", "那我们快走吧"), 2) == Subtitle("三月七", "这个我可不知道")
    # A long page counts only while its wait lasts, even if no `due` ran in between
    # (the reader skips `due` while frames are queued).
    committer = LineCommitter()
    first = Subtitle("绯英", "重要的是，要经营好这家「神的甜品店」，咱们至少")
    assert committer.offer(first, 0) is None
    assert committer.offer(Subtitle("绯英", "得先让这个没有人烟的小店重新开张。"), 7) == first


def test_ocr_dots_and_ui_labels():
    assert normalize_line("这就是.超美味「马茶芭菲」！") == "这就是……超美味「马茶芭菲」！"
    assert normalize_line("！遗嘱…….难道") == "！遗嘱……难道"
    assert normalize_line("九尾妖狐.") == "九尾妖狐……"
    assert normalize_line("版本2.0上线了。") == "版本2.0上线了。"
    assert not meaningful(Subtitle("", "开始营业"))
    assert meaningful(Subtitle("", "开门。"))
    assert meaningful(Subtitle("绯英", "开业"))


def test_misread_names_are_mended_only_to_a_character_already_talking():
    from astral_agents.subtitles import mend_speaker

    people = {"绯英", "青雀", "丹恒", "丹枫"}
    assert mend_speaker("排英", ["绯英"], people) == "绯英"
    assert mend_speaker("排英", [], people) == "排英"            # 绯英 has not spoken yet
    assert mend_speaker("青镞", ["绯英"], people) == "青镞"      # 青雀 is not in this scene
    assert mend_speaker("丹枢", ["丹恒", "丹枫"], people) == "丹枢"  # two candidates: unsure
    assert mend_speaker("丹恒", ["丹枫"], people) == "丹恒"      # a real name is never changed
    committer = LineCommitter(speakers=["开拓者"], people=people)
    committer.offer(Subtitle("绯英", "火锅村实在是个很残酷的地方！"), 0)
    assert committer.offer(Subtitle("排英", "火锅村实在是个很残酷的地方！"), 1) is None  # the same line
    assert committer.offer(Subtitle("维英", "不要在意这些细节嘛～"), 2) == Subtitle("绯英", "火锅村实在是个很残酷的地方！")
    assert committer.flush() == Subtitle("绯英", "不要在意这些细节嘛～")


def drawn(ending, glyphs=4):
    """A line as the game draws it (30 px high): square characters, then six dots or a dash."""
    image = np.full((H, W, 3), 40, np.uint8)
    for n in range(glyphs):
        image[108:130, 600 + 26 * n:622 + 26 * n] = 240
    x = 600 + 26 * glyphs + 2
    if ending == "……":
        for n in range(6):
            left = round(x + 6.7 * n)
            image[126:129, left:left + 3] = 240
    elif ending == "——":
        image[118:121, x:x + 22] = image[118:121, x + 23:x + 45] = 240
    return image


@pytest.mark.parametrize("ending", ["……", "——", ""])
def test_the_ending_ocr_dropped_is_put_back(ending):
    # Second live playtest: "在和归寂战斗的途中……" was saved without its dots.
    said = [box("丹恒", .50, .25, .04, 38), box("我在想呢", 652 / W, 119 / H, 104 / W, 30)]
    assert read_subtitle(drawn(ending), lambda image: (said, None)) == Subtitle("丹恒", "我在想呢" + ending)
    whole = [said[0], box("我在想！", 652 / W, 119 / H, 104 / W, 30)]  # already closed: not looked at
    assert read_subtitle(drawn(ending), lambda image: (whole, None)).line == "我在想！"


def test_a_lone_ellipsis_is_not_a_character():
    said = [box("丹恒", .50, .25, .04, 38), box("口", 618 / W, 119 / H, 40 / W, 30)]
    assert read_subtitle(drawn("……", glyphs=0), lambda image: (said, None)) == Subtitle("丹恒", "……")
    said[1] = box("08000", 618 / W, 119 / H, 40 / W, 30)
    assert read_subtitle(drawn("……", glyphs=0), lambda image: (said, None)).line == "……"
    said[1] = box("口", 618 / W, 119 / H, 40 / W, 30)
    assert read_subtitle(drawn("……", glyphs=1), lambda image: (said, None)).line == "口……"  # "喂……" is a word


@pytest.mark.parametrize(("raw", "clean"), [
    ("那时我只以为是「记忆】命途的影响。", "那时我只以为是「记忆」命途的影响。"),
    ("『开拓」陨落之地……？", "「开拓」陨落之地……？"),
    ("【开拓陨落之地……？", "「开拓陨落之地……？"),
    ("「未来】2", "「未来」？"),
    ("他说「读过『海鸥』了」。", "他说「读过『海鸥』了」。"),
    (".怎么又用这种眼神！", "……怎么又用这种眼神！"),
    ("说清楚，你是谁一一你想要什么？", "说清楚，你是谁——你想要什么？"),
    ("这副玩具的力量只怕十不存一一一不过够用了。", "这副玩具的力量只怕十不存一——不过够用了。"),
    ("一，二，三一-", "一，二，三——"),
    ("扫描中—一监测到未知访客。", "扫描中——监测到未知访客。"),
    ("「收容所」.这名字怪吓人的！", "「收容所」……这名字怪吓人的！"),
    ("这是唯一一次机会，别一一道来了。", "这是唯一一次机会，别一一道来了。"),
])
def test_brackets_and_marks_are_mended(raw, clean):
    assert normalize_line(raw) == clean


def test_someone_unnamed_has_one_name():
    assert {normalize_name(name) for name in ("???", "？？？", "？?？", "？??")} == {"？？？"}
    assert normalize_name("沧海&???") == "沧海&？？？"


def test_a_line_read_again_with_other_marks_is_still_the_same_line():
    # "「开拓」陨落之地……？" stayed on screen for two seconds and was saved four times.
    committer, saved = LineCommitter(), []
    for n, line in enumerate(("「开拓陨落之地.……？?", "开拓」陨落之地……？", "『开拓」陨落之地……？?", "开拓！陨落之地……?")):
        saved += [committer.offer(Subtitle("姬子", line), n), committer.due(n + 1.6)]
    saved += [committer.offer(Subtitle("三月七", "不、不过，我们真要按那个人说的做吗？"), 9), committer.flush()]
    assert [s.speaker for s in saved if s] == ["姬子", "三月七"]
    # A line fading out is read without its end.
    committer = LineCommitter("沧海\n……怎么突然有点发晕……")
    assert committer.offer(Subtitle("沧海", "……怎么突然有点发"), 0) is None and committer.pending is None


def test_a_reveal_that_pauses_is_saved_whole():
    committer = LineCommitter()
    assert committer.offer(Subtitle("沧海", "你……不过是我要战胜的"), 0) is None
    assert committer.due(3) is None  # the voice pauses here
    committer.offer(Subtitle("沧海", "你……不过是我要战胜的下一个「自己」。"), 4)
    assert committer.due(5.6).line == "你……不过是我要战胜的下一个「自己」。"


def test_golden_words_count_as_text():
    # Key words are printed in gold (209, 191, 154 on average): the last ones went unnoticed.
    image = np.full((40, 100, 3), 40, np.uint8)
    image[10:30, 20:60] = (154, 191, 209)  # BGR
    image[10:30, 70:90] = (110, 140, 190)  # skin
    mask = text_mask(image)
    assert mask[5:15, 10:30].all() and not mask[:, 35:].any()


def test_a_short_line_after_a_short_line_is_a_new_line():
    # Second live playtest: "这是……" then "完蛋了，是身体在报警！", which was never read. In a
    # wide box two short lines differ by less than NEW.
    def short(*columns):
        image = np.zeros((H, W, 3), np.uint8)
        image[48:78, 700:760] = 255  # the speaker's name stays
        for x in columns:
            image[108:130, x:x + 14] = 255
        return text_mask(image)

    gate = FrameGate()
    first, second, grown = short(680, 706), short(590, 616, 642, 720), short(590, 616, 642, 720, 746)
    assert [gate.check(first), gate.check(first)] == [None, "read"]
    assert [gate.check(second), gate.check(second)] == [None, "read"] and gate.serial == 2
    assert gate.check(grown) != "read" and gate.serial == 2  # the same line, one character longer


def test_the_numbers_of_a_fight_are_not_a_dialogue():
    # Second live playtest: a fight was saved as "10000" saying "3315 20 1/8 3317".
    assert not meaningful(Subtitle("10000", "3315 20 1/8 3317"))
    assert not meaningful(Subtitle("三月七", "沧"))  # the reveal has just begun
    assert meaningful(Subtitle("三月七", "喂！"))
    assert meaningful(Subtitle("？？？", "……")) and meaningful(Subtitle("P46", "3，2，1！"))


def test_the_distance_to_the_quest_is_not_part_of_the_line():
    results = [box("菲尔德专员", .50, .25, .11, 38), box("我只能提前说声抱歉了。", .50, .46, .40, 31),
               box("1米", .46, .57, .02, 20)]
    assert assemble(results, W, H)[0] == Subtitle("菲尔德专员", "我只能提前说声抱歉了。")


def test_people_talking_while_walking_have_a_shorter_line():
    # Level with the name, which stands in its gap.
    frame = np.full((H, W, 3), 60, np.uint8)
    assert spoken(frame) == 0
    frame[33, 364:648] = frame[33, 812:1095] = 120
    assert spoken(frame) > .9


def scene():
    """A standing dialogue: its hairline, a gold name and two characters of the line."""
    frame = np.full((H, W, 3), 40, np.uint8)
    frame[93, 26:1434] = 110
    frame[52:78, 700:726] = frame[52:78, 734:760] = (150, 190, 255)  # BGR
    for x in (704, 730):
        frame[108:130, x:x + 20] = 245
    return frame


def caption_strip(words=((800, 0.68),), scene=60, height=76):
    """The strip a cut-scene prints its captions in: (width, middle row) of each centred line."""
    strip = np.full((height, W, 3), scene, np.uint8)
    for width, row in words:
        for x in range(round(W / 2 - width / 2), round(W / 2 + width / 2), 30):  # 26 px letters, thin strokes
            for stroke in (0, 11, 23):
                strip[round(height * row) - 13:round(height * row) + 13, x + stroke:x + stroke + 3] = 250
    return strip


def test_a_cut_scene_caption_is_moved_to_where_lines_are_read():
    one = caption(caption_strip(), (H, W, 3))
    assert one.shape == (H, W, 3) and one.max() == 250
    assert not one[:round(.4 * H)].any(), "nothing where a name stands"
    two = caption(caption_strip(((1100, .25), (160, .68))), (H, W, 3))
    assert (two == 250).sum() > (one == 250).sum() and two[round(.45 * H) + 19].any()
    gate = FrameGate()  # the scene moves behind it, the caption is read once
    frames = [caption(caption_strip(scene=scene), (H, W, 3)) for scene in (60, 110, 170, 90)]
    assert [gate.check(*words_mask(frame)) for frame in frames] == [None, "read", None, None]


def test_what_else_shows_in_those_rows_is_no_caption():
    shape = (H, W, 3)
    assert caption(caption_strip(()), shape) is None
    assert caption(caption_strip(((25, .68),)), shape) is None  # an icon
    assert caption(np.roll(caption_strip(), 90, axis=1), shape) is None  # off centre: health, skill points
    assert caption(caption_strip(scene=240), shape) is None  # a white flash
    assert caption(caption_strip(((1100, .25),)), shape) is None  # only the upper row: not where one line goes
    lights = caption_strip()
    lights[40:60, 40:60] = lights[45:70, 1300:1330] = 255  # sparks at the sides
    assert caption(lights, shape) is not None


def test_a_caption_of_two_lines_has_no_speaker():
    # "你是……" under a longer line, or a short first line, must not turn into a name and its line.
    results = [box("再见了，拉格沃克。", .50, .53, .20, 34), box("记得要给我们写信啊。", .50, .63, .22, 28)]
    frame = caption(caption_strip(((300, .25), (320, .68))), (H, W, 3))
    assert read_subtitle(frame, lambda image: (results, None)) == Subtitle("", "再见了，拉格沃克。记得要给我们写信啊。")


def test_what_moves_behind_the_words_is_not_a_new_line():
    # Second live playtest: 56% of the OCR in the busiest ten minutes read the line on screen
    # again, and lines clicked through quickly were saved up to 29 s late.
    frames = [scene() for _ in range(4)]
    for n, frame in enumerate(frames):  # a bright floor rising, a light passing over the name
        frame[230 - 10 * n:] = 230
        frame[:30, 300 * n:300 * n + 300] = 230
    gate = FrameGate()
    assert [gate.check(*words_mask(frame)) for frame in frames] == [None, "read", None, None]


def test_a_name_ocr_missed_is_read_from_its_own_place():
    # "三月七" over her own skirt, and "？？？", came out as lines nobody spoke.
    calls = []

    def engine(image):
        calls.append(image.shape)
        return ([box("我们这次，可得多加小心啊。", .50, .46, .40, 31)] if len(calls) == 1
                else [box("???", .5, .5, .1, 60, .74)], None)

    assert read_subtitle(scene(), engine) == Subtitle("？？？", "我们这次，可得多加小心啊。")
    assert len(calls) == 2 and calls[1][0] < H  # only the name, not the box again
    calls.clear()
    plain = np.zeros((H, W, 3), np.uint8)  # narration on black has no name to look for
    assert read_subtitle(plain, engine).speaker == "" and len(calls) == 1


def test_a_full_stop_that_came_last_is_added_to_the_line():
    committer = LineCommitter()
    committer.offer(Subtitle("丹恒", "无论如何，先尽量配合他吧"), 0)
    assert committer.offer(Subtitle("丹恒", "论如何，先尽量配合他吧。"), 1) is None
    assert committer.due(2).line == "无论如何，先尽量配合他吧。"


def test_a_line_said_while_walking_is_not_taken_for_a_name():
    # It is printed where a standing dialogue has its name, and OCR had missed the name.
    frame = np.full((H, W, 3), 60, np.uint8)
    frame[33, 364:648] = frame[33, 812:1095] = 120
    reads = iter([[box("前面的路，断了？", .4976, .297, .138, 30), box("停止追踪", .90, .30, .07, 32)],
                  [box("三月七", .5, .5, .3, 60)]])
    assert read_subtitle(frame, lambda image: (next(reads), None)) == Subtitle("三月七", "前面的路，断了？")


def test_a_faint_pair_in_the_right_places_is_a_line():
    results = [box("???", 724 / W, 66 / H, 99 / W, 38, .64), box("你是....", 730 / W, 119 / H, 101 / W, 38, .65)]
    assert read_subtitle(scene(), lambda image: (results, None)) == Subtitle("？？？", "你是……")
    # A long line in two pieces is one line; a choice on the right is not part of it.
    results = [box("姬子", .5, .25, .04, 38), box("先讨论到这吧。", .40, .46, .20, 30),
               box("信息有限。", .58, .46, .14, 30), box("好的。", .85, .60, .06, 30)]
    assert read_subtitle(scene(), lambda image: (results, None)) == Subtitle("姬子", "先讨论到这吧。信息有限。")
    results[2] = box("信息有限。", .68, .46, .14, 30)  # a golden word between them went unread
    assert read_subtitle(scene(), lambda image: (results, None)).line == "先讨论到这吧。信息有限。"


def test_a_panel_with_a_rule_of_its_own_is_not_a_dialogue():
    reads = iter([[box("奖励预览", .29, .46, .06, 27), box("40", .60, .46, .02, 27)], []])
    assert read_subtitle(scene(), lambda image: (next(reads), None)) == Subtitle()


@pytest.mark.parametrize(("text", "kept"), [
    ("狸狸福利66狸狸福利", False), ("福利等级达到90级后", False),
    ("天才俱乐部#81号会员，生命领域的大师。", True), ("天空中漂浮着的一道道身影", True)])
def test_the_numbers_of_a_menu_are_not_narration(text, kept):
    page = np.zeros((H, W, 3), np.uint8)
    assert bool(read_subtitle(page, lambda image: ([box(text, .5, .5, .3, 30)], None)).line) is kept
