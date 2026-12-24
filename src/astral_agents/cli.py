from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from astral_agents.config import DEFAULT_SCENARIO_DIR, load_scenario
from astral_agents.domain.models import RunConfig
from astral_agents.env import (
    COMPANION_DB_DEFAULT,
    SIMULATION_DB_DEFAULT,
    load_local_env,
    project_path,
)
from astral_agents.evaluation.metrics import evaluate_run
from astral_agents.exporter import write_demo_archive
from astral_agents.simulation.engine import SimulationEngine
from astral_agents.simulation.observation import build_observation
from astral_agents.storage.repository import SQLiteRepository

app = typer.Typer(
    name="whatifstarrail",
    help="WhatIfStarRail · 星铁如果说：星铁伴游与多人物叙事工作台。",
    no_args_is_help=True,
)
console = Console()


def _ensure_unicode_output(streams=None) -> None:
    """Switch stdout/stderr to UTF-8 when their encoding cannot represent Chinese.

    Redirected output on English-locale Windows is encoded as cp1252, so every
    Chinese line raised UnicodeEncodeError. Interactive consoles are unaffected,
    and streams that already handle Chinese (UTF-8, GBK) are left untouched.
    """
    for stream in streams if streams is not None else (sys.stdout, sys.stderr):
        encoding = getattr(stream, "encoding", None)
        if not encoding or not hasattr(stream, "reconfigure"):
            continue
        try:
            "星铁".encode(encoding)
        except (UnicodeEncodeError, LookupError):
            stream.reconfigure(encoding="utf-8")


@app.callback()
def _load_env() -> None:
    """Read the project .env before any command; shell variables take precedence.

    Click runs this group callback before it parses the subcommand, so the
    envvar-backed options below already see the .env values. Relative database
    paths from the environment are anchored at the project root, matching the UI.
    """
    load_local_env()
    for name in ("ASTRAL_DATABASE", "ASTRAL_COMPANION_DATABASE"):
        if os.getenv(name):
            os.environ[name] = str(project_path(os.environ[name]))


ScenarioOption = Annotated[
    Path,
    typer.Option("--scenario", "-s", help="场景配置目录。"),
]
DatabaseOption = Annotated[
    Path,
    typer.Option("--database", "-d", envvar="ASTRAL_DATABASE", help="多人物模拟 SQLite 数据库。"),
]
CompanionDatabaseOption = Annotated[
    Path,
    typer.Option("--database", "-d", envvar="ASTRAL_COMPANION_DATABASE", help="伴游 SQLite 数据库。"),
]


@app.command()
def validate(
    scenario: ScenarioOption = DEFAULT_SCENARIO_DIR,
) -> None:
    """校验场景 schema 与所有交叉引用。"""
    bundle = load_scenario(scenario)
    console.print(
        Panel.fit(
            f"[bold green]配置有效[/bold green]\n"
            f"场景：{bundle.scenario.title} · v{bundle.scenario.version}\n"
            f"角色：{len(bundle.characters)}｜地点：{len(bundle.scenario.locations)}｜"
            f"线索：{len(bundle.scenario.clues)}\n"
            f"摘要：{bundle.config_digest}",
            title="WhatIfStarRail validation",
        )
    )


def _fail(message: str) -> None:
    console.print(f"[red]{message}[/red]")
    raise typer.Exit(code=1)


class _SimulationErrors:
    """Turn expected simulation failures into one readable line instead of a traceback."""

    def __init__(self, database: Path, run_id: str = "") -> None:
        self.database = database
        self.run_id = run_id

    def __enter__(self) -> None:
        return None

    def __exit__(self, exc_type, exc, traceback) -> bool:
        from astral_agents.simulation.engine import (
            IncompatibleRunError,
            RunTerminalError,
            StoryBackgroundError,
        )
        from astral_agents.storage.repository import (
            ConcurrentRunUpdateError,
            RunNotFoundError,
        )

        if exc is None:
            return False
        if isinstance(exc, RunNotFoundError):
            _fail(
                f"数据库 {self.database} 中没有运行 {self.run_id}；"
                "请用 -d 指定建档时使用的数据库。"
            )
        if isinstance(exc, IncompatibleRunError):
            _fail(f"该运行与当前加载的场景配置不一致，无法继续或回放：{exc}")
        if isinstance(exc, RunTerminalError):
            _fail(f"运行 {self.run_id} 已经结束，不能继续推进。")
        if isinstance(exc, ConcurrentRunUpdateError):
            _fail("另一个进程刚刚推进了同一运行，本轮未提交；请重试。")
        if isinstance(exc, StoryBackgroundError):
            _fail(str(exc))
        return False


