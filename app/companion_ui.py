from __future__ import annotations

import atexit
import base64
import difflib
import html
import importlib.util
import io
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import streamlit as st
from pydantic import ValidationError

from astral_agents import __version__, model_setup
from astral_agents.capture_service import CaptureService
from astral_agents.companion import (
    StoryStore,
    check_connection,
    clean_reply,
    configured_model,
    configured_protocol,
    describe_error,
    format_premise,
    model_ready,
    seed_default_cards,
    split_cast,
    split_title,
    stream_generate,
    tidy,
)
from astral_agents.companion_models import CaptureProfile, CharacterCard, NodeDraft, StoryArchive
from astral_agents.lore import RELATION_NAMES, TYPE_LABELS, branch_progress, default_lore, path_of
from astral_agents.overlay import ART, AVATARS, UI_DIR
from astral_agents.screen_owner import covering_program, friendly_name
from astral_agents.sillytavern import character_card, world_info
from astral_agents.subtitles import screen

ROOT = Path(__file__).resolve().parents[1]
MAX_ARCHIVE = 8 * 1024 * 1024
KINDS = {"manual": "自定义开局", "capture": "剧情实况", "fork": "改写分支", "continuation": "自然续演"}
KIND_ICONS = {"manual": "✦", "capture": "◉", "fork": "⑂", "continuation": "➝"}
KIND_COLORS = {"manual": "#ffad14", "capture": "#00b4ef", "fork": "#ff3d8b", "continuation": "#7b5cff"}
# A colour of their own for each person's card (by name, not by Path: Paths are shown only by glyph).
TINTS = ("#ffad14", "#ff3d8b", "#7b5cff", "#00b4ef", "#5cc72c", "#ff7a3d")
STATES = {"stopped": "未运行", "starting": "初始化中", "running": "正在采集", "waiting": "等待游戏窗口",
          "paused": "等待游戏画面", "stopping": "正在收尾", "error": "需要处理"}
STATE_TONES = {"stopped": "idle", "starting": "busy", "running": "live", "waiting": "busy", "paused": "busy",
               "stopping": "busy", "error": "error"}
PREVIEW_WAIT = 5
PORTRAITS = {"三月七": "march-7th", "丹恒": "dan-heng", "姬子": "himeko", "瓦尔特": "welt"}
STARTERS = [
    ("列车启程前", "三月七，丹恒", "【原创开局】星穹列车即将启程。三月七想留下核实一条求助消息，丹恒提醒大家时间有限。玩家站在车门前，还没有作出选择。"),
    ("一封没有寄出的信", "姬子，瓦尔特", "【原创开局】观景车厢里出现了一封没有署名的信。姬子认为应该寻找写信的人，瓦尔特担心贸然调查会伤害对方。信的内容尚未公开。"),
    ("信号另一端的你", "三月七", "【原创开局】三月七的相机突然收到一段来自屏幕外的文字。她发现玩家能听见她，但不知道玩家是谁，也不知道这份联系会持续多久。"),
]
PROMPTS = [("此刻的担忧", "你现在最担心什么？"),
           ("如果我请你留下", "如果我请求你留下，你会怎么选择？"),
           ("屏幕外的我", "你知道我是从屏幕外和你说话的吗？")]
WHATIF_HINTS = ["列车提前十分钟关门", "求助消息其实是写给玩家的", "丹恒决定一起留下"]
PRESETS = {"主屏底部字幕": .70, "主屏中央对话": .42}
# An illustration drawn for each opening (app/assets/art, credits in app/assets/README.md).
STARTER_ART = {"列车启程前": "departure", "一封没有寄出的信": "letter", "信号另一端的你": "signal"}
ART_DIR = ROOT / "app/assets/art"
CONSOLE, STORY, CHAT, CARDS, SETTINGS = VIEWS = (
    "◉ 伴游控制台", "⑂ 故事档案", "✧ 跨屏对话", "◇ 角色档案", "⚙ 连接与设置")
MAP_LIMIT = 40


# ---------------------------------------------------------------- resources

def media(path: str, max_side: int = 640, quality: int = 82):
    """Downscaled WebP data URI: the originals are far too heavy to inline."""
    return _media(path, Path(path).stat().st_mtime, max_side, quality)  # a replaced file is read again


@st.cache_data(show_spinner=False, max_entries=64)
def _media(path: str, mtime: float, max_side: int, quality: int):
    from PIL import Image

    with Image.open(path) as image:
        image.thumbnail((max_side, max_side))
        buffer = io.BytesIO()
        image.save(buffer, "WEBP", quality=quality, method=6)
    return "data:image/webp;base64," + base64.b64encode(buffer.getvalue()).decode()


@st.cache_data(show_spinner=False)
def stylesheet(mtime: float):
    """The studio's CSS, plus the page backdrop: frosted glass needs colour behind it to frost."""
    return (ROOT / "app/companion.css").read_text(encoding="utf-8") + (
        f'.stApp {{--wf-backdrop:url("{_backdrop(str(ART_DIR / "keyart.webp"))}")}}')


@st.cache_data(show_spinner=False)
def _backdrop(path: str):
    """The key art blurred into light, small: blurring it in CSS would take a layer of its own."""
    from PIL import Image, ImageEnhance, ImageFilter

    with Image.open(path) as image:
        image = image.convert("RGB")
        image.thumbnail((480, 480))
    # The art is mostly night blue: lift it towards white and push the colour, so what shows
    # through the glass is pastel light rather than grey.
    image = image.filter(ImageFilter.GaussianBlur(16))
    image = Image.blend(image, Image.new("RGB", image.size, (255, 255, 255)), .42)
    image = ImageEnhance.Color(ImageEnhance.Brightness(image).enhance(1.12)).enhance(1.9)
    buffer = io.BytesIO()
    image.save(buffer, "WEBP", quality=72)
    return "data:image/webp;base64," + base64.b64encode(buffer.getvalue()).decode()


@st.cache_resource(show_spinner=False)
def story_store(database: str):
    store = StoryStore(Path(database))
    seed_default_cards(store)
    return store


@st.cache_resource(show_spinner=False)
def capture_service(database: str):
    service = CaptureService(Path(database))
    atexit.register(service.close)
    return service


def portrait_path(name):
    slug = PORTRAITS.get(name)
    path = ROOT / "app/assets/characters" / f"{slug}.webp" if slug else None
    return path if path and path.exists() else None


def avatar_path(name):
    """The official avatar the overlay shows for anyone in the lore (no full portrait needed)."""
    path = AVATARS / f"{path_of(default_lore(), name, '1.0')[0]}.webp"
    return path if path.exists() else None


def form_chip(lore, form):
    """Another form of a person: its own face, its path and the version it came in."""
    face = avatar_path(form.name)
    img = f'<img src="{media(str(face), 64)}" alt="">' if face else ""
    walks = f"{lore.entities[form.path].name} · " if form.path else ""
    return f"<span>{img}<b>{esc(form.name)}</b>{esc(walks)}{form.since}</span>"


def splash_path(name):
    """The official splash art the overlay shows for anyone in the lore, else a bundled portrait."""
    path = ART / f"{path_of(default_lore(), name, '1.0')[0]}.webp"
    return path if path.exists() else portrait_path(name)


def tint(name):
    return TINTS[sum(map(ord, name)) % len(TINTS)]


def picture(name, side):
    """Splash art bleeding off the card's right edge if there is one; otherwise the round
    avatar (if any) with the first character drawn large behind the text."""
    splash = splash_path(name)
    if splash:
        return f'<img class="splash" src="{media(str(splash), side)}" alt="{esc(name)}">'
    avatar = avatar_path(name)
    face = f'<img class="face" src="{media(str(avatar), 128)}" alt="{esc(name)}">' if avatar else ""
    return f'<div class="initial">{esc(name[:1])}</div>{face}'


