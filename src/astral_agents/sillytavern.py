"""Export the spoiler-gated lore as SillyTavern World Info and Character Card V2 files.

Formats (checked against the primary sources):
- Character Card V2 and its ``character_book``: malfoyslastname/character-card-spec-v2, spec_v2.md.
- Standalone World Info ``{"entries": {"0": {...}}}``: SillyTavern ``public/scripts/world-info.js``
  (``newWorldInfoEntryDefinition``; the field names below are the ones it reads on import).

Gating is not re-implemented here: an entity is exported only if ``known(progress)``, and its
content is exactly what ``Lore.note`` returns for that progress. Trigger keys mirror the
conservative name rules in ``Lore.__init__``.
"""
from __future__ import annotations

from astral_agents import __version__
from astral_agents.lore import _DOTS, GENERIC, Entity, Lore

CREATOR = "WhatIfStarRail"
DISCLAIMER = "非官方同人整理（WhatIfStarRail · 星铁如果说），设定为自行改写的摘要"
_CARD_TYPES = ("character", "aeon")
_POSITION_BEFORE = 0  # SillyTavern world_info_position.before


def _notice(progress: str) -> str:
    return f"{DISCLAIMER}，按剧情进度 {progress} 过滤防剧透。"


def entity_keys(entity: Entity) -> list[str]:
    """Trigger words for one entity, following the project's conservative matching.

    Paths need 「命途」; single characters and short ASCII names only trigger as 「名字」,
    never as a bare substring. A generic word does the same as an alias (将军 is someone
    only in context), but an entry named by it is about that very word (星神, 梦境) and
    should fire whenever the word comes up. Not so with somebody's name: 太一 is in 不太一样.
    """
    keys: list[str] = []
    for raw in entity.names:
        for name in dict.fromkeys((raw, raw.translate(_DOTS))):
            generic = name in GENERIC and (raw != entity.name or entity.type in ("character", "aeon"))
            if entity.type == "path":
                keys += [f"{name}命途", f"「{name}」"]
            elif len(name) >= 2 and not generic and not (name.isascii() and len(name) < 4):
                keys.append(name)
            else:
                keys.append(f"「{name}」")
    return list(dict.fromkeys(keys))


def _content(note: dict) -> str:
    return f"{note['name']}（{note['kind']}）：{note['note']}"


def _known(lore: Lore, progress: str) -> list[Entity]:
    return [e for e in lore.entities.values() if e.known(progress)]


def _note(lore: Lore, entity: Entity, progress: str) -> dict:
    return lore.note(entity, progress, voice=True)


def _entries(lore: Lore, progress: str, skip: str = "") -> list[tuple[int, Entity, dict]]:
    return [(i, e, _note(lore, e, progress))
            for i, e in enumerate(x for x in _known(lore, progress) if x.id != skip)]


def character_book(lore: Lore, progress: str, *, skip: str = "") -> dict:
    """Character Card V2 ``character_book`` for everything known at ``progress``."""
    entries = []
    for i, e, note in _entries(lore, progress, skip):
        entries.append({
            "id": i, "name": e.name, "comment": f"{e.name}（{note['kind']}）",
            "keys": entity_keys(e), "secondary_keys": [], "content": _content(note),
            "enabled": True, "insertion_order": 100, "case_sensitive": False, "selective": False,
            "constant": False, "position": "before_char", "priority": 10, "extensions": {},
        })
    return {"name": f"星穹铁道设定（进度 {progress}）", "description": _notice(progress),
            "scan_depth": 4, "token_budget": 1500, "recursive_scanning": False,
            "extensions": {}, "entries": entries}


def world_info(lore: Lore, progress: str) -> dict:
    """Standalone SillyTavern World Info file (``entries`` keyed by uid)."""
    entries = {}
    for i, e, note in _entries(lore, progress):
        entries[str(i)] = {
            "uid": i, "key": entity_keys(e), "keysecondary": [], "comment": f"{e.name}（{note['kind']}）",
            "content": _content(note), "constant": False, "vectorized": False, "selective": False,
            "selectiveLogic": 0, "addMemo": True, "order": 100, "position": _POSITION_BEFORE,
            "disable": False, "excludeRecursion": False, "preventRecursion": False,
            "delayUntilRecursion": 0, "probability": 100, "useProbability": True, "depth": 4,
            "group": "", "groupOverride": False, "groupWeight": 100, "scanDepth": None,
            "caseSensitive": False, "matchWholeWords": None, "useGroupScoring": None,
            "automationId": "", "role": 0, "sticky": None, "cooldown": None, "delay": None,
            "displayIndex": i,
        }
    return {"name": f"星穹铁道设定（进度 {progress}）", "description": _notice(progress),
            "entries": entries}


def character_card(lore: Lore, name: str, progress: str) -> dict:
    """Character Card V2 for one character with the progress-gated book embedded."""
    entity = lore.find(name)
    if entity is None:
        raise ValueError(f"设定库里没有找到「{name}」，或名字对应多个条目。")
    if entity.type not in _CARD_TYPES:
        raise ValueError(f"「{entity.name}」是{_note(lore, entity, entity.since)['kind']}，只有人物和星神可以导出角色卡。")
    if not entity.known(progress):
        raise ValueError(f"{entity.name} 在 {entity.since} 版本才出场，进度 {progress} 时还不知道，不能导出。")
    note = _note(lore, entity, progress)
    greeting = f"（列车的灯光柔和地亮着。）你好，开拓者，我是{entity.name}。旅途漫长，想聊点什么？"
    return {
        "spec": "chara_card_v2", "spec_version": "2.0",
        "data": {
            "name": entity.name, "description": note["note"], "personality": note.get("voice", ""),
            "scenario": f"与开拓者在列车旅途中相遇的同人对话，剧情进度 {progress}。",
            "first_mes": greeting, "mes_example": "", "creator_notes": _notice(progress),
            "system_prompt": "", "post_history_instructions": "", "alternate_greetings": [],
            "character_book": character_book(lore, progress, skip=entity.id),
            "tags": ["崩坏：星穹铁道", "同人"], "creator": CREATOR, "character_version": __version__,
            "extensions": {},
        },
    }
