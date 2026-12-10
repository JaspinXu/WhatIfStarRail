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
    question: str = Field(min_length=1, max_length=4000)
    answer: str = Field(min_length=1, max_length=24000)


class StoryArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    nodes: list[ArchivedNode] = Field(min_length=1, max_length=2000)
    chats: list[ArchivedChat] = Field(default_factory=list, max_length=10000)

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
    interval: float = Field(default=0.5, ge=0.25, le=30)
    confidence: float = Field(default=0.75, ge=0.1, le=1)
    cast: str = "三月七，丹恒"
    # OCR runs only while this program is what the region shows; empty disables the check.
    game_process: str = Field(default="StarRail.exe", max_length=300)
    # 2 = saved with the change-gated sampler (0.5 s default). A stored profile without it is
    # legacy: its 2.0-10 s interval belonged to the old per-frame OCR and is reset on load.
    gate: int = Field(default=2, ge=1, le=2)

    @classmethod
    def model_validate(cls, obj, *args, **kwargs):
        """Load a stored profile, migrating legacy ones; plain construction is untouched."""
        if isinstance(obj, dict) and "gate" not in obj:
            obj = {k: v for k, v in obj.items() if k != "interval"}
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

    @field_validator("cast")
    @classmethod
    def validate_cast(cls, value):
        return NodeDraft.validate_cast(value)
