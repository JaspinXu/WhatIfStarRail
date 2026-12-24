"""Dialogue choices: the replies Star Rail offers the player, and the one taken.

The game lists them right of centre above the subtitles, each behind a white icon (an
arrow moves the scene on, a speech bubble asks about something; options already asked
are greyed out and their icons dim). Their text starts at 71% of the screen width and
the hovered option wears a bright frame. The trailblazer's reply is never shown as a
subtitle afterwards, so without this the story keeps only the other half of every
conversation.

Cost: each sample looks at the narrow icon column (no OCR). When the icons go away, the
last frame that showed them is read once, and the framed option (else the one under the
pointer) is the reply. Measured on 1920x1080 play; positions scale with the screen.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from astral_agents.subtitles import normalize_line

REGION = (0.62, 0.28, 0.37, 0.53)  # where options appear: left, top, width, height of the screen
ICON_X = (0.683, 0.706)            # the icon column
TEXT_X = 0.710                     # left edge of an option's text
FRAME_X = (0.677, 0.86)            # the hover frame's top and bottom edges run across this
BRIGHT = 220
FRAMED = 150                       # mean brightness of a lit frame edge (unlit: about 90)
PLAYER_NAMES = ("开拓者", "星", "穹")
_WORD = re.compile(r"[㐀-鿿A-Za-z0-9]")


@dataclass(frozen=True)
class Choice:
    options: tuple[str, ...]
    picked: int

    @property
    def reply(self):
        return self.options[self.picked]

    @property
    def others(self):
        return tuple(option for i, option in enumerate(self.options) if i != self.picked)


@dataclass(frozen=True)
class Option:
    middle: float
    top: float
    bottom: float
    text: str


def _grey(frame, x0=0, x1=None):
    part = frame[:, x0:x1]
    return part.mean(axis=2) if part.ndim == 3 else part


def player_name(cast):
    """How the reply is attributed: the player's name from the capture cast."""
    names = [name.strip() for name in re.split(r"[，,、]", cast or "")]
    return next((name for name in names if name in PLAYER_NAMES), "开拓者")


class Layout:
    """Pixel positions inside the choice region of one screen (a monitor rectangle)."""

    def __init__(self, screen):
        width, height = screen["width"], screen["height"]
        self.width, self.height = width, height
        left, top = round(REGION[0] * width), round(REGION[1] * height)
        self.region = {"left": screen["left"] + left, "top": screen["top"] + top,
                       "width": round(REGION[2] * width), "height": round(REGION[3] * height)}
        self.icon = (round(ICON_X[0] * width) - left, round(ICON_X[1] * width) - left)
        self.text = round(TEXT_X * width) - left
        self.frame = (round(FRAME_X[0] * width) - left, min(round(FRAME_X[1] * width) - left, self.region["width"]))

    def icons(self, frame):
        """Vertical centres of the option icons in a region frame. Icons are solid white
        shapes of a set size; sparkles, menus and greyed options do not pass."""
        strip = _grey(frame, *self.icon) > BRIGHT
        rows = strip.mean(axis=1) >= 0.2
        found, start = [], None
        for i, lit in enumerate([*rows, False]):
            if lit and start is None:
                start = i
            elif not lit and start is not None:
                block = strip[start:i]
                if (0.010 * self.height <= i - start <= 0.035 * self.height
                        and 0.5 <= block.any(axis=0).mean() <= 0.85 and 0.4 <= block.mean() <= 0.7):
                    found.append((start + i) / 2)
                start = None
        return found

    def options(self, results, icons):
        """Option texts, top to bottom: OCR boxes starting at the option column beside an
        icon, with any further boxes OCR split off the same row."""
        boxes = []
        for box, text, _score in results or []:
            xs, ys = [p[0] for p in box], [p[1] for p in box]
            boxes.append((min(xs), max(xs), min(ys), max(ys), text.strip()))
        options = []
        for x0, x1, top, bottom, text in boxes:
            middle = (top + bottom) / 2
            if (abs(x0 - self.text) <= 0.015 * self.width and _WORD.search(text)
                    and any(abs(middle - y) <= 0.02 * self.height for y in icons)):
                rest = sorted((b for b in boxes if b[0] > x1 and abs((b[2] + b[3]) / 2 - middle) <= 0.01 * self.height),
                              key=lambda b: b[0])
                options.append(Option(middle, top, bottom, "".join([text, *(b[4] for b in rest)])))
        return sorted(options, key=lambda option: option.middle)

    def framed(self, frame, options):
        """Index of the option wearing the hover frame, or None."""
        grey = _grey(frame)
        x0, x1 = self.frame
        gap, near = 0.024 * self.height, 0.004 * self.height

        def edge(a, b):
            rows = range(max(0, int(a)), min(grey.shape[0], int(b)))
            return max((float(grey[y, x0:x1].mean()) for y in rows), default=0.0)

        scores = [min(edge(o.top - gap, o.top - near), edge(o.bottom + near, o.bottom + gap)) for o in options]
        best = max(range(len(scores)), key=scores.__getitem__)
        if scores[best] >= FRAMED and all(s <= scores[best] - 30 for i, s in enumerate(scores) if i != best):
            return best
        return None

    def under(self, pointer, options):
        """The option under the mouse pointer (screen coordinates), or None."""
        if not pointer:
            return None
        x, y = pointer[0] - self.region["left"], pointer[1] - self.region["top"]
        if not self.icon[0] <= x <= self.region["width"]:
            return None
        reach = 0.024 * self.height
        return next((i for i, o in enumerate(options) if o.top - reach <= y <= o.bottom + reach), None)