def voice_path(name):
    slug = PORTRAITS.get(name)
    path = ROOT / "app/assets/voices" / f"{slug}.mp3" if slug else None
    return path if path and path.exists() else None


# ------------------------------------------------------------------ helpers

def esc(value):
    return html.escape(str(value))


def _dot_escape(value):
    """Escape a string for a double-quoted Graphviz DOT attribute."""
    return (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "")
    )


def jump(node_id, view=None):
    st.session_state.pending_story = node_id
    if view:
        st.session_state.pending_view = view
    st.rerun()


def node_label(node):
    return f"{KIND_ICONS[node['kind']]} {node['title']}"


def tags(*items):
    return "".join(f'<span class="tag">{esc(i)}</span>' for i in items if i)


def local_time(value, fmt="%Y-%m-%d %H:%M"):
    """Times are stored in UTC; players read their own clock."""
    return datetime.fromisoformat(value).astimezone().strftime(fmt) if value else ""


def scene(node, *, depth=None):
    meta = tags(KINDS[node["kind"]], "在场 · " + node["cast"],
                f"第 {depth} 幕" if depth else "", local_time(node["created"]))
    st.markdown(f'<div class="scene-paper kind-{node["kind"]}"><div class="scene-title">{esc(node["title"])}</div>'
                f'<div class="prose">{paragraphs(node["content"])}</div><div class="tags">{meta}</div></div>',
                unsafe_allow_html=True)


def paragraphs(text):
    """Escaped story text as <p> blocks; blank lines between paragraphs collapse."""
    return "".join(f"<p>{esc(line.strip())}</p>" for line in str(text).splitlines() if line.strip())


def prose(text, target=st, mine=False, earlier=False):
    """Plain story text: escaped (never Markdown/HTML), one <p> per paragraph. ``mine`` marks
    the player's own words (the yellow bubble)."""
    classes = "chat-prose" + (" mine" if mine else "") + (" earlier" if earlier else "")
    target.markdown(f'<div class="{classes}">{paragraphs(text)}</div>',
                    unsafe_allow_html=True)


def section(kicker, title, note=""):
    """A section title. ``kicker`` is no longer shown: the English small-caps labels above
    titles said nothing the title did not."""
    st.markdown(f'<div class="section-head"><div class="section-title">{esc(title)}</div></div>'
                + (f'<p class="section-note">{esc(note)}</p>' if note else ""), unsafe_allow_html=True)


def write_stream(chunks, waiting):
    """Stream model text into the page and return the raw text.

    Reasoning models think silently before the first token, so a spinner covers
    that gap; single newlines become Markdown hard breaks to keep the prose shape.
    """
    parts = []
    iterator = iter(chunks)
    with st.spinner(waiting):
        first = next(iterator, "")

    def relay():
        for chunk in ([first] if first else []):
            parts.append(chunk)
            yield chunk.replace("\n", "  \n")
        for chunk in iterator:
            parts.append(chunk)
            yield chunk.replace("\n", "  \n")

    st.write_stream(relay())
    text = clean_reply("".join(parts))
    if not text:
        raise ValueError("模型未返回正文，请重试。")
    return text


def find_root(store, title, content):
    for node in store.nodes():
        if node["parent"] is None and node["title"] == title and node["content"] == content:
            return node["id"]
    return None


# ------------------------------------------------------------------- layout

def render(database: Path):
    database = Path(database).resolve()
    store = story_store(str(database))
    service = capture_service(str(database))
    if "pending_story" in st.session_state:
        st.session_state.story_selected = st.session_state.pop("pending_story")
    if "pending_view" in st.session_state:
        st.session_state.wf_view = st.session_state.pop("pending_view")
    if "pending_live" in st.session_state:
        st.session_state.use_live = st.session_state.pop("pending_live")
    css = ROOT / "app/companion.css"
    st.markdown("<style>" + stylesheet(css.stat().st_mtime) + "</style>", unsafe_allow_html=True)
    nodes = store.nodes()
    by_id = {n["id"]: n for n in nodes}
    live, node = sidebar(store, nodes, by_id)
    # The full key art greets a first visit; once there is a story to work on, it steps back to a strip.
    hero(slim=bool(nodes) or st.session_state.get("wf_view", CONSOLE) != CONSOLE)
    ready = model_ready(store)
    # Poll only while the capture thread runs; an idle page should not rerun every 2 s.
    # Another process (the overlay) capturing into this database also changes what the page shows.
    refresh = 2 if service.running or service.remote_owner() else None
    st.fragment(workbench_metrics, run_every=refresh)(store, service, live, ready)
    view = navigation()
    if view == CONSOLE:
        capture_console(store, service, node, refresh)
    elif view == STORY:
        story_library(store, nodes, by_id, node, live)
    elif view == CHAT:
        character_chat(store, node, live)
    elif view == CARDS:
        character_editor(store)
        lore_atlas(store, node)
    else:
        connections(store, ready)


def navigation():
    """Controlled navigation: only the open view renders, and buttons can switch views."""
    if st.session_state.get("wf_view") not in VIEWS:
        st.session_state.wf_view = CONSOLE
    # A keyed radio (styled as the tab bar) rather than st.tabs: st.tabs renders every
    # tab on every rerun and cannot be switched from code on Streamlit < 1.55.
    return st.radio("工作区", VIEWS, key="wf_view", horizontal=True, label_visibility="collapsed",
                    format_func=lambda view: view.split(" ", 1)[-1])  # the glyphs stay in the values only


def sidebar(store, nodes, by_id):
    with st.sidebar:
        ready = model_ready(store)
        live = st.toggle("用 AI 模型生成", value=ready, key="use_live",
                         help="开启后把当前分支文本发送给已配置的模型；API 密钥只从本地环境或 .env 读取。")
        if live and not ready:
            st.warning("还没接上 AI 模型，先到「连接与设置」里接一个。", icon="⚠️")
        st.markdown('<div class="side-label">当前故事</div>', unsafe_allow_html=True)
        node = None
        if nodes:
            ids = list(reversed(by_id))  # newest first
            if st.session_state.get("story_selected") not in by_id:
                st.session_state.story_selected = ids[0]
            selected = st.selectbox("选择时间节点", ids, key="story_selected",
                                    format_func=lambda i: node_label(by_id[i]))
            node = by_id[selected]
            depth = 0
            cursor = node
            while cursor:
                depth += 1
                cursor = by_id.get(cursor["parent"])
            st.markdown(f'<div class="side-node">{esc(KINDS[node["kind"]])} · 第 {depth} 幕<br>'
                        f'在场：{esc(node["cast"])}</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="side-node">尚未建立故事。<br>先选一个开局，或接入游戏字幕。</div>',
                        unsafe_allow_html=True)
        if st.button("↻ 刷新故事库", width="stretch"):
            st.rerun()
        st.markdown('<div class="side-links"><a href="https://github.com/JaspinXu/WhatIfStarRail/blob/main/docs/companion.zh-CN.md" target="_blank">使用指南</a>'
                    '<a href="https://github.com/JaspinXu/WhatIfStarRail" target="_blank">项目主页</a></div>'
                    '<div class="side-foot">本地工作台 · v' + __version__ + '<br>角色心境与改写内容为同人推演。</div>',
                    unsafe_allow_html=True)
    return live, node


