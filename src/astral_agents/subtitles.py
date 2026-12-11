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
from dataclasses import dataclass

OCR_OPTIONS = {"det_limit_type": "max", "det_limit_side_len": 1500,
               "det_box_thresh": 0.3, "use_cls": False}
CENTRE_TOLERANCE = 0.12   # of the region width
NAME_HEIGHT_RATIO = 1.1   # the name is set in a larger font than the line below it
NAME_ZONE = 0.36          # names sit in the upper third; lines start near the middle
RELAXED = 0.5             # confidence floor for the line under a confidently read name
FAINT_NAME = 0.6          # names are set in a stylised gold face that OCR scores ~0.7
STILL, NEW, INK = 0.004, 0.01, 0.002

_CJK = "\\u3400-\\u9fff"  # CJK unified ideographs incl. extension A, as a regex range
_DOTS = re.compile(rf"(?<=[{_CJK}])\s*[·•・‧.．]+\s*(?=[{_CJK}])")
_WORD = re.compile(rf"[{_CJK}A-Za-z0-9]")
# Tutorial hints share the dialogue's centre line ("鼠标右键和键盘Q键可以快速旋转芯片");
# such a frame is a minigame or menu, not dialogue.
_UI_HINT = re.compile(r"鼠标|键盘|[左右]键|快捷键|点击屏幕|按住")
# Minigames label their keys anywhere on screen ("空格", "Tab"): the text there is a tutorial.
_KEY_LABEL = re.compile(r"(?:空格|空格键|Tab|TAB|Esc|ESC|Shift|Ctrl|Alt)")


def ocr_engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(**OCR_OPTIONS)


def grab(region):
    """BGR pixels of the region; images never leave this process."""
    import mss
    import numpy as np

    factory = getattr(mss, "MSS", None) or mss.mss
    with factory() as screen:
        return np.array(screen.grab(region))[:, :, :3]


def text_mask(frame):
    """Near-white pixels at half resolution: subtitles, not most of the 3D scene."""
    return frame.mean(axis=2)[::2, ::2] > 185


def change(a, b):
    return 1.0 if a is None or b is None or a.shape != b.shape else float((a != b).mean())


class FrameGate:
    """Decide which samples deserve OCR.

    A frame is read once its text pixels held still since the previous sample
    (typewriter reveals keep changing) and differ from the frame read last.
    """

    def __init__(self):
        self.previous = None
        self.read = None

    def reset(self):
        """Forget motion history, e.g. after the game was covered."""
        self.previous = None

    def check(self, mask):
        """Return "read", "clear" (the text box is gone) or None."""
        still = change(mask, self.previous) < STILL
        self.previous = mask
        if not still:
            return None
        if mask.mean() <= INK:
            cleared = self.read is not None
            self.read = None
            return "clear" if cleared else None
        if change(mask, self.read) > NEW:
            self.read = mask
            return "read"
        return None


@dataclass(frozen=True)
class Subtitle:
    speaker: str = ""
    line: str = ""

    @property
    def text(self):
        return f"{self.speaker}\n{self.line}" if self.speaker else self.line


def normalize_name(name):
    """OCR doubles or spaces the middle dot: 蒂玛··声波 / 蒂玛· 声波 → 蒂玛·声波."""
    return _DOTS.sub("·", name.strip())


_ELLIPSIS = re.compile(r"(?:…+[.．]+|\.{2,}|。{2,}|…+|·{3,})")
_LONE_DOT = re.compile(rf"(?<=[{_CJK}])[.．](?=[{_CJK}]|$)")
_PUNCT = "，。！？、；：「」『』“”‘’（）…—,.!?;:"
_DASH = re.compile(rf"(?:^|(?<=[{_PUNCT}]))一一|一一(?=$|[{_PUNCT}])")


