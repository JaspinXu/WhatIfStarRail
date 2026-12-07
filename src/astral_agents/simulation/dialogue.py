"""Character-voiced line pools for the offline policies.

Lines rotate by round with a per-run offset, so consecutive uses of the same
kind of action never repeat a line, the run stays deterministic, and a different
seed starts each character on a different line.
"""
from __future__ import annotations

import hashlib

LINES: dict[str, dict[str, tuple[str, ...]]] = {
    "march_7th": {
        "investigate": (
            "等等，{place}这里有点不对劲，我先拍下来再仔细看！",
            "{place}交给我！相机准备好了，有异常一张都别想跑。",
            "我在{place}多绕一圈，确认过的东西再跟大家说。",
            "别急别急，我先把{place}的角落都拍一遍，回头对照着看。",
        ),
        "reveal": (
            "大家快看，我确认了“{clue}”，照片都留着，可以随时复查！",
            "“{clue}”这条我已经核对过了，先共享出来，咱们一起想下一步。",
            "好消息！“{clue}”有着落了，我把记录同步给你们。",
        ),
        "repair": (
            "{resource}只剩{percent}了，我先把它稳住，你们放心查！",
            "等等，{resource}掉到{percent}了，我去补一把，不能让大家冒险。",
            "{resource}才{percent}……不行不行，先修这个，安全第一！",
        ),
        "move": (
            "{origin}这边我看完啦，我去{destination}碰碰运气！",
            "这里暂时没新发现，我先去{destination}，有情况马上喊你们。",
            "走啦走啦，{destination}说不定藏着关键照片！",
        ),
        "ask": (
            "{target}，你那边看到的时间顺序是怎样的？我们对一下照片！",
            "嘿，{target}，你刚才注意到什么奇怪的地方没？说说嘛。",
            "{target}，帮我确认一下：你看到的和我拍到的对得上吗？",
        ),
        "wait": (
            "唔……线索还不够，我先盯着，有动静立刻告诉大家。",
            "先别乱动，我再观察一会儿，别漏掉什么。",
            "我就在这儿守着，有新情况第一时间拍下来！",
        ),
    },
    "dan_heng": {
        "investigate": (
            "先查{place}。未核实的部分不下结论。",
            "{place}的记录需要逐条比对。我来。",
            "这里还有疑点。我继续核验{place}。",
        ),
        "reveal": (
            "结论：“{clue}”已确认。证据已同步。",
            "“{clue}”核对无误，公开给各位。",
            "共享一条已验证的信息——“{clue}”。依据可复查。",
        ),
        "repair": (
            "{resource}仅剩{percent}。先处理它。",
            "{resource}降到{percent}，风险过高。我来稳定。",
            "先修{resource}，{percent}撑不了太久。",
        ),
        "move": (
            "{origin}已无新线索。转往{destination}。",
            "去{destination}。保持联络。",
            "此处查完了。下一站，{destination}。",
        ),
        "ask": (
            "{target}，你观察到的时间顺序？",
            "{target}，说说你看到的。我需要交叉比对。",
            "{target}，你的记录和我的对得上吗？",
        ),
        "wait": (
            "证据不足。先观察。",
            "暂不行动。等更多信息。",
            "现在下结论太早。我在原地警戒。",
        ),
    },
    "himeko": {
        "investigate": (
            "我来看看{place}的主控记录，大家按计划推进。",
            "{place}还有没查完的地方，我先把它理清楚。",
            "别着急，{place}的细节往往最关键，我仔细核对一遍。",
        ),
        "reveal": (
            "我已经确认了“{clue}”，先让大家都知道，我们再决定下一步。",
            "“{clue}”这条信息很关键，我把它共享出来，大家一起判断。",
            "好，“{clue}”核实了。证据链又往前走了一步。",
        ),
        "repair": (
            "{resource}只有{percent}了，我来调配，你们专心调查。",
            "先把{resource}从{percent}拉回来，列车组可不能在这里抛锚。",
            "{resource}降到{percent}，我负责稳住它，我们按顺序来。",
        ),
        "move": (
            "{origin}这边差不多了，我去{destination}看看，保持通讯。",
            "我转去{destination}，有任何发现随时汇报。",
            "下一步去{destination}——我们按这个顺序推进。",
        ),
        "ask": (
            "{target}，把你观察到的情况按时间顺序告诉我好吗？",
            "{target}，你那边有什么发现？我们对一对。",
            "{target}，说说你的判断，我想听听不同角度。",
        ),
        "wait": (
            "信息还不完整，先稳住阵脚，大家注意安全。",
            "我先观察一下局势，别急着下结论。",
            "等一等，让线索自己浮出来。",
        ),
    },
    "welt": {
        "investigate": (
            "{place}的残留数据我来分析，先把风险边界留清楚。",
            "我在{place}再仔细看看。答案往往藏在细节里。",
            "{place}的异常值得深究，我来核验。",
        ),
        "reveal": (
            "“{clue}”已经确认，我把它交给大家，判断时请留意风险。",
            "我核实了“{clue}”。这条线索可以作为证据链的一环。",
            "说一件已确认的事：“{clue}”。接下来要谨慎行事。",
        ),
        "repair": (
            "{resource}跌到{percent}，我来稳定它，不能让局面失控。",
            "{resource}只有{percent}，先处理，再谈调查。",
            "我去稳住{resource}。{percent}，已经接近警戒线了。",
        ),
        "move": (
            "{origin}已经看完了，我去{destination}，保持警惕。",
            "我前往{destination}。各位注意自身安全。",
            "去{destination}看看。那里可能有我们要的答案。",
        ),
        "ask": (
            "{target}，你注意到的时间顺序是什么？我们核对一下。",
            "{target}，说说你的观察，任何细节都可能有用。",
            "{target}，你怎么看？我想听听你的判断。",
        ),
        "wait": (
            "情况尚不明朗，先按兵不动。",
            "我们还缺证据，贸然行动风险太大。",
            "稍安勿躁，先观察局势变化。",
        ),
    },
}

