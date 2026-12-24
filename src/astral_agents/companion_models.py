"""Versioned, transport-independent contracts for companion integrations."""
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class NodeDraft(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=120)
    content: str = Field(min_length=1, max_length=24000)
    cast: str = Field(min_length=1, max_length=1000)
    kind: Literal["manual", "capture", "fork", "continuation"] = "manual"
    parent: str | None = None

    @field_validator("cast")
    @classmethod
    def validate_cast(cls, value):
        names = [n.strip() for n in value.replace("，", ",").split(",") if n.strip()]
        if not names:
            raise ValueError("请至少填写一位在场人物")
        return "，".join(dict.fromkeys(names))


class ArchivedNode(NodeDraft):
    id: str = Field(min_length=1, max_length=128)
    created: str = Field(min_length=1, max_length=80)


class ArchivedChat(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: int | None = None
    node: str
    actor: str = Field(min_length=1, max_length=120)
    question: str = Field(min_length=1, max_length=4100)  # 4000 typed, plus the mark of a "大家" message
    answer: str = Field(min_length=1, max_length=24000)
    round_id: str | None = Field(default=None, max_length=64)  # replies to one "大家" message


class StoryArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    # One evening of play is 1,500 lines; the file's own limit (8 MB) is what keeps it reasonable.
    nodes: list[ArchivedNode] = Field(min_length=1, max_length=50000)
    chats: list[ArchivedChat] = Field(default_factory=list, max_length=50000)

    @model_validator(mode="after")
    def validate_graph(self):
        seen = set()
        for node in self.nodes:
            if node.id in seen or (node.parent and node.parent not in seen):
                raise ValueError("节点重复、循环或缺少祖先；请按时间顺序导出完整分支")
            seen.add(node.id)
        if any(chat.node not in seen for chat in self.chats):
            raise ValueError("对话引用了归档中不存在的节点")
        return self


class CharacterCard(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=120)
    identity: str = Field(default="", max_length=3000)
    voice: str = Field(default="", max_length=1500)
    boundaries: str = Field(default="只依据当前剧情，不预知未来。", max_length=1500)


MAX_SLIDER_INTERVAL = 2.0  # the studio slider's upper bound


class CaptureProfile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    left: int = Field(default=200, ge=-16000, le=16000)
    top: int = Field(default=750, ge=-16000, le=16000)
    width: int = Field(default=1500, ge=100, le=7680)
    height: int = Field(default=250, ge=50, le=2160)
    # Seconds between cheap change checks; OCR itself runs only when the subtitle changed.
    interval: float = Field(default=0.25, ge=0.25, le=30)
    confidence: float = Field(default=0.75, ge=0.1, le=1)
    cast: str = "三月七，丹恒"
    # OCR runs only while this program is what the region shows; empty disables the check.
    game_process: str = Field(default="StarRail.exe", max_length=300)
    # 3 = OCR runs beside the sampler, which looks every 0.25 s by default so quickly
    # clicked lines are seen. A profile from gate 2 still on that version's 0.5 s default
    # moves to the new one. A stored profile without it is legacy: its 2.0-10 s interval
    # belonged to the old per-frame OCR and is reset on load.
    gate: int = Field(default=3, ge=1, le=3)
    # Also save the reply the player picks from the game's dialogue options.
    choices: bool = True
    # Find the subtitles from the game window (screen_owner.subtitle_region) instead of the
    # numbers above, and follow the window when it moves or changes size. A profile saved
    # before this existed was framed by hand: it keeps its numbers.
    auto: bool = True

    @classmethod
    def model_validate(cls, obj, *args, **kwargs):
        """Load a stored profile, migrating legacy ones; plain construction is untouched."""
        if isinstance(obj, dict) and obj and "auto" not in obj:
            obj = {**obj, "auto": False}
        if isinstance(obj, dict) and "gate" not in obj:
            obj = {k: v for k, v in obj.items() if k != "interval"}
        elif isinstance(obj, dict) and obj.get("gate") == 2 and obj.get("interval") == 0.5:
            obj = {**obj, "interval": 0.25, "gate": 3}
        elif isinstance(obj, dict) and isinstance(obj.get("interval"), int | float):
            obj = {**obj, "interval": min(obj["interval"], MAX_SLIDER_INTERVAL)}
        return super().model_validate(obj, *args, **kwargs)

    @field_validator("cast")
    @classmethod
    def validate_cast(cls, value):
        return NodeDraft.validate_cast(value)

    @field_validator("game_process")
    @classmethod
    def validate_game_process(cls, value):
        return "，".join(_split_names(value))

    def region(self):
        return self.model_dump(include={"left", "top", "width", "height"})

    def game_processes(self):
        return _split_names(self.game_process)


def _split_names(value):
    return [part.strip() for part in re.split(r"[,，、;；\n]+", value or "") if part.strip()]


class IngestEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source: str = Field(min_length=1, max_length=100)
    event_id: str = Field(min_length=1, max_length=128)
    timeline: str = Field(min_length=1, max_length=128)
    title: str = Field(default="外部剧情", min_length=1, max_length=120)
    text: str = Field(min_length=1, max_length=24000)
    cast: str = Field(min_length=1, max_length=1000)
    # The replies the game offered and the player did not pick (a captured choice).
    options: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("cast")
    @classmethod
    def validate_cast(cls, value):
        return NodeDraft.validate_cast(value)

    @field_validator("options")
    @classmethod
    def validate_options(cls, value):
        return [option.strip()[:200] for option in value if option.strip()]
