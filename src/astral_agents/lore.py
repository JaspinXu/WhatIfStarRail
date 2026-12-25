"""Star Rail lore as a small, spoiler-gated knowledge graph.

The YAML files next to this module (``lore/*.yaml``, format in ``lore/SCHEMA.md``) are
paraphrased notes on characters, aeons, paths, factions, worlds, terms and story arcs.
Every entity, fact and relation records the game version in which players first learn
it, so :func:`world_context` only hands the model what a player at that point has seen.

Progress is the later of the player's setting and the newest entity named in the
branch itself: if 昔涟 shows up in the subtitles, the player is at least at 3.7.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import yaml

LORE_DIR = Path(__file__).with_name("lore")
TYPES = {"character", "aeon", "path", "faction", "world", "location", "term", "arc"}
RELATIONS = {"member_of", "follows", "aeon_of", "located_in", "appears_in", "ally", "rival",
             "family", "mentor", "created", "leads"}
TYPE_LABELS = {"character": "人物", "aeon": "星神", "path": "命途", "faction": "组织", "world": "世界",
               "location": "地点", "term": "设定", "arc": "主线篇章"}
NOTE_LIMIT = 8
MAX_FACTS = 4  # per note: the most recent revelations matter most
_VERSION = re.compile(r"^\d+\.\d+$")
_ID = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
_DOTS = str.maketrans({"•": "·", "・": "·", "‧": "·", "∙": "·", "．": "·"})
# Titles and everyday words that name an entity only in context: they still match a
# cast list exactly, but never trigger a note from free text.
GENERIC = frozenset({
    "将军", "医生", "站长", "剑首", "太卜", "龙女", "乐园", "梦境", "行者", "神明", "联盟", "军团", "猎手",
    "游侠", "愚者", "三月", "螺丝", "序章", "公司", "家族", "列车", "大君", "龙尊", "饮月", "星神", "命途", "火种",
    "太一", "迷思", "光逝",  # 不太一样, 沉迷思考, 时光逝去
})
# People and beings of later chapters whose names are everyday words as well (jade, Sunday, fireworks, sparks,
# a month, a giant). In free text they count as a mention, never as proof of how far the player is.
HOMONYMS = frozenset({"黄泉", "翡翠", "星期日", "花火", "火花", "长夜月", "泰坦"})


def version_key(version: str) -> tuple[int, int]:
    major, minor = version.split(".")
    return int(major), int(minor)


def latest(versions) -> str:
    """The newest well-formed version; malformed ones are validate()'s business."""
    return max((v for v in versions if _VERSION.match(v)), key=version_key, default="1.0")


@dataclass(frozen=True)
class Fact:
    text: str
    since: str


@dataclass(frozen=True)
class Relation:
    type: str
    target: str
    since: str


@dataclass(frozen=True)
class Form:
    """Another form of the same person (三月七·巡猎, 银狼LV.999): its own name, face and path."""
    id: str
    name: str
    since: str
    path: str = ""  # a path entity's id; empty while the path is unknown


@dataclass(frozen=True)
class Chapter:
    """A Trailblaze Mission chapter as the game's mission log names it, and the version it came in."""
    act: str
    title: str
    since: str

    @property
    def label(self) -> str:
        return f"{self.act}｜{self.title}"


@dataclass(frozen=True)
class Entity:
    id: str
    type: str
    name: str
    since: str
    summary: str
    en: str = ""
    aliases: tuple[str, ...] = ()
    voice: str = ""
    facts: tuple[Fact, ...] = ()
    relations: tuple[Relation, ...] = ()
    forms: tuple[Form, ...] = ()
    sources: tuple[str, ...] = ()
    file: str = ""

    @property
    def names(self) -> tuple[str, ...]:
        return (self.name, *self.aliases, *(f.name for f in self.forms))

    def known(self, progress: str) -> bool:
        return version_key(self.since) <= version_key(progress)

    def facts_at(self, progress: str) -> list[str]:
        return [f.text for f in self.facts if version_key(f.since) <= version_key(progress)]

    def forms_at(self, progress: str) -> list[Form]:
        return [f for f in self.forms if version_key(f.since) <= version_key(progress)]