# Short closing beats, rotated independently of the line pool. Five slots are
# coprime with the 3–4 line variants, so a (line, beat) pair recurs only every
# 15–20 uses of the same action kind, longer than any scenario run.
BEATS: dict[str, tuple[str, ...]] = {
    "march_7th": ("", "相信我！", "放心交给我～", "嘿嘿。", "大家都要小心哦。"),
    "dan_heng": ("", "保持警惕。", "别分心。", "我心里有数。", "继续。"),
    "himeko": ("", "大家保持通讯。", "别慌，我们一步步来。", "相信列车组。", "辛苦大家了。"),
    "welt": ("", "保持冷静。", "慎重行事。", "经验告诉我不能大意。", "注意安全。"),
}

DEFAULT_LINES: dict[str, tuple[str, ...]] = {
    "investigate": ("我先检查{place}，确认过的部分再告诉大家。",),
    "reveal": ("我已确认“{clue}”。先共享证据，再讨论下一步。",),
    "repair": ("{resource}只剩{percent}，我先把它稳住。",),
    "move": ("这里暂时没有新证据，我去{destination}继续确认。",),
    "ask": ("{target}，把你观察到的时间顺序告诉我。",),
    "wait": ("暂时没有足够依据，先保持观察。",),
}


def compose(
    character_id: str,
    kind: str,
    round_no: int,
    run_seed: int,
    **context: str,
) -> str:
    """Render one line for ``character_id``; ``run_seed`` only shifts the rotations."""
    options = LINES.get(character_id, {}).get(kind) or DEFAULT_LINES[kind]
    beats = BEATS.get(character_id, ("",))
    line = options[(_offset(run_seed, character_id, kind) + round_no) % len(options)]
    beat = beats[(_offset(run_seed, character_id, "beat") + round_no) % len(beats)]
    return line.format(**context) + beat


def _offset(run_seed: int, character_id: str, salt: str) -> int:
    digest = hashlib.sha256(f"{run_seed}:{character_id}:{salt}".encode()).hexdigest()
    return int(digest[:8], 16)
