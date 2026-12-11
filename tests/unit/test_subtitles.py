import numpy as np
import pytest

from astral_agents.subtitles import (
    FrameGate,
    LineCommitter,
    Subtitle,
    assemble,
    canonical_speaker,
    meaningful,
    normalize_line,
    normalize_name,
    read_subtitle,
    replay,
    replay_changes,
    text_mask,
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