def _command_hint(command: str, run_id: str, scenario: Path, database: Path) -> str:
    def quoted(path: Path) -> str:
        text = str(path)
        return f'"{text}"' if " " in text else text

    parts = ["whatifstarrail", command, run_id]
    if database.resolve() != SIMULATION_DB_DEFAULT.resolve():
        parts += ["-d", quoted(database)]
    if scenario.resolve() != DEFAULT_SCENARIO_DIR.resolve():
        parts += ["-s", quoted(scenario)]
    return " ".join(parts)


def _print_model_calls(records: list) -> None:
    """Report how many LLM calls were answered by the model vs. the offline fallback."""
    from astral_agents.evaluation.metrics import summarize_model_calls
    from astral_agents.simulation.policies import FALLBACK_REASON_LABELS

    summary = summarize_model_calls(
        [trace for record in records for trace in record.model_calls]
    )
    if not summary["calls"]:
        return
    reasons = "、".join(
        f"{FALLBACK_REASON_LABELS.get(reason, reason)}×{count}"
        for reason, count in summary["reasons"].items()
    )
    color = "yellow" if summary["fallbacks"] else "green"
    console.print(
        f"[{color}]模型调用 {summary['calls']} 次 · 模型决策 {summary['succeeded']} · "
        f"回退离线策略 {summary['fallbacks']}[/{color}]"
        + (f"（{reasons}）" if reasons else "")
    )


@app.command("run")
def run_command(
    scenario: ScenarioOption = DEFAULT_SCENARIO_DIR,
    database: DatabaseOption = SIMULATION_DB_DEFAULT,
    seed: Annotated[
        int,
        typer.Option(
            "--seed",
            help="随机种子：heuristic 下决定台词轮换与同场询问对象；scripted 不受影响；"
            "llm 模式无法逐字复现。",
        ),
    ] = 42,
    policy: Annotated[
        str,
        typer.Option(
            "--policy",
            help="heuristic（离线启发式）、scripted（固定示例轨迹）或 llm"
            "（OpenAI 兼容 Chat Completions，失败的调用会回退离线策略）。",
        ),
    ] = "heuristic",
    rounds: Annotated[
        int | None,
        typer.Option("--rounds", min=0, help="最多推进轮数；默认运行到终局。"),
    ] = None,
    model: Annotated[
        str,
        typer.Option(
            "--model", help="LLM 模式使用的模型名；默认读取 ASTRAL_OPENAI_MODEL。"
        ),
    ] = "",
    memory_strategy: Annotated[
        str,
        typer.Option("--memory", help="event_retrieval、recent_only 或 none。"),
    ] = "event_retrieval",
) -> None:
    """新建并运行一次模拟。"""
    if policy not in {"heuristic", "scripted", "llm"}:
        raise typer.BadParameter("policy 必须是 heuristic、scripted 或 llm")
    if memory_strategy not in {"event_retrieval", "recent_only", "none"}:
        raise typer.BadParameter(
            "memory 必须是 event_retrieval、recent_only 或 none"
        )
    model = model or os.getenv("ASTRAL_OPENAI_MODEL", "gpt-5.6-sol")
    if policy == "llm" and not os.getenv("OPENAI_API_KEY"):
        console.print(
            "[yellow]未配置 OPENAI_API_KEY：本次改用 heuristic 离线策略，"
            "档案中也会记为 heuristic。[/yellow]"
        )
        policy = "heuristic"
    bundle = load_scenario(scenario)
    repository = SQLiteRepository(database)
    engine = SimulationEngine(bundle, repository)
    with _SimulationErrors(database):
        run_id = engine.create_run(
            RunConfig(
                scenario_id=bundle.scenario.id,
                seed=seed,
                policy=policy,
                model=model,
                memory_strategy=memory_strategy,
            )
        )
    with _SimulationErrors(database, run_id):
        records = engine.run(run_id, rounds=rounds)
    state = repository.get_state(run_id)
    console.print(
        Panel.fit(
            f"[bold cyan]{run_id}[/bold cyan]\n"
            f"策略 {policy}"
            + (f" · 模型 {model}" if policy == "llm" else "")
            + f"｜已推进 {len(records)} 轮｜当前第 {state.round_no} 轮｜"
            f"状态 [bold]{state.status.value}[/bold]\n"
            f"状态摘要 {state.state_digest()}",
            title="运行完成",
        )
    )
    _print_model_calls(records)
    for label, command in (("继续", "resume"), ("回放", "replay")):
        # soft_wrap keeps long database paths on one copy-pasteable line.
        console.print(
            f"{label}：{_command_hint(command, run_id, scenario, database)}",
            soft_wrap=True,
            highlight=False,
            markup=False,
        )


