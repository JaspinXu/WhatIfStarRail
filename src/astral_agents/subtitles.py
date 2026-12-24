"""From a screen frame to one subtitle: cheap change gating, fast OCR, layout-aware assembly.

Measured on a 14-minute live Star Rail session (see docs/capture-eval.zh-CN.md):

* Reading every sample with OCR and waiting for two equal reads missed ~75% of
  auto-played lines: OCR took ~1.7 s, so a line had to stay 4–8 s to be saved.
  Now a sample costs a few milliseconds (bright-text pixel mask); OCR runs once,
  only when that mask has held still for one sample and differs from the last read.
* RapidOCR's default detector upscales the short side to 736 px (a 1459×259 strip
  became ~4144×736) and runs an orientation classifier subtitles never need.
  ``OCR_OPTIONS`` halves the time with the same text on 120 real frames.
* Dialogue sits on the screen's centre line: the speaker name above, larger, and
  the line below. Choice buttons, quest trackers and reward panels sit off-centre,
  so rows far from the centre are dropped, and the speaker comes from layout
  instead of guessing from punctuation (names like "@欢笑！怜悯！" exist).
"""
from __future__ import annotations

import re
import threading
from dataclasses import dataclass

# One thread: onnxruntime's default uses every core and spin-waits on them. Measured on a
# 20-thread CPU, a subtitle took 705 ms and 13.6 s of CPU time that way, 433 ms and 0.43 s
# with one thread; the game needs those cores more than OCR saves with a few more.
OCR_OPTIONS = {"Det.limit_type": "max", "Det.limit_side_len": 1500, "Det.box_thresh": 0.3,
               "Global.use_cls": False, "Global.log_level": "critical",
               "EngineConfig.onnxruntime.intra_op_num_threads": 1,
               "EngineConfig.onnxruntime.inter_op_num_threads": 1}
CENTRE_TOLERANCE = 0.12   # of the region width
NAME_HEIGHT_RATIO = 1.1   # the name is set in a larger font than the line below it
NAME_ZONE = 0.36          # names sit in the upper third; lines start near the middle
RELAXED = 0.5             # confidence floor for the line under a confidently read name
FAINT_NAME = 0.6          # names are set in a stylised gold face that OCR scores ~0.7
STILL, NEW, INK = 0.004, 0.01, 0.002
# A paused typewriter reveal is often read before its last few characters, which change
# the mask by only 0.3-0.8% (below NEW); a box still fading in reads as nothing. A settled
# change above RECHECK is queued as "maybe", and the reader OCRs it (at most RECHECKS
# times a line) only if the line's last read stopped mid-sentence or came back empty:
# shimmer behind the translucent box moves the mask as much, and OCR costs CPU in game.
RECHECK, RECHECKS = 0.002, 2

_CJK = "\\u3400-\\u9fff"  # CJK unified ideographs incl. extension A, as a regex range
_DOTS = re.compile(rf"(?<=[{_CJK}])\s*[·•・‧.．]+\s*(?=[{_CJK}])")
_WORD = re.compile(rf"[{_CJK}A-Za-z0-9]")
# A speaker's whole line can be a pause or a gasp: "……", "——", "？！". A lone "。" beside
# a name is OCR noise, not a line.
_PAUSE = re.compile(r"[…—？！?!.。~～]*[…—？！?!][…—？！?!.。~～]*")
# Tutorial hints share the dialogue's centre line ("鼠标右键和键盘Q键可以快速旋转芯片");
# such a frame is a minigame or menu, not dialogue.
_UI_HINT = re.compile(r"鼠标|键盘|[左右]键|快捷键|点击屏幕|按住")
# Minigames label their keys anywhere on screen ("空格", "Tab"): the text there is a tutorial.
_KEY_LABEL = re.compile(r"(?:空格|空格键|Tab|TAB|Esc|ESC|Shift|Ctrl|Alt)")
_DISTANCE = re.compile(r"\d{1,4}\s*米")  # how far the quest is, floating under the line


def ocr_engine():
    """Callable ``engine(bgr) -> (rows, seconds)``; rows are ``[box, text, score]`` or None.

    ``rapidocr`` 3.x is the maintained package (``rapidocr_onnxruntime`` stops at Python
    3.12). It is pinned to the PP-OCRv4 mobile models the old package shipped, so reads
    and the replay baselines stay comparable; installs from before 0.5.1 fall back to it.
    """
    try:
        from rapidocr import EngineType, LangDet, LangRec, ModelType, OCRVersion, RapidOCR
    except ImportError:
        from rapidocr_onnxruntime import RapidOCR as Legacy

        return Legacy(**{_LEGACY_PREFIX.sub(lambda m: "det_" if m[0] == "Det." else "", k): v
                         for k, v in OCR_OPTIONS.items() if k != "Global.log_level"})
    models = {}
    for stage, lang in (("Det", LangDet.CH), ("Rec", LangRec.CH)):
        models.update({f"{stage}.engine_type": EngineType.ONNXRUNTIME, f"{stage}.lang_type": lang,
                       f"{stage}.model_type": ModelType.MOBILE, f"{stage}.ocr_version": OCRVersion.PPOCRV4})
    engine = RapidOCR(params={**OCR_OPTIONS, **models})

    def read(image):
        out = engine(image)
        if out.boxes is None or not out.txts:
            return None, out.elapse
        return [[box.tolist(), text, float(score)]
                for box, text, score in zip(out.boxes, out.txts, out.scores, strict=True)], out.elapse

    return read


_LEGACY_PREFIX = re.compile(r"^(?:Det\.|Global\.|EngineConfig\.onnxruntime\.)")
_SHARED_OCR = None
_SHARED_OCR_LOCK = threading.Lock()
_OCR_CALL_LOCK = threading.Lock()