def hero(slim=False):
    art = media(str(ART_DIR / "keyart.webp"), 1920, 80)
    logo = media(str(ROOT / "app/assets/ui/logo.webp"), 960, 90)
    st.markdown(f'<div class="wf-hero{" slim" if slim else ""}" style="background-image:url(\'{art}\')">'
                f'<img class="hero-logo" src="{logo}" alt="星铁如果说 WhatIfStarRail">'
                '<p class="hero-line">如果你能在那一刻开口，故事会不会不一样？</p>'
                '<p class="hero-note">《崩坏：星穹铁道》非官方同人伴游 · 只在本机运行</p></div>',
                unsafe_allow_html=True)


def workbench_metrics(store, service, live, ready):
    stats = store.stats()
    status = service.status()
    engine = "live" if live and ready else ("error" if live else "idle")
    elsewhere = "" if service.running else service.remote_owner()
    metrics = [  # label, value, hint, state, glyph, colour
        ("字幕采集", f"{elsewhere}正在记录" if elsewhere else STATES[status["state"]], f"已保存 {status['saved']} 条",
         "live" if elsewhere else STATE_TONES[status["state"]], "◉", "var(--wf-cyan)"),
        ("故事档案", str(stats["nodes"]), f"{stats['forks']} 条改写分支 · {stats['chats']} 轮对话", "idle", "⑂",
         "var(--wf-gold)"),
        ("角色档案", str(stats["cards"]), "身份、语气与知识边界", "idle", "◇", "var(--wf-pink)"),
        ("AI 模型", "在线生成" if live else "离线预演", configured_model(store) or "还没接上 · 见连接与设置",
         engine, "✦", "var(--wf-violet)"),
    ]
    cells = "".join(
        f'<div class="{state}" style="--tone:{colour}"><div class="icon">{glyph}</div><div style="min-width:0">'
        f'<div class="label">{esc(label)}</div><div class="value">{esc(value)}</div>'
        f'<div class="hint">{esc(hint)}</div></div></div>'
        for label, value, hint, state, glyph, colour in metrics)
    st.markdown(f'<div class="status-grid">{cells}</div>', unsafe_allow_html=True)


# ------------------------------------------------------------ capture tab

def capture_console(store, service, node, refresh):
    left, right = st.columns([1.65, 1], gap="large")
    with left:
        section("LIVE / 现场记录", "剧情正在发生")
        if node or refresh or service.status()["error"]:  # counters of a recorder nobody has started say nothing
            st.fragment(capture_status, run_every=refresh)(service, store)
        if node:
            scene(node)
            a, b = st.columns(2)
            if a.button("✧ 和 TA 聊聊这一刻", width="stretch", key="console_chat"):
                jump(node["id"], CHAT)
            if b.button("⑂ 改写这一刻", width="stretch", key="console_fork"):
                jump(node["id"], STORY)
        else:
            guide(store,
                  elio="剧本还是空白的。挑下面一段开局，马上就能聊；打开游戏和悬浮助手，字幕会自动记下来；想自己写，在「从零创建」里。",
                  march="还没有剧情呢！挑下面一段开局，马上就能聊；想边玩边记，打开游戏和悬浮助手就会自动记下字幕。自己写一段也行，在「从零创建」里。")
    with right:
        section("SETUP / 接入", "接上游戏，或自己写")
        capture_settings(store, service)
        create_node(store)
    starters(store)


def guide(store, elio, march):
    """The figure the player picked for the overlay, saying what comes next on an empty page."""
    if store.setting("overlay_figure") == "march":
        who, picture, says = "三月七", ART_DIR / "sticker-march-7th.webp", march
    else:
        who, picture, says = "艾利欧", UI_DIR / "elio.webp", elio
    st.markdown(f'<div class="guide"><img src="{media(str(picture), 320, 88)}" alt=""><div class="bubble"><b>{who}</b>'
                f'<p>{says}</p></div></div>', unsafe_allow_html=True)


def starters(store):
    """The three openings: one click from an empty page to a conversation."""
    section("QUICK START / 改变从这里开始", "选一段未写完的故事")
    for column, (index, (title, cast, content)) in zip(st.columns(3, gap="medium"), enumerate(STARTERS), strict=True):
        body = content.replace("【原创开局】", "")
        art = media(str(ART_DIR / f"starter-{STARTER_ART[title]}.webp"), 900, 80)
        faces = "".join(f'<img src="{media(str(path), 96, 85)}" alt="{esc(name)}" title="{esc(name)}">'
                        for name in split_cast(cast) if (path := avatar_path(name)))
        with column, st.container(key=f"starter_{index}"):
            st.markdown(f'<div class="starter"><div class="art" style="background-image:url(\'{art}\')">'
                        f'<span class="faces">{faces}</span></div><div class="text"><b>{esc(title)}</b>'
                        f'<p>{esc(body)}</p></div></div>', unsafe_allow_html=True)
            if st.button("进入这段故事", key="begin_" + title, width="stretch"):
                # Re-entering a starter reopens it instead of piling up duplicate roots.
                jump(find_root(store, title, content) or store.add(title, content, cast), CHAT)


def create_node(store):
    with st.expander("✎ 从零创建"), st.form("new_node"):
        title = st.text_input("节点标题", placeholder="给这个瞬间取个名字", key="new_title")
        cast = st.text_input("在场人物（用逗号分隔）", value="三月七，丹恒", key="new_cast")
        content = st.text_area("当前剧情 / 自定义开局", height=150, key="new_content",
                               placeholder="写下正在发生的事情、地点、已知事实与矛盾……")
        if st.form_submit_button("建立剧情节点", type="primary", width="stretch"):
            try:
                node_id = store.add(title, content, cast)
            except ValueError:
                st.error("请填写剧情和在场人物，剧情最多 24000 字。")
            else:
                jump(node_id, STORY)