@app.command()
def step(
    run_id: str,
    scenario: ScenarioOption = DEFAULT_SCENARIO_DIR,
    database: DatabaseOption = SIMULATION_DB_DEFAULT,
) -> None:
    """从最近保存点单步推进一轮。"""
    engine = SimulationEngine(load_scenario(scenario), SQLiteRepository(database))
    with _SimulationErrors(database, run_id):
        record = engine.step(run_id)
    console.print(
        f"[green]第 {record.round_no} 轮已提交[/green] · "
        f"{len(record.events)} 个事件 · {len(record.diffs)} 项状态变化 · "
        f"{record.duration_ms} ms · 状态 {record.state_after.status.value}"
    )
    _print_model_calls([record])


@app.command()
def resume(
    run_id: str,
    scenario: ScenarioOption = DEFAULT_SCENARIO_DIR,
    database: DatabaseOption = SIMULATION_DB_DEFAULT,
    rounds: Annotated[
        int | None,
        typer.Option("--rounds", min=0, help="继续轮数；默认运行到终局。"),
    ] = None,
) -> None:
    """恢复已有运行。"""
    repository = SQLiteRepository(database)
    engine = SimulationEngine(load_scenario(scenario), repository)
    with _SimulationErrors(database, run_id):
        records = engine.run(run_id, rounds=rounds)
        state = repository.get_state(run_id)
    console.print(
        f"[green]恢复完成[/green] · 新推进 {len(records)} 轮 · "
        f"第 {state.round_no} 轮 · {state.status.value}"
    )
    _print_model_calls(records)


@app.command()
def replay(
    run_id: str,
    scenario: ScenarioOption = DEFAULT_SCENARIO_DIR,
    database: DatabaseOption = SIMULATION_DB_DEFAULT,
) -> None:
    """从轮 0 快照重放已确认事件并校验摘要。"""
    engine = SimulationEngine(load_scenario(scenario), SQLiteRepository(database))
    with _SimulationErrors(database, run_id):
        result = engine.replay(run_id)
    color = "green" if result.matched else "red"
    console.print(
        Panel.fit(
            f"[{color}]{'回放一致' if result.matched else '回放不一致'}[/{color}]\n"
            f"轮数：{result.rounds_replayed}\n"
            f"保存摘要：{result.expected_digest}\n"
            f"回放摘要：{result.actual_digest}\n"
            f"保存时间线：{result.expected_timeline_hash}\n"
            f"回放时间线：{result.actual_timeline_hash}\n"
            f"事件双写一致：{'是' if result.event_sources_consistent else '否'}",
            title="Deterministic replay",
        )
    )
    if not result.matched:
        raise typer.Exit(code=2)