def shared_ocr_engine():
    """Process-wide RapidOCR instance serialised by a lock: CaptureService and
    OverlayApi.read_screen share one ~100 MB ONNX session instead of loading two."""
    global _SHARED_OCR
    if _SHARED_OCR is not None:
        return _SHARED_OCR
    with _SHARED_OCR_LOCK:
        if _SHARED_OCR is None:
            raw = ocr_engine()

            def locked_read(image):
                with _OCR_CALL_LOCK:
                    return raw(image)

            _SHARED_OCR = locked_read
        return _SHARED_OCR


def screen():
    """An mss screen grabber: ``mss.MSS`` since 10.2 (``mss.mss`` is deprecated there), ``mss.mss`` before."""
    import mss

    return (getattr(mss, "MSS", None) or mss.mss)()


def grab(region):
    """BGR pixels of the region; images never leave this process. A new grabber every time: opening
    one takes 0.06 ms of the 5 ms a grab does, and one kept across a change of display mode (the
    game going full screen) would go on reading the old one."""
    import numpy as np

    with screen() as shooter:
        return np.array(shooter.grab(region))[:, :, :3]


def text_mask(frame):
    """Near-white pixels at half resolution: subtitles, not most of the 3D scene. The game
    prints key words in gold, half of whose pixels are darker than that: counted as well, or
    a line's last golden words arrive unnoticed (second live playtest)."""
    import numpy as np

    half = frame[::2, ::2].astype(np.int16)
    blue, green, red = half[..., 0], half[..., 1], half[..., 2]
    gold = (red > 185) & (green > 160) & (abs(red - blue - 55) < 25) & (abs(red - green - 18) < 14)
    return (half.mean(axis=2) > 185) | gold


# While a dialogue is on screen Star Rail rules a hairline between the speaker's name and the
# line, nearly the whole width of the subtitle box. Row and ends as fractions of that box
# (1459x259 on 1920x1080, playtest 2026-12-24: 677 frames at 0.9 or more, the rest under 0.6).
RULE_ROW, RULE_ENDS = 0.359, (0.018, 0.983)


# People talking while the player walks get a shorter line, level with the name, which stands
# in its gap (51 of 53 such frames of the second live playtest).
WALK_ROW, WALK_SPANS = 0.129, ((0.254, 0.384), (0.617, 0.747))
RULED = 0.75  # a dialogue is on screen from this share of its hairline
# Where each layout prints: rows of the name (always centred), rows and columns of the line.
STAND_TEXT, WALK_TEXT, NAME_COLS = (0.385, 0.72), (0.22, 0.60), (0.3, 0.7)
STAND, WALK = ((0.15, 0.345), STAND_TEXT, (0, 1)), ((0.05, 0.21), WALK_TEXT, (0.24, 0.76))


def dialogue_rule(frame):
    """Share of that hairline that is there, 0 to 1: brighter than what is just above and below."""
    return _hairline(frame, RULE_ROW, ((RULE_ENDS[0] + 0.012, RULE_ENDS[1] - 0.013),))


def layout(frame):
    """STAND or WALK if a dialogue's hairline is there, else None."""
    if dialogue_rule(frame) > RULED:
        return STAND
    return WALK if _hairline(frame, WALK_ROW, WALK_SPANS) > RULED else None


def words_mask(frame):
    """``text_mask`` of only the name and the line, once a dialogue shows where they are, and
    the rows of the line. A bright coat or a light moving behind the words is not a new line:
    more than half of the OCR in the second live playtest read the same line again for that."""
    mask = text_mask(frame)
    found = layout(frame)
    if not found:
        return mask, STAND_TEXT
    name, rows, cols = found
    kept = mask & False
    for part in (_part(mask, name, NAME_COLS), _part(mask, rows, cols)):
        kept[part] = mask[part]
    return kept, rows


# Rows of a cut-scene's captions in ``screen_owner.CAPTION_BOX``: the upper of two lines, and
# the lower one, which is always there. The game centres them within 1% of the width.
CAPTION_LINES, CAPTION_CENTRE = ((0.04, 0.455), (0.455, 0.90)), 0.02