def _entity(raw: dict, file: str) -> Entity:
    since = str(raw.get("since", ""))
    return Entity(
        id=raw["id"], type=raw["type"], name=raw["name"], since=since, summary=raw.get("summary", "").strip(),
        en=raw.get("en") or "", aliases=tuple(raw.get("aliases") or ()), voice=raw.get("voice") or "",
        facts=tuple(Fact(f["text"], str(f.get("since", since))) for f in raw.get("facts") or ()),
        relations=tuple(Relation(r["type"], r["target"], str(r.get("since", since)))
                        for r in raw.get("relations") or ()),
        forms=tuple(Form(f["id"], f["name"], str(f.get("since", since)), f.get("path") or "")
                    for f in raw.get("forms") or ()),
        sources=tuple(raw.get("sources") or ()), file=file)


class Lore:
    def __init__(self, entities: list[Entity], chapters: list[Chapter] = ()):
        self.entities = {e.id: e for e in entities}
        self._all = entities
        self.chapters = list(chapters)  # in story order (chapters.yaml)
        self.by_name: dict[str, list[Entity]] = {}
        for e in entities:
            for name in dict.fromkeys(n.translate(_DOTS) for n in e.names):
                self.by_name.setdefault(name, []).append(e)
        patterns: dict[str, Entity] = {}
        for e in entities:
            for name in e.names:
                name = name.translate(_DOTS)
                if e.type == "path":
                    # 「记忆」「毁灭」 are everyday words; only "记忆命途" or 「记忆」 mean the Path.
                    for form in (f"{name}命途", f"「{name}」"):
                        patterns.setdefault(form, e)
                elif len(name) >= 2 and name not in GENERIC and not (name.isascii() and len(name) < 4):
                    patterns.setdefault(name, e)
                else:
                    patterns.setdefault(f"「{name}」", e)
        self._patterns = patterns
        ordered = sorted(patterns, key=len, reverse=True)  # longest first: 丹恒·饮月 before 丹恒
        self._regex = re.compile("|".join(map(re.escape, ordered))) if ordered else None

    def people(self) -> set[str]:
        """Every name and alias of a character."""
        return {name for e in self._all if e.type == "character" for name in e.names}

    @classmethod
    def load(cls, root: Path = LORE_DIR) -> Lore:
        entities, chapters = [], []
        for path in sorted(Path(root).glob("*.yaml")):
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            entities += [_entity(raw, path.name) for raw in data.get("entities") or ()]
            chapters += [Chapter(str(raw["act"]), str(raw["title"]), str(raw["since"]))
                         for raw in data.get("chapters") or ()]
        return cls(entities, chapters)

    def __len__(self):
        return len(self.entities)

    def find(self, name: str) -> Entity | None:
        """An entity by id, name or alias; ``None`` if unknown or ambiguous."""
        if name in self.entities:
            return self.entities[name]
        hits = self.by_name.get(name.strip().translate(_DOTS), [])
        return hits[0] if len(hits) == 1 else None

    def form(self, name: str) -> Form | None:
        """The form a name (or form id) means; ``None`` for a person's ordinary name."""
        entity, name = self.find(name), name.strip().translate(_DOTS)
        return next((f for f in entity.forms if f.name.translate(_DOTS) == name), None) if entity else None

    def link(self, text: str, *, certain=False) -> list[Entity]:
        """Entities named in ``text``, in order of first mention, each once. ``certain`` leaves out
        those only named by a word that may mean something else."""
        if not text or self._regex is None:
            return []
        found = {}
        for match in self._regex.finditer(text.translate(_DOTS)):
            if certain and match.group(0) in HOMONYMS:
                continue
            entity = self._patterns[match.group(0)]
            found.setdefault(entity.id, entity)
        return list(found.values())

    def versions(self) -> list[str]:
        return sorted({e.since for e in self._all}, key=version_key)

    def chapter(self, title: str) -> Chapter | None:
        return next((c for c in self.chapters if c.title == title.strip()), None)

    def chapter_at(self, progress: str) -> Chapter | None:
        """The last chapter a player at ``progress`` has reached: what a version number means in the game."""
        if not _VERSION.match(progress or ""):
            return None
        reached = [c for c in self.chapters if version_key(c.since) <= version_key(progress)]
        return reached[-1] if reached else None

    def neighbors(self, entity: Entity, progress: str, limit=24) -> list[tuple[str, Entity, bool]]:
        """Relations known at ``progress`` in both directions: (type, other entity, outgoing)."""
        def known(r, other):
            return version_key(r.since) <= version_key(progress) and other.known(progress)

        edges = [(r.type, self.entities[r.target], True) for r in entity.relations
                 if r.target in self.entities and known(r, self.entities[r.target])]
        edges += [(r.type, e, False) for e in self._all for r in e.relations
                  if r.target == entity.id and e.id != entity.id and known(r, e)]
        return list(dict.fromkeys(edges))[:limit]

    def note(self, entity: Entity, progress: str, *, voice=False) -> dict:
        text = entity.summary
        facts = entity.facts_at(progress)[-MAX_FACTS:]
        if facts:
            text += "后来知道：" + "；".join(f.rstrip("。；") for f in facts) + "。"
        links = [f"{_RELATION_LABELS[r.type]}{self.entities[r.target].name}" for r in entity.relations
                 if r.target in self.entities and version_key(r.since) <= version_key(progress)
                 and self.entities[r.target].known(progress) and r.type in _RELATION_LABELS]
        if links:
            text += "（" + "，".join(dict.fromkeys(links)) + "）"
        note = {"name": entity.name, "kind": TYPE_LABELS[entity.type], "note": text}
        if voice and entity.voice:
            note["voice"] = entity.voice
        return note

    def validate(self) -> list[str]:
        """Problems that would make the graph wrong or leak spoilers; empty when clean."""
        problems, seen = [], {}
        for e in self._all:
            where = f"{e.file}:{e.id}"
            if e.id in seen:
                problems.append(f"{where} 与 {seen[e.id]} 重复")
            seen[e.id] = where
            if not _ID.match(e.id):
                problems.append(f"{where} id 只能用小写字母、数字和连字符")
            if e.type not in TYPES:
                problems.append(f"{where} 未知类型 {e.type}")
            versions = [e.since, *(x.since for x in (*e.facts, *e.relations, *e.forms))]
            if bad := [v for v in versions if not _VERSION.match(v)]:
                problems.append(f"{where} 版本号格式不对：{bad}")
                continue
            if any(version_key(f.since) < version_key(e.since) for f in e.facts):
                problems.append(f"{where} 有事实早于实体本身的 since")
            for f in e.forms:
                if f.id in seen:
                    problems.append(f"{where} 的形态 {f.id} 与 {seen[f.id]} 重复")
                seen[f.id] = f"{where}（{f.name}）"
                if not _ID.match(f.id):
                    problems.append(f"{where} 的形态 id 只能用小写字母、数字和连字符：{f.id}")
                if version_key(f.since) < version_key(e.since):
                    problems.append(f"{where} 的形态 {f.name} 早于实体本身的 since")
                if f.path and getattr(self.entities.get(f.path), "type", "") != "path":
                    problems.append(f"{where} 的形态 {f.name} 指向不存在的命途 {f.path}")
            if not e.summary or len(e.summary) > 160:
                problems.append(f"{where} summary 为空或超过 160 字")
            if long := [f.text[:12] for f in e.facts if len(f.text) > 90]:
                problems.append(f"{where} 事实超过 90 字：{long}")
            if not e.sources:
                problems.append(f"{where} 缺少出处")
            for r in e.relations:
                if r.type not in RELATIONS:
                    problems.append(f"{where} 未知关系 {r.type}")
                if r.target not in self.entities:
                    problems.append(f"{where} 关系指向不存在的 {r.target}")
        for name, hits in self.by_name.items():
            if len({h.id for h in hits}) > 1 and name not in GENERIC:
                problems.append(f"名字「{name}」同时指向 {[h.id for h in hits]}")
        titles = set()
        for i, c in enumerate(self.chapters):
            if not _VERSION.match(c.since):
                problems.append(f"chapters.yaml「{c.title}」版本号格式不对：{c.since}")
            elif i and _VERSION.match(self.chapters[i - 1].since) and \
                    version_key(c.since) < version_key(self.chapters[i - 1].since):
                problems.append(f"chapters.yaml「{c.title}」排在更晚版本的章节后面")
            if c.title in titles:
                problems.append(f"chapters.yaml「{c.title}」重复")
            titles.add(c.title)
        return problems