@app.command()
def inspect(
    run_id: str,
    character: Annotated[
        str | None,
        typer.Option("--character", "-c", help="仅查看该角色有权限读取的视角。"),
    ] = None,
    round_no: Annotated[
        int | None,
        typer.Option("--round", "-r", help="查看指定轮次；默认当前轮。"),
    ] = None,
    scenario: ScenarioOption = DEFAULT_SCENARIO_DIR,
    database: DatabaseOption = SIMULATION_DB_DEFAULT,
) -> None:
    """检查公开世界状态，或安全查看一个角色的独立视角。"""
    bundle = load_scenario(scenario)
    repository = SQLiteRepository(database)
    with _SimulationErrors(database, run_id):
        latest = repository.get_state(run_id)
    if round_no is not None and not 0 <= round_no <= latest.round_no:
        raise typer.BadParameter(
            f"该运行目前只有第 0–{latest.round_no} 轮快照。", param_hint="--round"
        )
    if character and character not in bundle.character_map:
        raise typer.BadParameter(
            f"未知角色：{character}；可选 {', '.join(bundle.character_map)}",
            param_hint="--character",
        )
    selected_round = latest.round_no if round_no is None else round_no
    state = repository.get_state_at_round(run_id, selected_round)
    if character:
        decision_state = (
            repository.get_round(run_id, selected_round).state_before
            if selected_round
            else state
        )
        events = repository.get_events(
            run_id, end_round=decision_state.round_no
        )
        observation = build_observation(
            character, decision_state, events, bundle
        )
        memories = [
            memory
            for memory in repository.get_memories(run_id, character)
            if memory.created_round <= decision_state.round_no
        ]
        perspective_label = (
            f"第 {selected_round} 轮行动前"
            if selected_round
            else "轮 0 初始简报后"
        )
        console.print(
            Panel(
                json.dumps(
                    {
                        "observation": observation.model_dump(mode="json"),
                        "memories": [
                            memory.model_dump(mode="json") for memory in memories[:8]
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                title=(
                    f"{bundle.character_map[character].display_name} · "
                    f"{perspective_label}视角"
                ),
            )
        )
        return
    table = Table(title=f"第 {selected_round} 轮公开状态")
    table.add_column("字段")
    table.add_column("值")
    table.add_row("阶段", state.phase)
    table.add_row("状态", state.status.value)
    table.add_row("资源", json.dumps(state.resources, ensure_ascii=False))
    table.add_row("开放悬念", ", ".join(state.open_threads) or "无")
    table.add_row("状态摘要", state.state_digest())
    console.print(table)


@app.command("export")
def export_command(
    run_id: str,
    database: DatabaseOption = SIMULATION_DB_DEFAULT,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="输出 ZIP 路径。"),
    ] = None,
    include_private: Annotated[
        bool,
        typer.Option(
            "--include-private",
            help="导出完整研究 trace（会包含私密记忆与决策理由）。",
        ),
    ] = False,
) -> None:
    """导出默认脱敏的演示包。"""
    target = output or Path("exports") / f"{run_id}.zip"
    with _SimulationErrors(database, run_id):
        path = write_demo_archive(
            SQLiteRepository(database),
            run_id,
            target,
            include_private=include_private,
        )
    privacy = "完整研究 trace" if include_private else "脱敏演示包"
    console.print(f"[green]已导出 {privacy}[/green]：{path}")


@app.command()
def metrics(
    run_id: str,
    database: DatabaseOption = SIMULATION_DB_DEFAULT,
) -> None:
    """输出运行评测指标。"""
    with _SimulationErrors(database, run_id):
        result = evaluate_run(SQLiteRepository(database), run_id)
    console.print_json(json.dumps(result, ensure_ascii=False))


@app.command("eval-companion")
def eval_companion(
    model: Annotated[str, typer.Option("--model", "-m", help="被评测的生成模型。")] = "",
    judge_model: Annotated[str, typer.Option("--judge", help="评审模型，建议与生成模型不同。")] = "",
    protocol: Annotated[str, typer.Option(help="chat 或 responses。")] = "chat",
    only: Annotated[list[str] | None, typer.Option(help="只跑指定用例 ID 或类型。")] = None,
    repeat: Annotated[int, typer.Option(min=1, max=10)] = 1,
    out: Annotated[Path | None, typer.Option(help="保存完整 JSON 结果。")] = None,
) -> None:
    """用真实模型评测伴游对话与续演：确定性检查 + LLM 评审。"""
    from astral_agents.companion_eval import run_suite

    model = model or os.getenv("ASTRAL_OPENAI_MODEL", "")
    if not (model and os.getenv("OPENAI_API_KEY")):
        raise typer.BadParameter("需要 OPENAI_API_KEY 与 --model（或 ASTRAL_OPENAI_MODEL）。")
    report = run_suite(model=model, judge_model=judge_model or model, protocol=protocol,
                       only=only, repeat=repeat)
    summary = report["summary"]
    table = Table(title=f"{model} · prompt {report['prompt_version']} · judge {report['judge_model']}")
    table.add_column("指标")
    table.add_column("结果", justify="right")
    for name, value in summary["check_pass_rate"].items():
        table.add_row(f"检查 · {name}", f"{value:.0%}")
    for name, value in summary["judge_mean"].items():
        table.add_row(f"评审 · {name}", str(value))
    for name in ("cases", "errors", "latency_p50_s", "chat_chars_median", "story_chars_median"):
        table.add_row(name, str(summary[name]))
    console.print(table)
    for record in report["records"]:
        failed = [k for k, v in record["checks"].items() if not v]
        if record["error"] or failed:
            console.print(f"[yellow]{record['id']}[/yellow] {record['error'] or '未通过：' + ', '.join(failed)}")
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        console.print(f"完整结果：{out}")


@app.command("capture-replay")
def capture_replay(
    frames: Annotated[Path, typer.Argument(help="评测帧目录（按文件名排序的 .jpg / .png，只放本机，不进仓库）。")],
    baseline: Annotated[Path | None, typer.Option(help="上一次回放保存的 JSON，用来逐帧对比。")] = None,
    out: Annotated[Path | None, typer.Option(help="保存这次回放的 JSON，作为下次的基线。")] = None,
    pipeline: Annotated[bool, typer.Option(
        "--pipeline", help="按玩家节奏把帧送进完整的采集流程（门控、识别队列、提交器），对比最后存下的台词。")] = False,
    hold: Annotated[float, typer.Option(min=0.1, help=(
        "--pipeline 时没有时间戳的帧每帧停留的秒数（调小就是快速点击）；"
        "文件名带录制时间（序号-时间戳.jpg）时按录制节奏回放。"))] = 0.5,
) -> None:
    """离线回放录下的游戏画面：改字幕版面规则后，先和上一次的识别结果逐帧对比。"""
    import numpy as np
    from PIL import Image

    from astral_agents.subtitles import ocr_engine, replay, replay_changes

    paths = sorted(p for p in frames.iterdir() if p.suffix.lower() in {".jpg", ".jpeg", ".png"})
    if not paths:
        raise typer.BadParameter(f"{frames} 里没有 .jpg / .png 帧。")

    def load(path):
        return np.ascontiguousarray(np.asarray(Image.open(path).convert("RGB"))[:, :, ::-1])

    if pipeline:
        _replay_pipeline(paths, load, hold, baseline, out)
        return
    images = (load(p) for p in paths)
    results, seconds = replay(images, ocr_engine())
    lines = [r for r in results if r["line"]]
    console.print(f"{len(paths)} 帧：{len(lines)} 帧读出台词，其中 {sum(1 for r in lines if r['speaker'])} 帧有说话人；"
                  f"OCR 中位 {np.median(seconds) * 1000:.0f} ms，p90 {np.percentile(seconds, 90) * 1000:.0f} ms。")
    console.print("说话人：" + "、".join(dict.fromkeys(r["speaker"] for r in lines if r["speaker"])))
    if baseline:
        before = json.loads(baseline.read_text(encoding="utf-8"))
        if len(before) != len(results):
            raise typer.BadParameter(f"基线有 {len(before)} 帧，这次有 {len(results)} 帧，不是同一组帧。")
        changes = replay_changes(before, results)
        console.print(f"和基线相比有 {len(changes)} 帧不同：")
        for i, a, b in changes[:30]:
            console.print(f"  {paths[i].name}  {a['speaker']}「{a['line'][:40]}」→ {b['speaker']}「{b['line'][:40]}」")
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
        console.print(f"已保存：{out}")


def _replay_pipeline(paths, load, hold, baseline, out):
    import difflib
    from functools import lru_cache

    from astral_agents.capture_service import replay_session

    before = json.loads(baseline.read_text(encoding="utf-8")) if baseline else None
    if before is not None and not all(isinstance(line, str) for line in before):
        raise typer.BadParameter(f"{baseline} 是逐帧回放的基线；--pipeline 要用上一次 --pipeline --out 保存的文件。")
    frame_at = lru_cache(maxsize=2)(lambda i: load(paths[i]))
    stamps = [re.fullmatch(r"\d+-(\d+(?:\.\d+)?)", p.stem) for p in paths]
    if all(stamps):
        times = [float(m[1]) - float(stamps[0][1]) for m in stamps]
        console.print(f"按录制时的节奏回放 {len(paths)} 帧，约 {times[-1]:.0f} 秒……")
    else:
        times = [i * hold for i in range(len(paths))]
        console.print(f"按每帧 {hold} 秒回放 {len(paths)} 帧，约 {times[-1]:.0f} 秒……")
    lines, status, peak = replay_session(times, frame_at)
    console.print(f"存下 {len(lines)} 句；OCR {status['reads']} 次，识别队列最长 {peak} 帧，状态 {status['state']}"
                  + (f"（{status['error']}）" if status["error"] else "") + "。")
    if before is not None:
        diff = [d for d in difflib.unified_diff(before, lines, "基线", "这次", n=0, lineterm="")
                if not d.startswith("@@")]
        console.print("和基线相同。" if not diff else "和基线不同：")
        for row in diff[2:42]:
            console.print("  " + row.replace("\n", " | "))
    else:
        for line in lines:
            console.print("  " + line.replace("\n", " | "))
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(lines, ensure_ascii=False, indent=1), encoding="utf-8")
        console.print(f"已保存：{out}")