def capture_settings(store, service):
    with st.expander("⚙ 字幕区域与后台采集", expanded=False):
        saved = CaptureProfile.model_validate(store.setting("capture_profile", {}))
        st.caption("开始后一直采集，关掉网页也不停，直到你点停止。字幕被别的窗口挡住时自动暂停，切回游戏就继续。"
                   "说话的人会自动加入在场人物。")
        auto = st.toggle("自动找到游戏里的字幕（推荐）", value=saved.auto, key="capture_auto",
                         help="按游戏窗口的位置和大小算出对话字幕在哪，全屏、无边框、窗口化都可以；"
                              "窗口移动或改分辨率时自动跟上。关掉后可以选预设或填屏幕坐标。")
        if auto != saved.auto:
            saved = saved.model_copy(update={"auto": auto})
            store.save_setting("capture_profile", saved.model_dump())
        region = saved.region()
        if auto:
            status = service.status()
            if service.running and status.get("region"):
                found, window = status["region"], None
            else:
                now = time.monotonic()
                probe_key = (str(store.path), saved.game_process)
                cached = st.session_state.get("_where_cache")
                if cached and cached[0] == probe_key and now - cached[1] < 10.0 and auto == saved.auto:
                    found, window = cached[2]
                else:
                    found, window = service.where(saved)
                    st.session_state._where_cache = (probe_key, now, (found, window))
            if window:
                st.caption(f"已找到游戏窗口（{window['width']}×{window['height']}），字幕区域从 ({found['left']}, {found['top']}) 起 "
                           f"{found['width']}×{found['height']}。")
            elif found:
                st.caption(f"正在跟随游戏窗口，字幕区域从 ({found['left']}, {found['top']}) 起 "
                           f"{found['width']}×{found['height']}。")
            else:
                st.caption("还没找到游戏窗口：打开《崩坏：星穹铁道》后会自动定位，不用框选。")
            preset = None
        else:
            preset = st.selectbox("字幕区域预设", ["已保存 / 自定义", *PRESETS])
        if preset in PRESETS:
            try:
                with screen() as shooter:
                    monitor = shooter.monitors[1]
                region = {"left": monitor["left"] + int(monitor["width"] * .12),
                          "top": monitor["top"] + int(monitor["height"] * PRESETS[preset]),
                          "width": int(monitor["width"] * .76), "height": int(monitor["height"] * .24)}
            except Exception:
                st.warning("未找到屏幕或未安装采集依赖，请使用自定义坐标。")
        with st.form("capture_settings"):
            if auto:
                coords = region  # kept for when the player frames by hand again
            else:
                cols = st.columns(4)
                coords = {key: col.number_input(label, value=value, step=10)
                          for col, (key, value), label in zip(cols, region.items(), ["左 X", "上 Y", "宽", "高"],
                                                              strict=True)}
            a, b = st.columns([3, 2])
            cast = a.text_input("默认在场人物", value=saved.cast)
            game = b.text_input("游戏进程", value=saved.game_process,
                                help="只在字幕区域显示的是这个程序时识别；切到浏览器等其他窗口会自动暂停，"
                                     "不会把网页文字当成台词。多个用逗号分隔，留空则不检查（云游戏、模拟器等）。")
            a, b = st.columns(2)
            interval = a.slider("画面检测间隔（秒）", .25, 2.0, float(min(max(saved.interval, .25), 2.0)), .25,
                                help="隔多久看一次字幕。0.25 秒连快速点击也跟得上，调大会漏掉一闪而过的短句。")
            confidence = b.slider("最低识别置信度", .1, 1.0, saved.confidence, .05)
            choices = st.checkbox("采集对话选项", value=saved.choices,
                                  help="对话里出现选项时，记下你选的那一句（开拓者说的话），没选的留作「如果」的提示。"
                                       "按选项框的高亮判断选了哪一项，没有高亮时看鼠标位置；只读取，不操作游戏。")
            if st.form_submit_button("保存采集配置", width="stretch"):
                try:
                    profile = CaptureProfile(**coords, interval=interval, confidence=confidence,
                                             cast=cast, game_process=game, choices=choices, auto=auto)
                except ValueError:
                    st.error("请检查区域尺寸、坐标和在场人物。")
                else:
                    store.save_setting("capture_profile", profile.model_dump())
                    st.success("配置已保存，下一次启动采集时生效。")
        running = service.running
        elsewhere = "" if running else service.remote_owner()
        if elsewhere:
            st.info(f"「{elsewhere}」正在记录这个故事库，新台词会自动出现在故事档案里。"
                    "同一时间只能有一个采集器，要在这里采集请先在那边停止。")
        new_timeline = st.checkbox("另起一段剧情", disabled=running or bool(elsewhere),
                                   help="切换任务或章节时勾选，新的字幕不会接在旧剧情后面。")
        a, b, c = st.columns(3)
        if a.button("▶ 开始采集", type="primary", width="stretch", disabled=running or bool(elsewhere)):
            try:
                service.start(CaptureProfile.model_validate(store.setting("capture_profile", {})),
                              new_timeline=new_timeline)
            except ValueError as exc:
                st.error(describe_error(exc))
            else:
                st.rerun()
        if b.button("■ 停止采集", width="stretch", disabled=not running):
            service.stop()
            st.rerun()
        if c.button("◎ 预览区域", width="stretch"):
            try:
                from PIL import Image
                profile = CaptureProfile.model_validate(store.setting("capture_profile", {}))
                region, _ = service.where(profile)
                blocker = wait_for_game(profile, region) if region else None
                if not region:
                    st.warning("没找到游戏窗口：先打开《崩坏：星穹铁道》（不要最小化）再预览。")
                elif blocker:
                    st.warning(f"字幕区域现在显示的是「{friendly_name(blocker)}」，不是游戏。单屏时点「预览区域」后 "
                               f"{PREVIEW_WAIT} 秒内切回游戏，游戏画面一出现就会自动截取。")
                else:
                    with screen() as shooter:
                        shot = shooter.grab(region)
                    st.image(Image.frombytes("RGB", shot.size, shot.rgb),
                             caption="自动找到的字幕区域" if profile.auto else "已保存的字幕区域")
            except Exception:
                st.error("截不到这块区域：检查屏幕坐标；缺少组件的话，重新运行一次安装命令就能补上。")


def wait_for_game(profile, region, seconds=PREVIEW_WAIT):
    """Single screen: the browser covers the game when the button is clicked, so give the
    player a few seconds to switch back and grab the moment the game shows."""
    games = profile.game_processes()
    deadline = time.monotonic() + seconds
    blocker = covering_program(region, games)
    if blocker:
        with st.spinner(f"等待游戏画面…请在 {seconds} 秒内切回游戏"):
            while blocker and time.monotonic() < deadline:
                time.sleep(.25)
                blocker = covering_program(region, games)
    return blocker


def capture_status(service, store):
    status = service.status()
    tone = STATE_TONES[status["state"]]
    st.markdown(f'<div class="capture-line tone-{tone}"><i></i><b>{STATES[status["state"]]}</b>'
                f'<span>检测 {status["frames"]} 帧</span><span>识别 {status.get("reads", 0)} 次</span>'
                f'<span>保存 {status["saved"]} 条</span>'
                f'<span>OCR {status["latency_ms"]} ms</span></div>', unsafe_allow_html=True)
    if status["error"]:
        st.error(status["error"])
    elif status["state"] == "paused":
        st.info(f"字幕区域现在显示的是「{friendly_name(status['blocker'])}」，不是游戏，已暂停识别；切回游戏后自动继续。")
    elif status["state"] == "waiting":
        st.info("采集已开启，正在等游戏窗口：打开《崩坏：星穹铁道》后自动找到字幕开始记录。")
    if not status["error"] and status["last_text"]:
        st.markdown('<div class="timeline-item"><div class="time">最近识别 · ' +
                    esc(local_time(status["last_seen"], "%Y-%m-%d %H:%M:%S")) + '</div><div class="line">' +
                    esc(status["last_text"][:700]) + '</div></div>', unsafe_allow_html=True)
    last = status["last_node"]
    if last and last != st.session_state.get("story_selected") and st.button("打开最新的一句 →"):
        try:
            store.node(last)
        except KeyError:
            st.warning("该捕捉节点已被删除。")
        else:
            jump(last, CONSOLE)


# -------------------------------------------------------------- story tab