_RELATION_LABELS = {"member_of": "属于", "follows": "行于", "aeon_of": "星神", "located_in": "位于",
                    "family": "亲属", "mentor": "师徒", "leads": "领导"}
RELATION_NAMES = _RELATION_LABELS | {"aeon_of": "星神是", "appears_in": "出场于", "ally": "同伴", "rival": "对立",
                                     "created": "创造"}


@lru_cache(maxsize=1)
def default_lore() -> Lore:
    return Lore.load()


def infer_progress(lore: Lore, texts, setting: str = "", names=()) -> str:
    """The later of the player's setting and the newest entity the branch has shown.

    ``texts`` are free text and only link through the conservative name rules. ``names``
    (cast lists, speaker lines) are matched exactly, single-character names included, so
    they must never be dialogue: a spoken 「秩序」 would otherwise raise the gate.
    """
    seen = [e.since for text in texts for e in lore.link(text, certain=True)]
    for text in names:
        seen += [lore.find(name).since for name in re.split(r"[，,、/：:\s]+", text) if name and lore.find(name)]
    if setting and _VERSION.match(setting):
        seen.append(setting)
    return latest(seen)


def _seen(branch) -> tuple[list[str], list[str]]:
    """(free texts, exact-match names) that count towards progress.

    Only what the game showed counts: fork and continuation nodes carry the player's
    what-if wording and the model's prose, so they are skipped. Dialogue is free text;
    only the cast is matched exactly (the capture worker adds each speaker to it; a
    bridge plugin's "姬子：台词" first line is dialogue, not a name).
    """
    texts, names = [], []
    for n in branch:
        if n.get("kind") in ("fork", "continuation"):
            continue
        texts.append(n["content"])
        names.append(n.get("cast", ""))
    return texts, names