def caption(strip, shape):
    """A cut-scene's caption as a frame of ``shape`` (the dialogue box's): the text where a
    dialogue prints its line, black everywhere else. None when the strip shows no caption:
    white, centred, as tall as a line of text. A fight puts its numbers in the same rows, but
    left and right; the scene behind is dimmed so that its moving lights are not taken for text."""
    import numpy as np
    from PIL import Image, ImageFilter

    height, width = strip.shape[:2]
    ink = strip.min(axis=2) > 205
    lines = [(round(height * a), round(height * b)) for a, b in CAPTION_LINES]
    found = [_centred(ink[top:bottom]) for top, bottom in lines]
    if not found[1]:
        return None
    frame = np.zeros((*shape[:2], 3), np.uint8)
    top = round(shape[0] * 0.45)
    if shape[1] != width or top + height > shape[0]:
        return None
    for (first, last), cols in zip(lines, found, strict=True):
        if cols:
            part = (slice(first, last), slice(max(0, cols[0] - 8), cols[1] + 9))
            near = np.asarray(Image.fromarray(ink[part]).convert("L").filter(ImageFilter.MaxFilter(5))) > 0
            frame[top:top + height][part] = np.where(near[..., None], strip[part], strip[part] // 3)
    return frame


def _centred(ink):
    """First and last column of the line of text across the middle, or None."""
    import numpy as np

    tall, width = ink.shape
    cols = np.flatnonzero(ink.any(axis=0))
    if not cols.size:
        return None
    # Words stand closer together than a line is tall; a light further off is not part of them.
    for run in np.split(cols, np.flatnonzero(np.diff(cols) > tall) + 1):
        first, last = int(run[0]), int(run[-1])
        if abs((first + last) / 2 / width - 0.5) > CAPTION_CENTRE or last - first < 1.5 * tall:
            continue
        rows = np.flatnonzero(ink[:, first:last + 1].any(axis=1))
        if rows[-1] - rows[0] >= 0.5 * tall and 0.03 < ink[:, first:last + 1].mean() < 0.45:
            return first, last
    return None


def _part(image, rows, cols):
    height, width = image.shape[:2]
    return (slice(round(height * rows[0]), round(height * rows[1])),
            slice(round(width * cols[0]), round(width * cols[1])))


def spoken(frame):
    """The same for either layout: is anyone's line on screen, standing or walking?"""
    return max(dialogue_rule(frame), _hairline(frame, WALK_ROW, WALK_SPANS))


def _hairline(frame, at, spans):
    import numpy as np

    height, width = frame.shape[:2]
    scale = height / 259
    row, reach, step = round(height * at), max(1, round(scale)), max(2, round(3 * scale))
    if row - reach - step < 0 or row + reach + step >= height:
        return 0.0
    strip = frame[row - reach - step:row + reach + step + 1]
    grey = np.concatenate([strip[:, round(width * a):round(width * b)] for a, b in spans], axis=1)
    grey = grey.astype(np.int16).mean(axis=2)
    return max(float((2 * grey[y] - grey[y - step] - grey[y + step] > 6).mean())
               for y in range(step, step + 2 * reach + 1))


def change(a, b):
    return 1.0 if a is None or b is None or a.shape != b.shape else float((a != b).mean())


def extends(older, newer):
    """True if ``newer`` shows ``older`` plus more text: the typewriter still printing the
    same line. Compared inside ``older``'s ink box only: at half resolution Chinese glyphs
    overlap a lot, and a bright band of scenery lit in both frames would make a different,
    longer line look like ``older`` plus more."""
    if older is None or newer is None or older.shape != newer.shape:
        return False
    ink = older.sum()
    if not ink or newer.sum() <= ink:
        return False
    rows, cols = older.any(1).nonzero()[0], older.any(0).nonzero()[0]
    box = (slice(rows[0], rows[-1] + 1), slice(cols[0], cols[-1] + 1))
    return (older[box] ^ newer[box]).sum() <= 0.1 * ink


def replaced(older, newer, rows=STAND_TEXT):
    """True if most of ``older``'s words are gone: another line, however short. Looks only at
    the rows the line is printed on; what shines through the box elsewhere says nothing."""
    rows = slice(*(round(older.shape[0] * row) for row in rows))
    ink = older[rows].sum()
    return bool((older[rows] & newer[rows]).sum() < 0.6 * ink) if ink else bool(newer[rows].any())


class FrameGate:
    """Decide which samples deserve OCR.

    A frame is read once its text pixels held still since the previous sample
    (typewriter reveals keep changing) and differ from the frame read last. Each new
    line gets a ``serial``. Smaller settled changes are offered as "refresh" (see
    ``RECHECK``). A line replaced before it ever held still is read from the one sample
    that showed it.
    """

    def __init__(self):
        self.previous = None
        self.read = None
        self.glimpse = None
        self.serial = 0
        self.fuller = False  # this sample shows the line read last, with a little more ink

    def reset(self):
        """Forget motion history, e.g. after the game was covered."""
        self.previous = self.glimpse = None

    def check(self, mask, rows=STAND_TEXT):
        """Return "read", "clear" (the text box is gone), "refresh" (the same line settled a
        little differently: a fuller frame for a read that may still wait in the queue),
        "glimpse" (read the previous sample: its line was replaced before it held still)
        or None. ``rows``: where the line is printed (see ``words_mask``)."""
        still = change(mask, self.previous) < STILL
        self.previous, self.fuller = mask, False
        if not still:
            return self._moving(mask)
        self.glimpse = None
        if mask.mean() <= INK:
            cleared = self.read is not None
            self.read = None
            return "clear" if cleared else None
        moved = change(mask, self.read)
        # One short line after another ("这是……", "完蛋了，是身体在报警！") stays below NEW.
        if moved > NEW or (moved > RECHECK and replaced(self.read, mask, rows)):
            self.serial, self.read = self.serial + 1, mask
            return "read"
        if moved > RECHECK and mask.sum() >= self.read.sum():  # settling or fading in, not fading out
            return "refresh"  # offered until refreshed() takes it
        self.fuller = mask.sum() > self.read.sum()
        return None

    def _moving(self, mask):
        """A sample still changing. A player clicking twice a second can replace a line
        after a single sample; a typewriter adding to its own line, or the line just read
        fading out, is not a replacement."""
        seen, self.glimpse = self.glimpse, None
        decision = None
        if seen is not None and change(mask, seen) > NEW and not extends(seen, mask):
            self.serial, self.read = self.serial + 1, seen
            decision = "glimpse"
        if mask.mean() > INK and change(mask, self.read) > NEW and not extends(mask, self.read):
            self.glimpse = mask  # new text, not yet read
        return decision

    def refreshed(self, mask):
        """The sampler queued ``mask`` for the current line (swapped in or as "maybe")."""
        self.read = mask


@dataclass(frozen=True)
class Subtitle:
    speaker: str = ""
    line: str = ""

    @property
    def text(self):
        return f"{self.speaker}\n{self.line}" if self.speaker else self.line


def normalize_name(name):
    """OCR doubles or spaces the middle dot: 蒂玛··声波 / 蒂玛· 声波 → 蒂玛·声波. Someone not yet
    introduced is "？？？" in the game and any mix of ? and ？ to OCR."""
    name = _DOTS.sub("·", name.strip()).replace("?", "？")
    return "？？？" if name and not name.strip("？") else name


_ELLIPSIS = re.compile(r"(?:…+[.．]+|\.{2,}|。{2,}|…+|·{3,})")
_LONE_DOT = re.compile(rf"(?<=[{_CJK}」』])[.．](?=[{_CJK}]|$)")
_PUNCT = "，。！？、；：「」『』“”‘’（）…—,.!?;:"
# "——" comes out as "一一". All 29 of them in 615 lines saved from the game were dashes, so it
# stays 一一 only where the words say so: 唯一一次, 万一一个, 一一对应, 一一道来.
_ONE_BY_ONE = ("对应|列举|列出|道来|说明|解释|介绍|告知|奉告|排查|检查|核对|验证|应验|击破|击败|解决|回答|作答|"
               "答复|记下|记录|拜访|道别|告别|过目|清点|实现|兑现|细数|拆解|化解|转达|问候|归还|归位|呈现|浮现|"
               "展示|展现|见证|破解|找回|回应|回复|满足|照办")
_DASH = re.compile(rf"(?<![唯万统第逐之同专单均划合独如初其])一一(?!一|{_ONE_BY_ONE})|一-+|-+一|--+|一—(?!—)|(?<!—)—一")


def normalize_line(line):
    """OCR reads "……" as ".." / "..." / a lone "." after a Chinese character, and "——"
    as "一一" (see ``_DASH``)."""
    line = _DASH.sub("——", _LONE_DOT.sub("……", _ELLIPSIS.sub("……", line)))
    line = re.sub(rf"^[.．·](?=[{_CJK}「])", "……", line)
    return mend_brackets(re.sub(r"(?<=[」』】])2$", "？", line))


def mend_brackets(line):
    """OCR takes a small 」 for 】 and 「 for 【 or 『. A pair that does not match is 「」, and so
    is a 【 or 】 left alone: the dialogue does not use them."""
    chars, opened = list(line), []
    if line.count("【") != line.count("】"):
        chars = list(line.replace("【", "「").replace("】", "」"))
        line = "".join(chars)
    for i, char in enumerate(line):
        if char in "「『【":
            opened.append(i)
        elif char in "」』】" and opened:
            start = opened.pop()
            if "「『【".index(line[start]) != "」』】".index(char):
                chars[start], chars[i] = "「", "」"
    return "".join(chars)


def _join(parts):
    text = ""
    for part in parts:
        if text and text[-1].isascii() and text[-1].isalnum() and part[:1].isascii() and part[:1].isalnum():
            text += " "
        text += part
    return text


def _rows(results, floor):
    boxes = []
    for box, text, score in results or []:
        text = str(text).strip()
        if float(score) < floor or not text:
            continue
        xs = [point[0] for point in box]
        ys = [point[1] for point in box]
        boxes.append({"x0": min(xs), "x1": max(xs), "y0": min(ys), "y1": max(ys),
                      "text": text, "score": float(score)})
    boxes.sort(key=lambda b: (b["y0"] + b["y1"]) / 2)
    lines = []
    for b in boxes:
        height, middle = b["y1"] - b["y0"], (b["y0"] + b["y1"]) / 2
        last = lines[-1] if lines else None
        if last and abs(middle - last["middle"]) < max(height, last["height"]) / 2:
            last["boxes"].append(b)
            last["height"] = max(last["height"], height)
        else:
            lines.append({"boxes": [b], "middle": middle, "height": height})
    rows = []
    for line in lines:
        # Boxes on one baseline but far apart are separate UI pieces (a reward panel
        # level with the speaker name), not one wrapped sentence.
        ordered = sorted(line["boxes"], key=lambda b: b["x0"])
        groups = [[ordered[0]]]
        for b in ordered[1:]:
            if b["x0"] - groups[-1][-1]["x1"] > 2 * line["height"]:
                groups.append([b])
            else:
                groups[-1].append(b)
        rows += [{"middle": line["middle"], "height": max(b["y1"] - b["y0"] for b in group),
                  "boxes": group, "text": _join([b["text"] for b in group]),
                  "x0": group[0]["x0"], "x1": max(b["x1"] for b in group),
                  "bottom": max(b["y1"] for b in group), "score": min(b["score"] for b in group)}
                 for group in groups]
    return rows


def assemble(results, width, height, confidence=0.75, *, speaker_allowed=True):
    """Return (Subtitle, zoom_from_y). zoom_from_y is set when only a name was found."""
    floor = min(confidence, RELAXED)
    every = _rows([r for r in results or [] if not _DISTANCE.fullmatch(str(r[1]).strip())], floor)
    if any(_KEY_LABEL.fullmatch(r["text"]) for r in every):
        return Subtitle(), None
    rows = [r for r in every
            if abs((r["x0"] + r["x1"]) / 2 - width / 2) <= CENTRE_TOLERANCE * width
            and (len(r["text"]) > 1 or re.match(rf"[{_CJK}]", r["text"]))]  # stray "O", "+"
    sure = [r for r in rows if r["score"] >= confidence]
    if not sure or any(_UI_HINT.search(r["text"]) for r in rows):
        return Subtitle(), None
    first = sure[0]
    # The name face reads faintly: a short row above the first sure line, in the name zone
    # and set larger than the lines below it, is still the speaker.
    above = [r for r in rows if r["middle"] < first["middle"]]
    if speaker_allowed and above and first["middle"] >= NAME_ZONE * height:
        name = above[-1]
        lines = [r for r in rows if r["middle"] > name["middle"]]
        heights = sorted(b["y1"] - b["y0"] for r in lines for b in r["boxes"])
        if (name["score"] >= FAINT_NAME and len(name["text"]) <= 12 and name["middle"] < NAME_ZONE * height
                and name["height"] >= NAME_HEIGHT_RATIO * heights[len(heights) // 2]):
            return Subtitle(normalize_name(name["text"]), _join([r["text"] for r in lines])), None
    # Under a confidently read name, a short faint line ("呵……") still counts.
    below = [r for r in rows if r["middle"] > first["middle"]]
    if speaker_allowed and len(first["text"]) <= 16:
        upper = first["middle"] < NAME_ZONE * height
        if below:
            heights = sorted(b["y1"] - b["y0"] for r in below for b in r["boxes"])
            if upper or first["height"] >= NAME_HEIGHT_RATIO * heights[len(heights) // 2]:
                return Subtitle(normalize_name(first["text"]), _join([r["text"] for r in below])), None
        elif upper:
            # A lone name in the upper part: the line is not shown yet, or too small to detect.
            return Subtitle(normalize_name(first["text"]), ""), first["bottom"]
    return Subtitle("", _join([r["text"] for r in sure])), None


def assemble_placed(results, width, height, found):
    """``assemble`` for a known layout (see ``layout``): the name and the line are where the
    game prints them, so nothing is guessed from size or centring, and being there is worth
    more than OCR's confidence. Walking, a line whose name was missed used to pass for the
    name ("前面的路，断了？" at 0.99 was dropped); a short pair at 0.65 was dropped too."""
    (rows, text_rows, cols), names, lines = found, [], []
    for box, text, score in results or []:
        text, middle = str(text).strip(), sum(p[1] for p in box) / len(box) / height
        left, right = min(p[0] for p in box) / width, max(p[0] for p in box) / width
        if not text or float(score) < RELAXED or _DISTANCE.fullmatch(text) or _KEY_LABEL.fullmatch(text):
            continue
        if rows[0] <= middle <= rows[1] and NAME_COLS[0] <= (left + right) / 2 <= NAME_COLS[1]:
            names += [(box, text)] if float(score) >= FAINT_NAME else []
        elif text_rows[0] <= middle <= text_rows[1] and cols[0] <= left and right <= cols[1]:
            lines.append((box, text, score))
    name = normalize_name("".join(text for _, text in sorted(names, key=lambda n: n[0][0][0])))
    # Lines are centred and print from the left: a row with nothing left of the middle is UI.
    pieces = _rows(lines, RELAXED)
    starts = [piece for piece in pieces if piece["x0"] <= width / 2]
    line = _join([piece["text"] for piece in pieces
                  if any(abs(piece["middle"] - s["middle"]) < s["height"] / 2 for s in starts)])
    if line:
        return Subtitle(name, line), None
    return Subtitle(name, ""), max((p[1] for box, _ in names for p in box), default=height * (found[0][0] + 0.18))


def canonical_speaker(name, known, threshold=0.8):
    """Snap an OCR variant (尘灵灵H, @欢笑！怜！) to a speaker already seen in this scene."""
    from difflib import SequenceMatcher

    if not name or name in known:
        return name
    best = max(known, key=lambda k: SequenceMatcher(None, name, k).ratio(), default="")
    if best and SequenceMatcher(None, name, best).ratio() >= threshold:
        return best
    return name


def mend_speaker(name, known, people):
    """OCR reads the gold name face 绯英 as 排英 / 维英 / 继英. A name that is no character
    in the lore, one character away from exactly one that is and that already spoke in
    this scene, is that character. Real names are never touched, and 青镞 does not become
    青雀 unless 青雀 is the one talking."""
    if not name or name in people:
        return name
    near = [p for p in people if len(p) == len(name) and sum(a != b for a, b in zip(p, name, strict=True)) == 1]
    return near[0] if len(near) == 1 and near[0] in known else name


def meaningful(subtitle):
    """A speaker needs any line ("呵……" counts, and so does a bare "……": people fall silent
    in Star Rail, first live playtest); narration needs two Chinese characters, which
    rules out stray letters ("D") and reward numbers ("5000"). Narration of four
    characters or fewer with no punctuation is a UI label ("开始营业"), not a sentence."""
    if subtitle.speaker:
        if not re.search(rf"[{_CJK}A-Za-z？?]", subtitle.speaker):
            return False  # "10000" over "3315 20 1/8": the numbers of a fight
        if re.fullmatch(rf"[{_CJK}]", subtitle.line.strip()):
            return False  # the first character of a reveal; "嗯。" and "嗯……" have their marks
        return bool(_WORD.search(subtitle.line) or _PAUSE.fullmatch(subtitle.line.strip()))
    line = subtitle.line.strip()
    if len(line) <= 4 and not re.search(rf"[{_PUNCT}]", line):
        return False
    return len(re.findall(rf"[{_CJK}]", line)) >= 2


DOT_INK = 4000  # bright pixels in the band; six dots at 1080p are about 100


def _blobs(mask):
    """(x, y, w, h, area) of each 8-connected region of a small boolean mask.

    Pure Python on purpose: only a few hundred pixels are lit when it matters, and it
    keeps the check working where OpenCV is not installed."""
    todo = set(zip(*(axis.tolist() for axis in mask.nonzero()), strict=True))
    boxes = []
    while todo:
        start = todo.pop()
        stack, area = [start], 0
        top, bottom, left, right = start[0], start[0], start[1], start[1]
        while stack:
            y, x = stack.pop()
            area += 1
            top, bottom, left, right = min(top, y), max(bottom, y), min(left, x), max(right, x)
            for near in ((y + dy, x + dx) for dy in (-1, 0, 1) for dx in (-1, 0, 1)):
                if near in todo:
                    todo.remove(near)
                    stack.append(near)
        boxes.append((left, top, right - left + 1, bottom - top + 1, area))
    return boxes


def ellipsis_below(frame, top, size):
    """True if the line under a name is only "……". OCR's detector finds no text in six
    dots, so count them: small, alike, evenly spaced on one row and centred. The band
    starts below the ornament under the name and ends above the page dots at the bottom
    (both measured on 1080p frames of the first live playtest, in name heights)."""
    import numpy as np

    height, width = frame.shape[:2]
    y0, y1 = int(top + 0.45 * size), int(min(height, top + 1.6 * size))
    if size <= 0 or y1 - y0 < 3:
        return False
    band = np.asarray(frame[y0:y1]).mean(axis=2) > 185
    if band.sum() > DOT_INK:
        return False  # far more light than a row of dots: text or scenery
    dots = []
    for x, y, w, h, area in _blobs(band):
        if area < 2:
            continue  # a JPEG speck
        if w > 0.15 * size or h > 0.15 * size:
            return False  # a glyph or scenery: not a line of dots
        dots.append((x + w / 2, y + h / 2))
    if len(dots) < 3:
        return False
    dots.sort()
    xs, ys = [x for x, _ in dots], [y for _, y in dots]
    if max(ys) - min(ys) > 0.1 * size or max(b - a for a, b in zip(xs, xs[1:], strict=False)) > 0.35 * size:
        return False
    return abs((xs[0] + xs[-1]) / 2 - width / 2) <= CENTRE_TOLERANCE * width


def _finish(line, image, results):
    """Put back the "……" or "——" that closes the line in the picture. OCR sometimes drops
    them, and takes a lone "……" for "口": the words are all there but the tone is gone, and
    the line looks cut off. In the game's font the dots are h/9 wide and
    h/4.5 apart, h being the height of the text box; the dash is two bars that almost touch."""
    import numpy as np

    if not cut_off(line):
        return line
    ends = [box for box, text, _ in results or [] if str(text).strip()[-1:] == line[-1]]
    if not ends:
        return line
    box = max(ends, key=lambda b: max(p[1] for p in b))
    right, top, bottom = max(p[0] for p in box), int(min(p[1] for p in box)), int(max(p[1] for p in box))
    size = bottom - top
    left = max(0, int(right - 2.4 * size))
    band = np.asarray(image[max(0, top):bottom, left:int(right + 2.4 * size)]).mean(axis=2) > 170
    if band.sum() > 0.45 * band.size:
        return line  # scenery as bright as the text
    dots, bars, dashes, glyphs = [], [], [], []
    for x, y, w, h, area in sorted(_blobs(band)):
        if area > 1 and w <= 0.18 * size and h <= 0.18 * size:
            dots.append((x, y))
        elif w >= 0.5 * size and h <= 0.18 * size:
            if bars and 0 <= x - bars[-1][1] <= 0.15 * size:
                dashes.append(bars[-1][0])
            bars.append((x, x + w))
        elif w > 0.3 * size and h > 0.3 * size:
            glyphs.append(x)
    run = []  # the longest row of evenly spaced dots
    for start in dots:
        row = [start]
        for dot in dots:
            if 0.12 * size < dot[0] - row[-1][0] < 0.32 * size and abs(dot[1] - start[1]) <= 0.07 * size + 1:
                row.append(dot)
        run = max(run, row, key=len)
    if len(run) >= 3 and not any(x > run[0][0] for x in glyphs):
        # Alone, they come out as anything small: "口", "08000", "OD".
        alone = len(line) <= 6 and not glyphs
        return "……" if alone else line.rstrip(",，、·.．") + "……"
    if dashes and not any(x > dashes[-1] for x in glyphs):
        return line.rstrip("一-—") + "——"
    return line


def read_subtitle(frame, engine, confidence=0.75):
    """OCR one frame; a lone name triggers one 2× zoomed read of the area below it."""
    height, width = frame.shape[:2]
    results = engine(frame)[0]
    found = layout(frame)
    # Black where names stand, and nothing read there (a ``caption``): nobody is named.
    top = round(NAME_ZONE * height)
    named = bool(frame[:top].any()) or any(min(p[1] for p in row[0]) < top for row in results or [])
    subtitle, zoom_from = (assemble_placed(results, width, height, found) if found
                           else assemble(results, width, height, confidence, speaker_allowed=named))
    subtitle = Subtitle(subtitle.speaker, _finish(subtitle.line, frame, results))
    if zoom_from is not None and height - int(zoom_from) >= 16:
        import numpy as np
        from PIL import Image

        # Only short lines go undetected, and they are centred: zoom the middle half so
        # the 2× image stays under the detector's size limit instead of being shrunk back.
        below = Image.fromarray(np.ascontiguousarray(frame[int(zoom_from):, width // 4: width - width // 4]))
        big = np.asarray(below.resize((below.width * 2, below.height * 2), Image.Resampling.BICUBIC))
        zoomed = engine(big)[0]
        line, _ = assemble(zoomed, big.shape[1], big.shape[0], RELAXED, speaker_allowed=False)
        subtitle = Subtitle(subtitle.speaker, _finish(line.line, big, zoomed))
        if not line.line:
            name = max((box for box, _, _ in results or [] if max(p[1] for p in box) == zoom_from),
                       key=lambda box: max(p[1] for p in box) - min(p[1] for p in box), default=None)
            size = max(p[1] for p in name) - min(p[1] for p in name) if name else 0.16 * height if found else 0
            if ellipsis_below(frame, zoom_from, size):
                subtitle = Subtitle(subtitle.speaker, "……")
    subtitle = Subtitle(subtitle.speaker, normalize_line(subtitle.line))
    if found and subtitle.line and not subtitle.speaker:
        subtitle = Subtitle(_name_above(frame, engine, found[0]), subtitle.line)
        if not subtitle.speaker:  # a panel with a rule of its own ("奖励预览")
            line = assemble(results, width, height, confidence)[0].line
            subtitle = Subtitle("", normalize_line(_finish(line, frame, results)))
    if not found and re.search(r"\d", subtitle.line) and not re.search(rf"[{_PUNCT}]", subtitle.line):
        return Subtitle()  # a menu ("狸狸福利66", "福利等级达到90级后"): sentences have marks
    return subtitle if meaningful(subtitle) else Subtitle()


def _name_above(frame, engine, rows):
    """Every line with a dialogue's hairline has a name, but OCR misses it over a busy scene,
    and "？？？" nearly always: lines ended up as narration nobody spoke. Read the gold letters
    alone, black on white and twice as large (16 of 16 in the second live playtest)."""
    import numpy as np
    from PIL import Image

    crop = frame[_part(frame, rows, NAME_COLS)].astype(np.int16)
    red, blue = crop[..., 2], crop[..., 0]
    letters = Image.fromarray((255 - np.clip((red - blue - 20) * 4, 0, 255) * (red > 150)).astype(np.uint8))
    letters = letters.resize((letters.width * 2, letters.height * 2), Image.Resampling.BICUBIC)
    page = Image.new("RGB", (letters.width + 80, letters.height + 80), "white")
    page.paste(letters, (40, 40))
    read = [(str(text).strip(" ，,。、"), float(score)) for _, text, score in engine(np.asarray(page))[0] or []]
    return normalize_name("".join(text for text, score in read if score >= RELAXED))


_UID = re.compile(r"UID", re.IGNORECASE)


def screen_lines(results, width, height, skip=None, confidence=0.75):
    """Text a player reads on screen (a letter, a loading tip, a quest), top to bottom.

    Drops what is never story: the HUD bands at the top and bottom (the player's UID sits
    there), the party list on the right edge, labels without two Chinese characters, and
    anything inside ``skip`` (the subtitle region, captured on its own).
    """
    boxes = []
    for box, text, score in results or []:
        xs, ys = [p[0] for p in box], [p[1] for p in box]
        x0, x1, y0, y1, text = min(xs), max(xs), min(ys), max(ys), text.strip()
        middle = (y0 + y1) / 2
        if (float(score) < confidence or _UID.search(text) or _KEY_LABEL.fullmatch(text)
                or len(re.findall(rf"[{_CJK}]", text)) < 2
                or not 0.05 * height <= middle <= 0.95 * height
                or (x0 > 0.85 * width and len(text) <= 4)):
            continue
        if skip and skip["left"] <= (x0 + x1) / 2 <= skip["left"] + skip["width"] \
                and skip["top"] <= middle <= skip["top"] + skip["height"]:
            continue
        boxes.append((y0, y1, x0, x1, text))
    if not boxes:
        return []
    size = sorted(b[1] - b[0] for b in boxes)[len(boxes) // 2]
    out = []
    for block in _blocks(boxes, size):
        lines = []
        for y0, y1, x0, _, text in sorted(block):
            if lines and y0 < lines[-1][1] - 0.4 * (y1 - y0):  # overlaps the line above: same row
                top, bottom, parts = lines[-1]
                lines[-1] = (top, max(bottom, y1), [*parts, (x0, text)])
            else:
                lines.append((y0, y1, [(x0, text)]))
        for _, _, parts in lines:
            line = normalize_line("　".join(text for _, text in sorted(parts)))
            if not out or out[-1] != line:  # a sender's name repeats down a chat; a double read does not
                out.append(line)
    return out


def _widest_gap(spans):
    """(width, middle) of the widest empty stretch between the spans, or (0, None)."""
    spans = sorted(spans)
    best, middle, reach = 0, None, spans[0][1]
    for start, end in spans[1:]:
        if start - reach > best:
            best, middle = start - reach, (reach + start) / 2
        reach = max(reach, end)
    return best, middle


def _blocks(boxes, size):
    """Recursive XY-cut (Nagy & Seth, 1984): split the page at its widest empty band,
    between rows or between columns, until no band is wide enough; each block is then
    read top to bottom. Without it a two-column menu or contract was read straight
    across, half a line from each column (first live playtest)."""
    if len(boxes) < 2:
        return [boxes]
    across, at_y = _widest_gap([(b[0], b[1]) for b in boxes])
    down, at_x = _widest_gap([(b[2], b[3]) for b in boxes])
    if down >= 1.5 * size and down >= across:  # a gutter between columns: left column first
        first, second = [b for b in boxes if b[2] < at_x], [b for b in boxes if b[2] >= at_x]
    elif across >= 0.9 * size:  # a gap between paragraphs, bubbles or panels
        first, second = [b for b in boxes if b[0] < at_y], [b for b in boxes if b[0] >= at_y]
    else:
        return [boxes]
    return _blocks(first, size) + _blocks(second, size)


HOLD = 1.5  # seconds a line must stay unextended before it is saved
# A line that stops mid-sentence waits this long for the rest of it, or for its second page.
# Half a line in the story stays there; a whole one without punctuation is only shown later.
CONTINUE_HOLD = 6.0
MIN_PAGE = 16  # pages break long lines; a shorter unpunctuated line is a whole line
_FINAL = "。！？!?.…~～♪」』”\"）)】"
_PARTICLES = "吧呢吗啊呀哦嘛啦哈哇呗噢喔咯哟啵了"


def cut_off(line):
    """Ends without final punctuation: a typewriter pause or a page break, maybe more to come.
    Unlike ``_unfinished`` a closing particle does not count (帕姆's "…呢" + "帕～")."""
    return bool(line) and line[-1] not in _FINAL


def _unfinished(line):
    """The game splits long lines over two pages; the first stops mid-sentence
    ("咱们至少" / "迎接一"). Lines often end without punctuation on a particle ("…吧"):
    those are complete."""
    line = line.rstrip()
    return bool(line) and line[-1] not in _FINAL + _PARTICLES and not line.endswith("——")


def _extends(new, old):
    """Typewriter reveals can pause mid-line ("说到评理……或"); the full line extends it."""
    from difflib import SequenceMatcher

    stem = old.line.rstrip(".。…，,、 ")
    if new.speaker != old.speaker or len(new.line) <= len(old.line) or not stem:
        return False
    if SequenceMatcher(None, new.line[:len(stem)], stem).ratio() >= 0.8:
        return True
    # A frame caught while the box redrew can read a jumbled middle of the line; a read
    # holding most of it is the same line read better, not its second page.
    common = SequenceMatcher(None, new.line, stem).find_longest_match(0, len(new.line), 0, len(stem)).size
    return len(stem) >= 6 and common >= 0.6 * len(stem)


class LineCommitter:
    """Turn OCR reads into saved lines.

    A read becomes pending; a longer read that extends it (a paused typewriter
    reveal) replaces it. The pending line is saved when the next line arrives, the
    text box clears (``clear``), or it has held for ``HOLD`` seconds. A line that
    stops mid-sentence waits up to ``CONTINUE_HOLD``; the same speaker's next page
    is saved together with it, as one line. Re-reads of the line just saved are
    dropped until the box clears, so a lingering subtitle is saved once.
    """

    def __init__(self, last_text="", speakers=(), people=()):
        self.people = frozenset(people)  # character names from the lore, to mend misread names
        self.pending = None
        self.page = None       # the page last read into ``pending`` (a line can span two)
        self.since = 0.0
        self.last = last_text
        self.last_page = ""
        self.speakers = list(speakers)

    def clear(self):
        """The gate saw no text pixels: the box is gone. Save what is pending and forget
        the last line so the same words may be saved again later."""
        done = self.flush()
        self.last = self.last_page = ""
        return done

    def offer(self, subtitle, now):
        """Feed one read; return a line to save. An empty Subtitle is "no reading" (a flash,
        a dropped hint, a non-dialogue panel) and keeps the dedup state: only ``clear``
        resets it."""
        if not subtitle.line:
            return self.due(now)
        name = mend_speaker(canonical_speaker(subtitle.speaker, self.speakers), self.speakers, self.people)
        if name and name not in self.speakers:
            self.speakers.append(name)
        subtitle = Subtitle(name, subtitle.line)
        if self.pending:
            if _extends(subtitle, self.page):
                head = self.pending.line[:len(self.pending.line) - len(self.page.line)]
                self.pending, self.page, self.since = Subtitle(name, head + subtitle.line), subtitle, now
                return None
            if any(_same_line(subtitle.text, old) for old in (self.page.text, self.pending.text)):
                if cut_off(self.pending.line) and not cut_off(subtitle.line):  # its "。" came last
                    mark = re.search(rf"[{re.escape(_FINAL)}]+$", subtitle.line)[0]
                    self.pending = Subtitle(self.pending.speaker, self.pending.line + mark)
                return None
            if (name == self.pending.speaker and _unfinished(self.pending.line)
                    and len(self.page.line) >= MIN_PAGE and now - self.since <= CONTINUE_HOLD):
                self.pending = Subtitle(name, self.pending.line + subtitle.line)
                self.page, self.since = subtitle, now
                return None
        done = self.flush()
        if not any(_same_line(subtitle.text, old) for old in (self.last, self.last_page)):
            self.pending, self.page, self.since = subtitle, subtitle, now
        return done

    def half(self, now):
        """The pending line has held still, about to be saved, and stops mid-sentence."""
        return bool(self.pending) and cut_off(self.pending.line) and now - self.since >= HOLD

    def due(self, now):
        """Save the pending line once it has held still long enough."""
        if not self.pending:
            return None
        hold = CONTINUE_HOLD if _unfinished(self.pending.line) else HOLD
        return self.flush() if now - self.since >= hold else None

    def flush(self):
        done, self.pending = self.pending, None
        if done:
            self.last, self.last_page = done.text, self.page.text
        return done


def _similar(a, b, threshold=0.88):
    """OCR rarely reads the same frame twice byte-for-byte; ≥88% similar is the same line."""
    from difflib import SequenceMatcher

    return a == b or (bool(a and b) and SequenceMatcher(None, a, b).ratio() >= threshold)


def _same_line(new, old):
    """``new`` is the line ``old`` read again: its brackets and dots come out differently every
    time (one short line was saved four times), and a line fading out loses its end."""
    if _similar(new, old):
        return True
    new, old = ("".join(_WORD.findall(text)) for text in (new, old))
    return len(new) >= 4 and (_similar(new, old) or old.startswith(new))


# ------------------------------------------------------------------ offline replay

def replay(frames, engine, confidence=0.75):
    """Read saved frames (BGR arrays) in order, as the live reader would; returns
    ``[{"speaker", "line"}]`` plus per-frame OCR seconds. Used to check layout changes
    against a recorded session before trying them in the game."""
    import time

    known, results, seconds = [], [], []
    for frame in frames:
        started = time.perf_counter()
        subtitle = read_subtitle(frame, engine, confidence)
        seconds.append(time.perf_counter() - started)
        if subtitle.speaker:
            name = canonical_speaker(subtitle.speaker, known)
            known += [] if name in known else [name]
            subtitle = Subtitle(name, subtitle.line)
        results.append({"speaker": subtitle.speaker, "line": subtitle.line})
    return results, seconds


def replay_changes(before, after):
    """Frames whose reading changed between two replays of the same session."""
    return [(i, a, b) for i, (a, b) in enumerate(zip(before, after, strict=True))
            if (a["speaker"], a["line"]) != (b["speaker"], b["line"])]