def story_library(store, nodes, by_id, node, live):
    section("ARCHIVE / 故事档案", "找回那个想要改变的瞬间")
    if not node:  # nothing to search yet: say what will be here, and offer a way to begin
        guide(store,
              elio="档案还是空的。你经历过的每一幕、写下的每一个「如果」，都会收在这里。先挑一段开局，或者导入以前的归档。",
              march="这里会放你经历过的每一幕，还有写过的每一个「如果」！现在还是空的，先挑一段开局吧，有以前的归档也能导进来。")
        import_panel(store)
        starters(store)
        return
    search, category = st.columns([3, 1])
    query = search.text_input("搜索剧情、人物或标题", placeholder="输入关键词，例如：三月七、车门、信", key="library_query")
    kind = category.selectbox("来源", ["全部", *KINDS.values()])
    needle = query.strip().casefold()
    found = [n for n in reversed(nodes) if needle in (n["title"] + n["content"] + n["cast"]).casefold()
             and (kind == "全部" or KINDS[n["kind"]] == kind)]
    st.caption(f"找到 {len(found)} 个节点 · 打开一个节点，可以看前情、比较改写或继续故事")
    with st.expander("检索结果", expanded=bool(needle) or kind != "全部"):
        if not found:
            st.caption("没有匹配的节点。")
        for n in found[:40]:
            col, action = st.columns([6, 1], vertical_alignment="center")
            current = " · 当前" if node and n["id"] == node["id"] else ""
            col.markdown(f'<div class="result-row"><b>{esc(node_label(n))}</b>{esc(current)}'
                         f'<span>{esc(KINDS[n["kind"]])} · {esc(n["cast"])} · {esc(n["content"][:60])}</span></div>',
                         unsafe_allow_html=True)
            if action.button("打开", key="open_" + n["id"], width="stretch"):
                jump(n["id"])
        if len(found) > 40:
            st.caption("显示前 40 条，请输入更精确的关键词。")
    branch = store.lineage(node["id"])
    children = store.children(node["id"])
    story_map(nodes, branch)
    left, right = st.columns([1.7, 1], gap="large")
    with left:
        st.markdown('<div class="breadcrumb">' + '<b>›</b>'.join(
            f'<span class="{"on" if a["id"] == node["id"] else ""}">{esc(a["title"][:18])}</span>'
            for a in branch[-6:]) + '</div>', unsafe_allow_html=True)
        scene(node, depth=len(branch))
        continue_panel(store, node, branch, live)
        with st.expander(f"这条故事线的时间轴（{len(branch)} 幕）"):
            for index, ancestor in enumerate(branch, 1):
                st.markdown('<div class="timeline-item"><div class="time">' +
                            esc(f"第 {index} 幕 · {KINDS[ancestor['kind']]} · {local_time(ancestor['created'])}") +
                            '</div><div class="line">' + esc(ancestor["title"]) + '</div></div>', unsafe_allow_html=True)
        if node["parent"]:
            with st.expander("与上一幕比较改写"):
                parent = branch[-2]
                a, b = st.columns(2)
                a.caption("之前 · " + parent["title"])
                prose(parent["content"], a)
                b.caption("现在 · " + node["title"])
                prose(node["content"], b)
                diff = "\n".join(difflib.unified_diff(parent["content"].splitlines(), node["content"].splitlines(),
                                                      fromfile="上一幕", tofile="当前节点", lineterm=""))
                st.code(diff or "（文本相同）", language="diff")
    with right:
        navigation_panel(branch, children)
        whatif_panel(store, node, live)
        correction_form(store, node)
        st.download_button("⭳ 导出当前分支与对话", lambda node_id=node["id"]: store.export(node_id),
                           file_name=f"WhatIfStarRail-{node['id'][:8]}.json", mime="application/json",
                           width="stretch")
        delete_panel(store, node, branch, children)
        import_panel(store)


def story_map(nodes, branch):
    """Graphviz map of the current line: recent ancestors plus every branch leaving them."""
    shown = {a["id"] for a in branch[-10:]}
    for n in nodes:
        if len(shown) >= MAP_LIMIT:
            break
        if n["parent"] in {a["id"] for a in branch[-10:]}:
            shown.add(n["id"])
    if len(shown) < 2:
        return
    on_path = {a["id"] for a in branch}
    current = branch[-1]["id"]

    def label(n):
        title = n["title"] if len(n["title"]) <= 14 else n["title"][:13] + "…"
        return _dot_escape(KIND_ICONS[n["kind"]] + " " + title)

    lines = ['digraph G {', 'bgcolor="transparent"; rankdir=LR; nodesep=0.25; ranksep=0.35;',
             'node [shape=box, style="rounded,filled", fontname="Microsoft YaHei,PingFang SC,sans-serif", '
             'fontsize=11, fontcolor="#474c70", fillcolor="#ffffff", color="#d6d5e6", penwidth=1];',
             'edge [color="#c9c8dc", arrowsize=0.6];']
    for n in nodes:
        if n["id"] not in shown:
            continue
        style = f'color="{KIND_COLORS[n["kind"]]}"'
        if n["id"] in on_path:
            style += ', penwidth=2, fontcolor="#1b1d3a"'
        if n["id"] == current:
            style += ', fillcolor="#1b1d3a", fontcolor="#ffffff"'
        nid = _dot_escape(n["id"])
        lines.append(f'"{nid}" [label="{label(n)}", {style}];')
        if n["parent"] in shown:
            edge = ' [color="#ffad14", penwidth=2]' if n["id"] in on_path else ""
            lines.append(f'"{_dot_escape(n["parent"])}" -> "{nid}"{edge};')
    lines.append("}")
    with st.expander("分支地图 · 金线是当前故事线，深色是此刻", expanded=True):
        st.graphviz_chart("\n".join(lines))


def continue_panel(store, node, branch, live):
    with st.container(border=True, key="box_continue"):
        st.markdown("**让故事继续**" + ("" if live else " <span class='muted'>· 离线预演</span>"),
                    unsafe_allow_html=True)
        direction = st.text_input("续演方向（可选）", placeholder="例如：让丹恒先妥协，但提出一个条件",
                                  key="direction")
        if st.button("续写下一幕", type="primary", width="stretch"):
            try:
                text = write_stream(stream_generate(store, node["id"], direction.strip() or "自然演进下一轮。",
                                                    live=live), "人物正在作出选择…")
                title, body = split_title(text)
                new_id = store.add(title or f"续演 · 第 {len(branch) + 1} 幕", tidy(body) or tidy(text),
                                   node["cast"], "continuation", node["id"])
            except Exception as exc:
                st.error(describe_error(exc) + " 未写入后续。")
            else:
                jump(new_id)


def navigation_panel(branch, children):
    with st.container(border=True, key="box_navigate"):
        st.markdown("**分支导航**")
        if len(branch) > 1 and st.button("↑ 回到上一幕 · " + branch[-2]["title"][:20], width="stretch",
                                         key="nav_parent"):
            jump(branch[-2]["id"])
        if children:
            st.caption(f"从这里延伸出 {len(children)} 条后续")
            for child in children[:8]:
                if st.button(node_label(child)[:28], key="child_" + child["id"], width="stretch"):
                    jump(child["id"])
        else:
            st.caption("这是故事线的最新一幕。续演或改写会在这里延伸。")


def whatif_panel(store, node, live):
    """The headline loop: type one 'what if', get the consequence as a new branch."""
    with st.form("whatif_" + node["id"]):
        st.markdown("**如果，这一次不一样**")
        change = st.text_area("如果……", height=80, key="whatif_text_" + node["id"],
                              placeholder="例如：" + "；".join(WHATIF_HINTS))
        cast = st.text_input("改写后在场人物", value=node["cast"], key="whatif_cast_" + node["id"])
        submitted = st.form_submit_button("⑂ 写下这个如果", type="primary", width="stretch")
    if not submitted:
        return
    change = change.strip()
    if not change:
        st.warning("先写下你想改变的那一件事。")
        return
    try:
        valid_cast = NodeDraft.validate_cast(cast)
    except ValueError as exc:
        st.error(describe_error(exc))
        return
    try:
        text = write_stream(stream_generate(store, node["id"], change, live=live, mode="whatif"),
                            "正在改写这一刻…")
        title, body = split_title(text)
        premise = format_premise(change)
        node_id = store.add(title or premise[:16], f"{premise}\n\n{tidy(body) or tidy(text)}",
                            valid_cast, "fork", node["id"])
    except Exception as exc:
        st.error(describe_error(exc) + " 原故事保持不变。")
    else:
        jump(node_id)