@app.command("lore")
def lore_command(
    name: Annotated[str | None, typer.Argument(help="人物、地点、术语的名字、别名或 id；不填则检查整个设定库。")] = None,
    progress: Annotated[str, typer.Option(help="只显示玩到这里时已知的内容：开拓任务的章节名（如「再见，匹诺康尼」）或版本号（如 2.3）。")] = "",
    sillytavern: Annotated[Path | None, typer.Option("--sillytavern", help="导出 SillyTavern 世界书 JSON 到这个路径（按 --progress 防剧透）。")] = None,
    card: Annotated[str | None, typer.Option("--card", help="配合 --sillytavern：改为导出这个人物的角色卡（内嵌世界书）。")] = None,
) -> None:
    """查询或检查星铁设定库（人物、星神、命途、组织、地点、术语、主线篇章）。"""
    from astral_agents.lore import TYPE_LABELS, default_lore, latest

    lore = default_lore()
    if progress and not re.match(r"^\d+\.\d+$", progress):
        chapter = lore.chapter(progress)
        if chapter is None:
            console.print(f"[red]--progress 要写开拓任务的章节名（如「再见，匹诺康尼」）或版本号（如 2.3），收到的是 {progress!r}。[/red]")
            raise typer.Exit(1)
        progress = chapter.since
    if card and sillytavern is None:
        raise typer.BadParameter("--card 要和 --sillytavern 路径一起用。")
    if sillytavern is not None:
        from astral_agents.sillytavern import character_card, world_info

        at = progress or latest(lore.versions())
        try:
            data = character_card(lore, card, at) if card else world_info(lore, at)
        except ValueError as error:
            raise typer.BadParameter(str(error)) from error
        sillytavern.parent.mkdir(parents=True, exist_ok=True)
        sillytavern.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        what = f"角色卡「{card}」" if card else f"世界书（{len(data['entries'])} 条）"
        console.print(f"已导出 SillyTavern {what}，进度 {at}" + ("" if progress else "（未指定，用设定库最新版本）")
                      + f"：{sillytavern}")
        return
    if name is None:
        problems = lore.validate()
        for problem in problems:
            console.print(f"[red]✗[/red] {problem}")
        counts = {}
        for entity in lore.entities.values():
            label = TYPE_LABELS.get(entity.type, entity.type)
            counts[label] = counts.get(label, 0) + 1
        console.print(f"设定库 {len(lore)} 条：" + "，".join(f"{k} {v}" for k, v in counts.items())
                      + f"；覆盖到 {latest(lore.versions())} 版本。")
        if problems:
            raise typer.Exit(1)
        console.print("[green]✓[/green] 没有发现问题。")
        return
    entity = lore.find(name)
    if entity is None:
        hits = [e.name for e in lore.entities.values() if name in e.name or any(name in a for a in e.aliases)]
        raise typer.BadParameter("没有找到。" + (f"相近的有：{'、'.join(hits[:10])}" if hits else ""))
    at = progress or latest(lore.versions())
    if not entity.known(at):
        console.print(f"{entity.name} 在 {entity.since} 版本才出场，{at} 版本时还不知道。")
        return
    note = lore.note(entity, at, voice=True)
    console.print(f"[bold]{entity.name}[/bold]（{note['kind']}，{entity.since} 起）{' · ' + entity.en if entity.en else ''}")
    console.print(note["note"])
    if note.get("voice"):
        console.print(f"说话方式：{note['voice']}")
    console.print("出处：" + "  ".join(entity.sources), style="dim")