def normalize_line(line):
    """OCR reads "……" as ".." / "..." / a lone "." after a Chinese character, and "——"
    as "一一". Only rewrite 一一 at a line edge or next to punctuation: inside a sentence
    it can be the word "one by one"."""
    return _DASH.sub("——", _LONE_DOT.sub("……", _ELLIPSIS.sub("……", line)))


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
    every = _rows(results, floor)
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
    """A speaker needs any line ("呵……" counts); narration needs two Chinese characters,
    which rules out stray letters ("D") and reward numbers ("5000"). Narration of four
    characters or fewer with no punctuation is a UI label ("开始营业"), not a sentence."""
    if subtitle.speaker:
        return bool(_WORD.search(subtitle.line))
    line = subtitle.line.strip()
    if len(line) <= 4 and not re.search(rf"[{_PUNCT}]", line):
        return False
    return len(re.findall(rf"[{_CJK}]", line)) >= 2


def read_subtitle(frame, engine, confidence=0.75):
    """OCR one frame; a lone name triggers one 2× zoomed read of the area below it."""
    height, width = frame.shape[:2]
    subtitle, zoom_from = assemble(engine(frame)[0], width, height, confidence)
    if zoom_from is not None and height - int(zoom_from) >= 16:
        import numpy as np
        from PIL import Image

        # Only short lines go undetected, and they are centred: zoom the middle half so
        # the 2× image stays under the detector's size limit instead of being shrunk back.
        below = Image.fromarray(np.ascontiguousarray(frame[int(zoom_from):, width // 4: width - width // 4]))
        big = np.asarray(below.resize((below.width * 2, below.height * 2), Image.Resampling.BICUBIC))
        line, _ = assemble(engine(big)[0], big.shape[1], big.shape[0], RELAXED,
                           speaker_allowed=False)
        subtitle = Subtitle(subtitle.speaker, line.line)
    subtitle = Subtitle(subtitle.speaker, normalize_line(subtitle.line))
    return subtitle if meaningful(subtitle) else Subtitle()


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
        boxes.append((y0, y1, x0, text))
    lines = []
    for y0, y1, x0, text in sorted(boxes):
        if lines and y0 < lines[-1][1] - 0.4 * (y1 - y0):  # overlaps the line above: same row
            top, bottom, parts = lines[-1]
            lines[-1] = (top, max(bottom, y1), [*parts, (x0, text)])
        else:
            lines.append((y0, y1, [(x0, text)]))
    seen, out = set(), []
    for _, _, parts in lines:
        line = normalize_line("　".join(text for _, text in sorted(parts)))
        if line not in seen:
            seen.add(line)
            out.append(line)
    return out


HOLD = 1.5  # seconds a line must stay unextended before it is saved
CONTINUE_HOLD = 6.0  # a page that stops mid-sentence waits this long for its second page
_FINAL = "。！？!?.…~～♪」』”\"）)】"
_PARTICLES = "吧呢吗啊呀哦嘛啦哈哇呗噢喔咯哟啵了"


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
    return (new.speaker == old.speaker and len(new.line) > len(old.line) and bool(stem)
            and SequenceMatcher(None, new.line[:len(stem)], stem).ratio() >= 0.8)


class LineCommitter:
    """Turn OCR reads into saved lines.

    A read becomes pending; a longer read that extends it (a paused typewriter
    reveal) replaces it. The pending line is saved when the next line arrives, the
    text box clears (``clear``), or it has held for ``HOLD`` seconds. A page that
    stops mid-sentence waits up to ``CONTINUE_HOLD`` for the same speaker's next page
    and is saved together with it, as one line. Re-reads of the line just saved are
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
            if _similar(subtitle.text, self.page.text) or _similar(subtitle.text, self.pending.text):
                return None
            if name == self.pending.speaker and _unfinished(self.pending.line):
                self.pending = Subtitle(name, self.pending.line + subtitle.line)
                self.page, self.since = subtitle, now
                return None
        done = self.flush()
        if not (_similar(subtitle.text, self.last) or _similar(subtitle.text, self.last_page)):
            self.pending, self.page, self.since = subtitle, subtitle, now
        return done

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