def correction_form(store, node):
    with st.expander("✎ 校正识别 / 手动改写全文"), st.form("fork_" + node["id"]):
        st.caption("适合修正 OCR 错字或自己动笔改写：直接保存为新分支，不调用模型，原节点保持不变。")
        title = st.text_input("新分支标题", value=node["title"][:100] + " · 校正")
        cast = st.text_input("分支在场人物", value=node["cast"])
        change = st.text_area("改写 / 校正后的剧情前提", value=node["content"], height=200)
        if st.form_submit_button("保存为新分支", width="stretch"):
            try:
                node_id = store.add(title, change, cast, "fork", node["id"])
            except ValueError:
                st.error("请检查标题、剧情长度和在场人物。")
            else:
                jump(node_id)


def delete_panel(store, node, branch, children):
    if children:
        return
    with st.expander("删除此节点"):
        st.caption("仅可删除没有后续的节点，会同时删除该节点的对话记录，适合清理识别错误的字幕。")
        confirm = st.checkbox("我确认删除「" + node["title"][:24] + "」", key="confirm_delete_" + node["id"])
        if st.button("删除节点", disabled=not confirm, width="stretch", key="delete_" + node["id"]):
            try:
                store.delete_leaf(node["id"])
            except (KeyError, ValueError) as exc:
                st.error(describe_error(exc))
            else:
                if len(branch) > 1:
                    jump(branch[-2]["id"])
                st.session_state.pop("story_selected", None)
                st.rerun()


def archive_problem(exc):
    """Why a file is not a story of ours, for a player: never a hint about the model."""
    if not isinstance(exc, ValidationError):
        return str(exc)
    first = exc.errors()[0]
    if first["type"] == "value_error":  # our own checks say it in Chinese
        return str(first["ctx"]["error"])
    if first["type"] == "json_invalid":
        return "这个文件不是完整的 JSON，可能没下载完，或者被改动过。"
    where = ".".join(str(part) for part in first["loc"])
    return f"这不是本项目导出的故事，或者被改动过（问题在 {where or '开头'}）。"


def import_panel(store):
    with st.expander("导入故事归档"):
        st.caption("选一个从这里导出的 JSON 文件，最大 8 MB。导入后是新的一份，不会覆盖已有的故事。")
        uploaded = st.file_uploader("选择故事 JSON", type=["json"])
        if not uploaded:
            return
        raw = uploaded.getvalue()
        try:
            if len(raw) > MAX_ARCHIVE:
                raise ValueError("归档不能超过 8 MB")
            archive = StoryArchive.model_validate_json(raw)
        except ValueError as exc:
            st.error("归档无效：" + archive_problem(exc))
            return
        st.info(f"待导入：{len(archive.nodes)} 个节点 / {len(archive.chats)} 轮对话")
        if st.button("确认导入归档", type="primary", width="stretch"):
            jump(store.import_archive(raw.decode("utf-8")))


# --------------------------------------------------------------- chat tab

def character_chat(store, node, live):
    if not node:
        section("CROSS-SCREEN / 跨屏通讯", "和故事里的人说话")
        guide(store,
              elio="还没有人在场。挑一段开局，里面的人马上就能听见你；打开游戏，台词里的人也会来到这里。",
              march="还没有人在场呢！挑一段开局，里面的人马上就能和你聊；打开游戏，剧情里说话的人也会过来。")
        starters(store)
        return
    actors = split_cast(node["cast"])
    if st.session_state.get("chat_actor") not in actors:
        st.session_state.chat_actor = actors[0]
    left, right = st.columns([2, 1], gap="large")
    with left:
        actor = st.selectbox("对话人物", actors, key="chat_actor")
        card = store.card(actor)
        section("CROSS-SCREEN / 跨屏通讯", "与 " + actor + " 的对话",
                card["voice"][:120] if card and card["voice"] else "")
        avatar = avatar_path(actor) or portrait_path(actor)  # the round official avatar, like the phone's contacts
        avatar_uri = media(str(avatar), 96) if avatar else "✦"
        branch_ids = [n["id"] for n in store.lineage(node["id"])]
        history = store.branch_history(branch_ids, actor, limit=30)
        empty = st.empty()
        if not history:
            empty.markdown('<div class="empty-panel slim">还没有对话。想说什么直接写，'
                           '或者从下面的问题开始。</div>', unsafe_allow_html=True)
        had_earlier = False
        divider_shown = False
        for item in history:
            earlier = item["node"] != node["id"]
            if earlier:
                had_earlier = True
            elif had_earlier and not divider_shown:
                divider_shown = True
                st.markdown('<div class="chat-divider">当前时刻</div>', unsafe_allow_html=True)
            with st.chat_message("user", avatar="🧑‍🚀"):
                prose(item["question"], mine=True, earlier=earlier)
            with st.chat_message("assistant", avatar=avatar_uri):
                prose(item["answer"], earlier=earlier)
        if had_earlier and not divider_shown:
            st.markdown('<div class="chat-divider">当前时刻</div>', unsafe_allow_html=True)
        live_box = st.container()
        suggestion = None
        cols = st.columns(len(PROMPTS))
        for col, (label, prompt) in zip(cols, PROMPTS, strict=True):
            if col.button("✧ " + label, key=f"prompt_{prompt}", help=prompt, width="stretch"):
                suggestion = prompt
        question = st.chat_input("想对 TA 说什么？") or suggestion
        if question:
            question = question[:4000]
            empty.empty()
            # Answer in place (no rerun): the reply streams in and the page does not jump.
            with live_box:
                with st.chat_message("user", avatar="🧑‍🚀"):
                    prose(question, mine=True)
                with st.chat_message("assistant", avatar=avatar_uri):
                    try:
                        answer = write_stream(stream_generate(store, node["id"], question, actor=actor, live=live),
                                              actor + " 正在回应…")
                    except Exception as exc:
                        st.error(describe_error(exc) + " 这次没有保存任何内容。")
                    else:
                        store.chat(node["id"], actor, question, tidy(answer))
    with right:
        persona_card(store, actor, card, live)
        st.markdown(f'<div class="moment"><div class="time">当前时刻 · {esc(node["title"])}</div>'
                    f'<div class="line">{paragraphs(node["content"][:500])}</div></div>', unsafe_allow_html=True)
        if st.button("⑂ 如果这一刻不一样…", width="stretch", key="chat_to_fork"):
            jump(node["id"], STORY)
        st.caption("TA 只知道这条分支里已经发生的事。回答是同人推演。")


def persona_card(store, actor, card, live):
    img = picture(actor, 560) if splash_path(actor) or avatar_path(actor) else ""
    identity = card["identity"][:160] if card else "尚未建立角色卡，可在「角色档案」补充。"
    st.markdown(f'<div class="persona tall" style="--tint:{tint(actor)}">{img}<div class="persona-name">{esc(actor)}</div>'
                f'<p>{esc(identity)}</p>'
                f'<span class="tag">{"在线模型" if live else "离线预演"}</span></div>', unsafe_allow_html=True)
    voice = voice_path(actor)
    if voice:
        st.audio(str(voice), format="audio/mpeg")


# -------------------------------------------------------------- cards tab