@app.command()
def bridge(
    database: CompanionDatabaseOption = COMPANION_DB_DEFAULT,
    port: Annotated[int, typer.Option(min=1024, max=65535)] = 8502,
) -> None:
    """启动有令牌认证的本地剧情接入 API。"""
    import uvicorn

    from astral_agents.bridge_api import create_app

    uvicorn.run(create_app(database), host="127.0.0.1", port=port)


@app.command()
def overlay(
    database: CompanionDatabaseOption = COMPANION_DB_DEFAULT,
    hotkey: Annotated[str, typer.Option(help="展开 / 收起面板的全局快捷键。")] = "Ctrl+Shift+X",
    read_hotkey: Annotated[str, typer.Option(help="读一下画面（字幕以外的文字）并存入剧情的全局快捷键。")] = "Ctrl+Shift+Z",
    capturable: Annotated[bool, typer.Option(
        help="让录屏软件也能录到悬浮助手。默认对截屏隐藏，这样它盖住字幕也不影响识别。")] = False,
    debug: Annotated[bool, typer.Option(help="打开 WebView 开发者工具。")] = False,
    with_game: Annotated[bool, typer.Option(
        "--with-game", help="随游戏退出：游戏关掉 30 秒后、面板收起时自己关闭（托盘在游戏启动时这样打开它）。")] = False,
) -> None:
    """启动游戏悬浮助手：屏幕边上的小贴纸 + 对话面板，不用切屏和人物对话（Windows）。"""
    import importlib.util

    if importlib.util.find_spec("webview") is None:
        raise typer.BadParameter('缺少悬浮窗依赖，请先安装：pip install -e ".[overlay,capture,llm]"')
    from astral_agents.overlay import launch, parse_hotkey

    for value, hint in ((hotkey, "--hotkey"), (read_hotkey, "--read-hotkey")):
        try:
            parse_hotkey(value)
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint=hint) from exc
    launch(database, hotkey=hotkey, read_hotkey=read_hotkey, capturable=capturable, debug=debug,
           with_game=with_game)


