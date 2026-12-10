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
STILL, NEW, INK = 0.004, 0.01, 0.002

_CJK = "\\u3400-\\u9fff"  # CJK unified ideographs incl. extension A, as a regex range
_DOTS = re.compile(rf"(?<=[{_CJK}])\s*[·•・‧.．]+\s*(?=[{_CJK}])")
_WORD = re.compile(rf"[{_CJK}A-Za-z0-9]")
# Tutorial hints share the dialogue's centre line ("鼠标右键和键盘Q键可以快速旋转芯片");
# such a frame is a minigame or menu, not dialogue.
_UI_HINT = re.compile(r"鼠标|键盘|[左右]键|快捷键|点击屏幕|按住")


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


_ELLIPSIS = re.compile(r"(?:\.{2,}|。{2,}|…+|·{3,})")
_PUNCT = "，。！？、；：「」『』“”‘’（）…—,.!?;:"
_DASH = re.compile(rf"(?:^|(?<=[{_PUNCT}]))一一|一一(?=$|[{_PUNCT}])")


def normalize_line(line):
    """OCR reads "……" as ".." / "..." and "——" as "一一". Only rewrite 一一 at a line edge
    or next to punctuation: inside a sentence it can be the word "one by one"."""
    return _DASH.sub("——", _ELLIPSIS.sub("……", line))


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
    rows = [r for r in _rows(results, floor)
            if abs((r["x0"] + r["x1"]) / 2 - width / 2) <= CENTRE_TOLERANCE * width
            and (len(r["text"]) > 1 or re.match(rf"[{_CJK}]", r["text"]))]  # stray "O", "+"
    sure = [r for r in rows if r["score"] >= confidence]
    if not sure or any(_UI_HINT.search(r["text"]) for r in rows):
        return Subtitle(), None
    first = sure[0]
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


def meaningful(subtitle):
    """A speaker needs any line ("呵……" counts); narration needs two Chinese characters,
    which rules out stray letters ("D") and reward numbers ("5000")."""
    if subtitle.speaker:
        return bool(_WORD.search(subtitle.line))
    return len(re.findall(rf"[{_CJK}]", subtitle.line)) >= 2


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


HOLD = 1.5  # seconds a line must stay unextended before it is saved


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
    text box clears (``clear``), or it has held for ``HOLD`` seconds. Re-reads of the line just
    saved are dropped until the box clears, so a lingering subtitle is saved once.
    """

    def __init__(self, last_text="", speakers=()):
        self.pending = None
        self.since = 0.0
        self.last = last_text
        self.speakers = list(speakers)

    def clear(self):
        """The gate saw no text pixels: the box is gone. Save what is pending and forget
        the last line so the same words may be saved again later."""
        done = self.flush()
        self.last = ""
        return done

    def offer(self, subtitle, now):
        """Feed one read; return a line to save. An empty Subtitle is "no reading" (a flash,
        a dropped hint, a non-dialogue panel) and keeps the dedup state: only ``clear``
        resets it."""
        if not subtitle.line:
            return self.due(now)
        name = canonical_speaker(subtitle.speaker, self.speakers)
        if name and name not in self.speakers:
            self.speakers.append(name)
        subtitle = Subtitle(name, subtitle.line)
        if self.pending and _extends(subtitle, self.pending):
            self.pending, self.since = subtitle, now
            return None
        if self.pending and _similar(subtitle.text, self.pending.text):
            return None
        done = self.flush()
        if not _similar(subtitle.text, self.last):
            self.pending, self.since = subtitle, now
        return done

    def due(self, now):
        """Save the pending line once it has held still long enough."""
        return self.flush() if self.pending and now - self.since >= HOLD else None

    def flush(self):
        done, self.pending = self.pending, None
        if done:
            self.last = done.text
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