def character_editor(store):
    section("PERSONAS / 角色档案", "让每个人，有自己的声音",
            "角色卡决定人物的身份、说话方式，还有知道什么、不知道什么。")
    cards = store.cards()
    cols = st.columns(4 if len(cards) >= 4 else max(len(cards), 1))
    for index, card in enumerate(cards):
        img = picture(card["name"], 300)
        with cols[index % len(cols)]:
            st.markdown(f'<div class="persona" style="--tint:{tint(card["name"])}">{img}'
                        f'<div class="persona-name">{esc(card["name"])}</div>'
                        f'<p>{esc(card["identity"][:110])}</p><span class="tag">可编辑角色卡</span></div>',
                        unsafe_allow_html=True)
    st.write("")
    selection = st.selectbox("编辑角色", ["新建角色", *[c["name"] for c in cards]], key="card_selection")
    blank = {"name": "", "identity": "", "voice": "", "boundaries": CharacterCard.model_fields["boundaries"].default}
    card = next((c for c in cards if c["name"] == selection), blank)
    with st.form("card_" + selection):
        name = st.text_input("人物名称", value=card["name"], disabled=selection != "新建角色",
                             placeholder="例如：黑塔")
        a, b = st.columns(2)
        identity = a.text_area("身份与性格", value=card["identity"], height=140)
        voice = b.text_area("说话方式", value=card["voice"], height=140,
                            placeholder="句子长短、口头习惯、对玩家的态度……写得越具体，回应越像 TA。")
        boundaries = st.text_area("知识边界与行为约束", value=card["boundaries"])
        if st.form_submit_button("保存角色卡", type="primary"):
            name = name.strip()
            if selection == "新建角色" and any(c["name"] == name for c in cards):
                st.error("已存在同名角色，请在上方选择它进行编辑。")
                return
            try:
                store.save_card(CharacterCard(name=name, identity=identity, voice=voice, boundaries=boundaries))
            except ValueError:
                st.error("请填写人物名称并检查字段长度。")
            else:
                st.toast("角色卡已保存：" + name)
                st.rerun()


# Border colours per entity type on the atlas; the centre node is filled with the night ink.
_ATLAS = {"character": "#ffad14", "faction": "#00b4ef", "world": "#3d7bff", "location": "#3d7bff",
          "aeon": "#7b5cff", "path": "#7b5cff", "term": "#a3a6bf", "arc": "#ff3d8b"}


def progress_chapter(lore, store):
    """The chapter the player picked; an older setting that only has a version shows as that version's last chapter."""
    picked = lore.chapter(store.setting("lore_chapter", ""))
    return picked or lore.chapter_at(store.setting("lore_progress", ""))


def progress_text(lore, progress):
    chapter = lore.chapter_at(progress)
    return f"到「{chapter.title}」为止" if chapter else f"{progress} 版本"


def lore_export(lore, entity, progress):
    """导出到 SillyTavern：同一个防剧透进度下的世界书与当前人物的角色卡。"""
    def dump(data):
        return json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")

    row = st.container(horizontal=True)  # buttons at their own width, side by side
    row.download_button("导出世界书（SillyTavern）", lambda: dump(world_info(lore, progress)),
                        file_name=f"whatifstarrail-worldinfo-{progress}.json", mime="application/json",
                        key="export_worldinfo", help="非官方同人整理，只含当前进度已知的内容。")
    if entity.type in ("character", "aeon"):
        row.download_button(f"导出{entity.name}的角色卡", lambda: dump(character_card(lore, entity.id, progress)),
                            file_name=f"{entity.id}-card-{progress}.json", mime="application/json",
                            key="export_card", help="Character Card V2，内嵌同一份防剧透世界书。")


def lore_atlas(store, node):
    """设定图谱: one entity, what the player knows about it, and its known relations."""
    lore = default_lore()
    branch = store.lineage(node["id"]) if node else []
    setting = store.setting("lore_progress", "")
    progress = branch_progress(lore, branch, setting)
    section("WORLD / 设定图谱", "这个宇宙里，谁和谁有关",
            f"按你的剧情进度（{progress_text(lore, progress)}）显示，之后才揭晓的人物、事实和关系不会出现。"
            "进度可在「连接与设置」里选章节。")
    known = sorted((e for e in lore.entities.values() if e.known(progress)),
                   key=lambda e: (list(TYPE_LABELS).index(e.type), e.since, e.name))
    names = [e.id for e in known]
    default = names.index("astral-express") if "astral-express" in names else 0
    chosen = st.selectbox("查看", names, index=default, key="atlas_entity",
                          format_func=lambda i: f"{lore.entities[i].name}（{TYPE_LABELS[lore.entities[i].type]}）")
    entity = lore.entities[chosen]
    lore_export(lore, entity, progress)
    left, right = st.columns([2, 3], gap="large")
    note = lore.note(entity, progress, voice=True)
    with left, st.container(border=True, key="box_atlas"):
        _, path = path_of(lore, entity.id, progress)
        walks = f" · 命途「{lore.find('path-' + path).name}」" if path else ""
        avatar = avatar_path(entity.id)
        face = f'<img class="atlas-face" src="{media(str(avatar), 96)}" alt="">' if avatar else ""
        st.markdown(f'<div class="atlas-head">{face}<div><b>{esc(entity.name)}</b> · {note["kind"]}{walks}'
                    f' · {entity.since} 起' + (f" · {esc(entity.en)}" if entity.en else "") + "</div></div>",
                    unsafe_allow_html=True)
        if forms := entity.forms_at(progress):
            chips = "".join(form_chip(lore, f) for f in forms)
            st.markdown(f'<div class="atlas-forms">{chips}</div>', unsafe_allow_html=True)
        st.write(note["note"])
        if note.get("voice"):
            st.caption("说话方式：" + note["voice"])
        st.caption("出处：" + "　".join(f"[{i + 1}]({url})" for i, url in enumerate(entity.sources)))
    edges = lore.neighbors(entity, progress)
    with right:
        if not edges:
            st.caption("这一条在当前进度下还没有已知的关系。")
            return
        dot = ['digraph { bgcolor="transparent"; rankdir=LR; pad=0.2; nodesep=0.18; ranksep=0.5;',
               'node [shape=box style="rounded,filled" fontname="Microsoft YaHei" fontsize=11 '
               'fillcolor="#ffffff" fontcolor="#1b1d3a" penwidth=1.6];',
               'edge [color="#c9c8dc" fontcolor="#868aa8" fontname="Microsoft YaHei" fontsize=9 arrowsize=0.6];',
               f'"{_dot_escape(entity.id)}" [label="{_dot_escape(entity.name)}" fillcolor="#1b1d3a" fontcolor="#ffffff" color="#1b1d3a"];']
        for kind, other, outgoing in edges:
            dot.append(f'"{_dot_escape(other.id)}" [label="{_dot_escape(other.name)}" color="{_ATLAS[other.type]}"];')
            a, b = (entity.id, other.id) if outgoing else (other.id, entity.id)
            dot.append(f'"{_dot_escape(a)}" -> "{_dot_escape(b)}" [label="{_dot_escape(RELATION_NAMES.get(kind, kind))}"];')
        st.graphviz_chart("\n".join(dot + ["}"]))
        st.caption("边框颜色：金色人物，青色组织，蓝色世界与地点，紫色星神与命途，粉色篇章，灰色设定。")


# ----------------------------------------------------------- settings tab

def shown_path(path):
    """A path as the player would type it into Explorer: %LOCALAPPDATA% instead of the user name."""
    text, local = str(path), os.getenv("LOCALAPPDATA", "")
    return "%LOCALAPPDATA%" + text[len(local):] if local and text.lower().startswith(local.lower()) else text