@app.command()
def tray(
    open_now: Annotated[bool, typer.Option("--open", help="同时打开悬浮助手（桌面快捷方式就是这样启动的）。")] = False,
) -> None:
    """在任务栏通知区域待命：游戏一启动就打开悬浮助手（Windows）。已经在待命时只打开悬浮助手。"""
    import importlib.util

    if importlib.util.find_spec("pystray") is None:
        raise typer.BadParameter('缺少托盘依赖，请先安装：pip install -e ".[overlay,capture,llm]"')
    from astral_agents.tray import main as run_tray

    run_tray(open_now=open_now)


@app.command()
def ui(
    database: DatabaseOption = SIMULATION_DB_DEFAULT,
    companion_database: Annotated[
        Path,
        typer.Option(envvar="ASTRAL_COMPANION_DATABASE", help="伴游 SQLite 数据库。"),
    ] = COMPANION_DB_DEFAULT,
    port: Annotated[int, typer.Option(min=1024, max=65535)] = 8501,
    background: Annotated[bool, typer.Option(
        help="在后台启动（不留终端窗口）并打开浏览器；已经在运行就只打开页面。")] = False,
) -> None:
    """启动星铁如果说工作台（仅监听本机）。"""
    if background:
        from astral_agents.overlay import start_studio

        start_studio(companion_database, port)
        return
    app_path = Path(__file__).resolve().parents[2] / "app" / "streamlit_app.py"
    env = os.environ.copy()
    env["ASTRAL_DATABASE"] = str(database.resolve())
    env["ASTRAL_COMPANION_DATABASE"] = str(companion_database.resolve())
    # Screen capture can be started from the page, so never listen on LAN interfaces.
    raise typer.Exit(
        subprocess.call(
            [sys.executable, "-m", "streamlit", "run", str(app_path),
             "--server.address", "127.0.0.1", "--server.port", str(port)],
            env=env,
        )
    )


