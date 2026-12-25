"""Does the lore know every name no later than the story does? Checked against the scripts of the main missions.

The panel guesses how far a player is from the names in the subtitles: the newest ``since`` among them. An
entry dated later than the first scene that speaks its name therefore opens up chapters the player has not
reached. This reads the English scripts of the Trailblaze missions from the Fandom wiki (kept in ``runs/``,
never committed) and reports

  1. entries whose English name is spoken in the main story before their ``since``;
  2. missions after which the guess would be a later version than the mission's own.

    python scripts/lore_versions.py [--refresh]

Read the lines before changing anything: an English word can mean something else (Jade Gate), or stand for
another Chinese name. Run it after adding a version to the lore.
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

import yaml

from astral_agents.lore import GENERIC, HOMONYMS, LORE_DIR, version_key

API = "https://honkai-star-rail.fandom.com/api.php?"
CACHE = Path(__file__).resolve().parents[1] / "runs" / "mission-scripts.json"
KEEP = 7 * 86400  # seconds: an old copy lacks the newest missions and would say that all is well


def _ask(**query) -> dict:
    request = urllib.request.Request(API + urllib.parse.urlencode({"format": "json", "action": "query", **query}),
                                     headers={"User-Agent": "Mozilla/5.0 (lore check)"})
    with urllib.request.urlopen(request, timeout=60) as reply:
        return json.load(reply)


def dialogue(raw: str) -> str:
    """What the player reads in a mission page: its dialogue, without sound files, notes and link targets."""
    start = raw.find("==Dialogue")
    if start < 0:
        return ""
    text = re.split(r"\n==[^=]", raw[start + 2:])[0]
    text = re.sub(r"<!--.*?-->|<ref[^>]*/>|<ref.*?</ref>|\{\{(?:A|Preview)\b[^{}]*\}\}", "", text, flags=re.S)
    return re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", text)


def scripts(refresh=False) -> list[dict]:
    """[{title, version, text}] of the main missions, oldest first."""
    if refresh or not CACHE.exists() or time.time() - CACHE.stat().st_mtime > KEEP:
        titles, found = set(), []
        for category in ("Trailblaze Missions", "Trailblaze Continuances"):
            more = {}
            while more is not None:
                page = _ask(list="categorymembers", cmtitle=f"Category:{category}", cmlimit="500", cmnamespace="0", **more)
                titles |= {m["title"] for m in page["query"]["categorymembers"]}
                more = page.get("continue")
        titles = sorted(titles)
        for i in range(0, len(titles), 40):
            pages = _ask(prop="revisions", rvprop="content", rvslots="main", titles="|".join(titles[i:i + 40]))
            for page in pages["query"]["pages"].values():
                raw = page["revisions"][0]["slots"]["main"]["*"] if "revisions" in page else ""
                version, text = re.search(r"\{\{Change History\|\s*(\d+\.\d+)", raw), dialogue(raw)
                if version and text:
                    found.append({"title": page["title"], "version": version[1], "text": text})
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        CACHE.write_text(json.dumps(found, ensure_ascii=False), encoding="utf-8")
    return sorted(json.loads(CACHE.read_text(encoding="utf-8")), key=lambda m: version_key(m["version"]))


def says(text: str, name: str) -> bool:
    return name in text and re.search(rf"(?<![A-Za-z]){re.escape(name)}(?![A-Za-z])", text) is not None


def names(root: Path = LORE_DIR) -> list[tuple[str, str, str, str]]:
    """(id, Chinese name, since, English name) of what a line of dialogue can name."""
    out = []
    for path in sorted(root.glob("*.yaml")):
        for e in yaml.safe_load(path.read_text(encoding="utf-8")).get("entities", []):
            english = re.sub(r"\s*\(.*?\)|^The ", "", e.get("en") or "").strip()
            # A name in Latin letters (Archer) is an English word here, and unmistakable in the Chinese subtitles.
            if len(english) > 3 and e["type"] not in ("path", "arc") and not e["name"].isascii() \
                    and e["name"] not in GENERIC | HOMONYMS:
                out.append((e["id"], e["name"], str(e["since"]), english))
    return out


def report(missions: list[dict], entries) -> tuple[list[str], list[str]]:
    """(entries named before their since, missions that push the guess past their own version)."""
    early, pushed, seen = [], [], set()
    for m in missions:
        here = [e for e in entries if says(m["text"], e[3])]
        for eid, name, since, _ in here:
            if eid not in seen and version_key(since) > version_key(m["version"]):
                early.append(f"{eid}（{name}）since {since}，{m['version']} 的《{m['title']}》里已经出现")
            seen.add(eid)
        newest = max(here, key=lambda e: version_key(e[2]), default=None)
        if newest and version_key(newest[2]) > version_key(m["version"]):
            pushed.append(f"{m['version']}《{m['title']}》会被当成 {newest[2]}（{newest[1]}）")
    return early, pushed


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--refresh", action="store_true", help="download the scripts again")
    missions = scripts(parser.parse_args().refresh)
    early, pushed = report(missions, names())
    print(f"{len(missions)} 个主线任务，{missions[0]['version']}–{missions[-1]['version']}")
    print(f"\n名字比 since 出现得早：{len(early)} 条", *early, sep="\n  ")
    print(f"\n进度会被推晚的任务：{len(pushed)} 个（{100 * len(pushed) / len(missions):.0f}%）", *pushed, sep="\n  ")