def library_card(store):
    """Where the stories live, a copy on demand, and the folder: a returning player's worry."""
    path = Path(store.path).resolve()
    with st.container(border=True, key="box_library"):
        nodes = store.nodes()
        size = path.stat().st_size / 1e6 if path.exists() else 0
        st.markdown("**故事库**")
        for label, value in [("剧情", f"{sum(n['kind'] == 'capture' for n in nodes)} 句台词，"
                                     f"{sum(n['kind'] != 'capture' for n in nodes)} 段分支与续写"),
                             ("大小", f"{size:.1f} MB"), ("位置", shown_path(path.parent))]:
            st.markdown(f'<div class="check ok">{esc(label)}<span>{esc(value)}</span></div>', unsafe_allow_html=True)
        copy, folder = st.columns(2)
        if copy.button("备份一份", width="stretch"):
            try:
                copied = store.backup()
            except OSError as exc:
                if sys.stderr:
                    print(f"backup failed: {type(exc).__name__}: {exc}", file=sys.stderr)
                st.error("备份失败：请检查磁盘空间或文件权限后重试。")
            else:
                st.success(f"已备份到 backups\\{copied.name}")
        if folder.button("打开文件夹", width="stretch", disabled=sys.platform != "win32"):
            try:
                os.startfile(path.parent)  # noqa: S606 - the player's own folder, on their own machine
            except OSError as exc:
                if sys.stderr:
                    print(f"open folder failed: {type(exc).__name__}: {exc}", file=sys.stderr)
                st.error(f"无法打开文件夹，请手动前往：{shown_path(path.parent)}")
        st.caption("悬浮助手每天第一次打开时会自动备份一份，保留最近 5 份（backups 文件夹）。"
                   "更新会保留故事和模型设置；卸载时故事库移到回收站，可以还原。")


def connections(store, ready):
    section("SETTINGS / 连接与设置", "接上模型，选好进度", "")
    a, b = st.columns(2, gap="large")
    with a, st.container(border=True, key="box_model"):
        st.markdown("**AI 模型** " + ('<span class="pill ok">已配置</span>' if ready
                                      else '<span class="pill warn">待配置</span>'), unsafe_allow_html=True)
        if notice := st.session_state.pop("connect_notice", None):
            st.success(notice)
        base_url = os.getenv("OPENAI_BASE_URL", "")
        if os.getenv("OPENAI_API_KEY"):
            known = model_setup.provider_of(base_url) if base_url else ""
            rows = [("服务", model_setup.PROVIDERS[known]["name"] if known and known != "custom"
                     else urlparse(base_url).netloc or base_url or "OpenAI"),
                    ("模型", configured_model(store) or "未选"),
                    ("协议", "Chat Completions" if configured_protocol(store) == "chat" else "Responses API")]
        else:
            rows = [("现在", "还没接上，人物的回答是离线示意")]
        for label, value in rows:
            st.markdown(f'<div class="check ok">{esc(label)}<span>{esc(value)}</span></div>',
                        unsafe_allow_html=True)
        providers = list(model_setup.PROVIDERS)
        current = model_setup.provider_of(base_url) if os.getenv("OPENAI_API_KEY") else "deepseek"
        provider = st.radio("模型服务", providers, index=providers.index(current), key="model_provider",
                            horizontal=True, format_func=lambda key: " · ".join(
                                filter(None, (model_setup.PROVIDERS[key]["name"], model_setup.PROVIDERS[key].get("tag")))))
        preset = model_setup.PROVIDERS[provider]
        page = f"（[{'下载 Ollama' if preset.get('local') else '申请密钥'}]({preset['key_page']})）" if preset["key_page"] else ""
        st.caption(preset["note"] + page)
        with st.form("model_connect"):
            same = bool(os.getenv("OPENAI_API_KEY")) and provider == current
            key = "" if preset.get("local") else st.text_input(
                "密钥（API Key）", type="password", placeholder="已保存，留空就用原来的" if same else "粘贴这个服务的密钥")
            base = st.text_input("接口地址", value=base_url if provider == "custom" else "",
                                 placeholder="https://…/v1") if provider == "custom" else ""
            model = st.text_input("模型名称", value=configured_model(store) if same else "",
                                  placeholder="留空：从这个密钥能用的模型里自动选一个")
            if st.form_submit_button("连接并保存", type="primary"):
                try:
                    with st.spinner("正在查可用模型，并请模型说一句话…"):
                        chosen, reply, latency = model_setup.connect(
                            store, provider, key, model, base)
                except Exception as exc:
                    st.error(describe_error(exc))
                else:
                    st.session_state.connect_notice = f"已连接 {chosen} · {latency} ms · 模型回复：{reply or '（空）'}"
                    st.session_state.pending_live = True
                    st.rerun()
        with st.expander("接口协议（一般不用改）"):
            options = ["auto", "responses", "chat"]
            saved = store.setting("protocol", "auto")
            protocol = st.selectbox("接口协议", options, index=options.index(saved) if saved in options else 0,
                                    format_func={"auto": "自动（兼容服务用 Chat Completions）",
                                                 "responses": "Responses API",
                                                 "chat": "Chat Completions（兼容接口）"}.get)
            if protocol != saved:
                store.save_setting("protocol", protocol)
                st.toast("已保存接口协议")
        if st.button("⚡ 测试连接", width="stretch", disabled=not ready):
            try:
                with st.spinner("正在发送一条测试消息…"):
                    reply, latency = check_connection(store)
            except Exception as exc:
                st.error(describe_error(exc))
            else:
                st.success(f"连接成功 · {latency} ms · 模型回复：{reply or '（空）'}")
        st.caption("密钥保存在项目目录的 .env 里（终端里设置的同名环境变量优先），不写入数据库或导出文件，"
                   "只发给你选的服务。")
    with b:
        with st.container(border=True, key="box_capture"):
            lore = default_lore()
            st.markdown("**剧情进度（防剧透）**")
            chapter = progress_chapter(lore, store)
            titles = ["", *(c.title for c in lore.chapters)]
            choice = st.selectbox(
                "我已经玩到", titles, index=titles.index(chapter.title) if chapter else 0,
                format_func=lambda t: lore.chapter(t).label if t else "自动：按字幕里出现过的人物推断",
                help="游戏里「任务 → 开拓任务」显示的就是当前章节。")
            if choice != (chapter.title if chapter else ""):
                picked = lore.chapter(choice)
                store.save_setting("lore_chapter", choice)
                store.save_setting("lore_progress", picked.since if picked else "")
                st.toast("已保存剧情进度")
            st.caption("人物只知道你已经玩到的设定，不会剧透。同一个版本的几章一起解锁；"
                       "字幕里已经出现过的人物和事，不会被当成剧透藏起来。")
        library_card(store)
        with st.container(border=True, key="box_data"):
            st.markdown("**运行环境检查**")
            for packages, label in [(["mss"], "截取游戏画面"), (["rapidocr", "rapidocr_onnxruntime"], "识别字幕文字"),
                                    (["openai"], "连接 AI 模型"), (["webview"], "悬浮助手窗口")]:
                ok = any(importlib.util.find_spec(package) is not None for package in packages)
                st.markdown(f'<div class="check {"ok" if ok else ""}">{"✓" if ok else "○"} {label}'
                            f'<span>{"就绪" if ok else "缺少组件"}</span></div>', unsafe_allow_html=True)
            st.caption("缺少组件时重新运行一次安装命令即可补上，故事不会丢。")
    with b, st.expander("开发者：本地剧情接入 API"):
        st.caption("把你自己的 OCR、字幕或其他工具接入故事时间线。不是游戏官方 API；不需要账号 Cookie 或 authKey。")
        st.code('python -m pip install -e ".[bridge]"\n# 设置至少 24 字符的 WHATIF_BRIDGE_TOKEN\nwhatifstarrail bridge', language="bash")
        st.write("接口文档：启动后访问 http://127.0.0.1:8502/docs")
        st.code('POST /v1/ingest\nAuthorization: Bearer <token>\n\n' + json.dumps({
            "source": "my-subtitle-plugin", "event_id": "line-001", "timeline": "session-001",
            "title": "列车启程前", "text": "三月七：你真的决定了吗？", "cast": "三月七，丹恒",
        }, ensure_ascii=False, indent=2), language="text")
        st.caption("事件 ID 去重，重复提交返回原节点；同 ID 不同内容返回 409。相同来源与时间线自动衔接。")