def main() -> None:
    """Console-script entry: fix the output encoding before Click prints anything, even --help.

    Started without a console (``pythonw``, as the desktop shortcut does) there is nowhere
    to print: output goes to ``runs/whatifstarrail.log`` and a failure shows a message box.
    """
    log = _log_without_console() if sys.stderr is None else None
    _ensure_unicode_output()
    try:
        app()
    except SystemExit as done:
        if log and done.code not in (0, None):
            _alert(log)
        raise
    except Exception:
        if not log:
            raise
        import traceback

        traceback.print_exc()
        _alert(log)
        raise SystemExit(1) from None


def _log_name(argv) -> str:
    """One log per command: the tray, the assistant it starts and a second ``tray --open``
    run at the same time, and must not cut each other's log short."""
    command = next((arg for arg in argv[1:] if not arg.startswith("-")), "")
    safe = re.sub(r"[^A-Za-z0-9_-]", "", command)[:32]
    return "whatifstarrail.log" if safe in ("", "overlay") else f"whatifstarrail-{safe}.log"


def _log_without_console() -> Path:
    import time

    from astral_agents.env import PROJECT_ROOT

    path = PROJECT_ROOT / "runs" / _log_name(sys.argv)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        if path.stat().st_size > 1_000_000:  # keep one older log, not an endless one
            path.replace(path.with_suffix(".old.log"))
    except OSError:
        pass  # missing, or still open in another process
    sys.stdout = sys.stderr = open(path, "a", encoding="utf-8", buffering=1)  # noqa: SIM115 - for the process
    print(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} {' '.join(sys.argv[1:])}")
    return path


def _alert(log: Path) -> None:
    """The last lines of the log in a message box: the player sees why it did not start."""
    sys.stderr.flush()
    lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    text = "\n".join(lines[-12:]) or "启动失败"
    if sys.platform == "win32":
        import ctypes

        ctypes.windll.user32.MessageBoxW(None, f"{text}\n\n完整记录：{log}", "星铁如果说", 0x10)


if __name__ == "__main__":
    main()