def pick(layout, results, icons, frame, pointer=None):
    """The choice shown in ``frame`` and the reply taken, or None if unsure."""
    options = layout.options(results, icons)
    if not options:
        return None
    index = 0 if len(options) == 1 else layout.framed(frame, options)
    if index is None:
        index = layout.under(pointer, options)
    if index is None:
        return None
    return Choice(tuple(normalize_line(option.text) for option in options), index)


def screen_of(region, shooter=None):
    """The monitor showing the middle of the subtitle region (the game's screen)."""
    from astral_agents.subtitles import screen

    if shooter is not None:
        monitors = shooter.monitors[1:] or shooter.monitors
    else:
        with screen() as one:
            monitors = one.monitors[1:] or one.monitors
    x, y = region["left"] + region["width"] / 2, region["top"] + region["height"] / 2
    return next((m for m in monitors if m["left"] <= x < m["left"] + m["width"]
                 and m["top"] <= y < m["top"] + m["height"]), monitors[0])


class ScreenChoices:
    """The real screen: grabs the choice region, reads it, and asks where the pointer is."""

    def __init__(self, region, engine, screen=None, grab_region=None):
        # The game's own view when it is known (a window), else the monitor it is on.
        self.layout = Layout(screen or screen_of(region))
        self._engine = engine
        self._grab = grab_region

    def grab(self):
        if self._grab is not None:
            return self._grab(self.layout.region)
        from astral_agents.subtitles import grab

        return grab(self.layout.region)

    def read(self, frame):
        return self._engine(frame)[0]

    @staticmethod
    def pointer():
        from astral_agents.screen_owner import pointer

        return pointer()


class ChoiceWatch:
    """Fed every sample: notices options settling and leaving, and keeps the last frame
    that showed them all (with the pointer then) for one read after they are gone."""

    def __init__(self, layout):
        self.layout = layout
        self.rows = None
        self.candidate = None
        self.last = None
        self.pointer = None

    def reset(self):
        """The game was covered: whatever was on screen is unknown now."""
        self.rows = self.candidate = self.last = self.pointer = None

    def check(self, frame, pointer=None):
        """Return (last frame, icon rows, pointer) once shown options are gone, else None."""
        icons = self.layout.icons(frame)
        tolerance = 0.006 * self.layout.height
        if self.rows is not None:
            if all(any(abs(row - y) <= tolerance for y in icons) for row in self.rows):
                self.last, self.pointer = frame, pointer
                return None
            ended = (self.last, self.rows, self.pointer)
            self.rows, self.candidate = None, icons or None
            return ended
        if icons and self.candidate and len(icons) == len(self.candidate) and all(
                abs(a - b) <= tolerance for a, b in zip(icons, self.candidate, strict=True)):
            self.rows, self.last, self.pointer, self.candidate = icons, frame, pointer, None
            return None
        self.candidate = icons or None
        return None