def branch_progress(lore: Lore, branch, setting: str = "") -> str:
    """Spoiler progress for a branch: the setting, or the newest entity the game has shown in it."""
    texts, names = _seen(branch)
    return infer_progress(lore, texts, setting, names=names)


def glossary(branch, text, *, setting="", lore: Lore | None = None, limit=6, progress=None) -> list[dict]:
    """In-game 智库: notes on what ``text`` names, for a player who has seen ``branch``."""
    lore = lore if lore is not None else default_lore()
    progress = progress or branch_progress(lore, branch, setting)
    return [lore.note(e, progress) for e in lore.link(text) if e.known(progress)][:limit]


def path_of(lore: Lore, name: str, progress: str) -> tuple[str, str]:
    """(id of the face, path without the ``path-`` prefix) of a person, one of their forms or an Aeon.

    The path only once the story has revealed it: some people change paths later on. A form's
    name (银狼LV.999) means that form: its own face, and the path that form walks. The person's
    ordinary name keeps the path of their first form, the one its face shows.
    """
    entity = lore.find(name)
    if not entity or entity.type not in ("character", "aeon"):
        return "", ""
    if form := lore.form(name):
        return form.id, form.path.removeprefix("path-") if version_key(form.since) <= version_key(progress) else ""
    walked = [r for r in entity.relations if r.type in ("follows", "aeon_of") and r.target.startswith("path-")
              and version_key(r.since) <= version_key(progress)]
    walked = [r for r in walked if r.target not in {f.path for f in entity.forms}] or walked
    # Same version twice (the Trailblazer): the one listed last is the one walked later.
    chosen = sorted(walked, key=lambda r: version_key(r.since))[-1] if walked else None
    return entity.id, chosen.target.removeprefix("path-") if chosen else ""


def world_context(branch, *, actor=None, setting="", lore: Lore | None = None,
                  limit=NOTE_LIMIT) -> dict | None:
    """Notes on the speaker and on what this branch itself names, gated to the player's progress.

    Only the branch counts, never the player's question: in the companion eval, notes
    pulled in by a question ("你是不是持明族？") let the character half-confirm a later
    reveal, and a main-story "current stage" made models narrate events the branch never
    showed. Both lowered the grounding score, so neither is sent.
    """
    lore = lore if lore is not None else default_lore()
    if not len(lore):
        return None
    progress = branch_progress(lore, branch, setting)
    known: dict[str, Entity] = {}
    if actor and (me := lore.find(actor)) and me.known(progress):
        known[me.id] = me
    if len(known) < limit:
        for node in reversed(branch):  # newest first: the current scene matters most
            for e in lore.link(node["content"] + "\n" + node.get("cast", "")):
                if e.known(progress) and e.id not in known:
                    known[e.id] = e
                    if len(known) >= limit:
                        break
            if len(known) >= limit:
                break
    notes = [lore.note(e, progress, voice=e.name == actor or actor in e.aliases) for e in known.values()]
    return {"progress": progress, "notes": notes} if notes else None
