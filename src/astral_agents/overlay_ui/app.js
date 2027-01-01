// 悬浮助手 page logic. All data comes from Python through window.pywebview.api;
// streamed replies come back through window.overlay.receive(kind, request, payload).
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const QUICK = ["你在想什么？", "怎么看刚才的事？", "我站在你这边。"];
  const WHATIF_QUICK = ["如果我当场拦住了TA", "如果这句话没说出口", "如果我们晚到一步"];
  const GROUP = "大家";  // the cast chip that talks to everyone in the scene at once
  const GROUP_QUICK = ["你们怎么看刚才的事？", "接下来该怎么办？", "谁站我这边？"];
  const SCREEN = "画面文字";  // overlay.py names screen reads this way
  const state = {
    snap: null, follow: true, nodeId: null, actor: null, whatif: false,
    request: null, streamBody: null, threadKey: "", lastLatest: undefined, expanded: false,
    moved: 0,  // lines the story moved on since the player last touched the panel
    setup: null,  // the model setup sheet: { info, provider, timer } while it is open
    setupOffered: false,
    sample: null,  // the example scene, while it is shown instead of the player's own story
  };
  // After this many new lines with the player back in the game, the panel steps aside.
  const STEP_ASIDE = 3;
  // A message that starts like this rewrites the story instead of talking to someone.
  const WHATIF_START = /^(如果|假如|要是|假设|倘若|万一)/;
  const WEB = new URLSearchParams(location.search).has("try");  // the website: the example, with no program behind it
  let api = null;

  // ------------------------------------------------------------ helpers
  const hue = (name) => [...name].reduce((h, c) => (h * 31 + c.codePointAt(0)) % 360, 17);
  const el = (tag, cls, text) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const scrollThread = () => { const t = $("thread"); t.scrollTop = t.scrollHeight; };

  // ------------------------------------------------------------ faces
  const PATHS = { preservation: "存护", destruction: "毁灭", "the-hunt": "巡猎", erudition: "智识", harmony: "同谐",
                  nihility: "虚无", abundance: "丰饶", remembrance: "记忆", elation: "欢愉", trailblaze: "开拓" };
  const SVG = "http://www.w3.org/2000/svg";
  function glyph(path) {
    const svg = document.createElementNS(SVG, "svg"), use = document.createElementNS(SVG, "use");
    svg.setAttribute("class", "glyph");
    svg.setAttribute("aria-hidden", "true");
    use.setAttribute("href", `#path-${path}`);
    svg.append(use);
    return svg;
  }
  const faceOf = (name) => ((state.snap && state.snap.node && state.snap.node.faces) || {})[name] || {};
  // The official avatar; no avatar: the path glyph; neither: the first character.
  function face(name) {
    const info = faceOf(name), path = PATHS[info.path] ? info.path : "";
    const b = el("b", "face");
    b.style.setProperty("--hue", hue(name));
    if (info.avatar) {
      const img = el("img");
      img.src = info.avatar; img.alt = ""; img.decoding = "async";
      b.classList.add("has-avatar");
      b.append(img);
    } else if (path) {
      b.classList.add("has-glyph");
      b.append(glyph(path));
    } else {
      b.textContent = [...name.replace(/^@/, "")][0] || "?";
    }
    return b;
  }
  // A name with the face in front, when there is a picture to show.
  function nameTag(node, name) {
    const info = faceOf(name);
    if (name && (info.avatar || PATHS[info.path])) node.replaceChildren(face(name), el("span", "", name));
    else node.textContent = name;
  }

  // Who a reply is from: always a face, in front of the bubble.
  function signed(node, name) {
    if (name) node.replaceChildren(face(name), el("span", "", name));
    else node.textContent = "";
  }

  // ------------------------------------------------------------ orb
  function setupOrb() {
    const orb = $("orb");
    let start = null, moved = false, frame = 0, last = null;
    orb.addEventListener("pointerdown", (e) => {
      if (e.button) return;  // the right button changes who stands here
      start = { x: e.screenX, y: e.screenY }; moved = false;
      orb.setPointerCapture(e.pointerId);
      api.drag_start();
    });
    orb.addEventListener("pointermove", (e) => {
      if (!start) return;
      const dx = e.screenX - start.x, dy = e.screenY - start.y;
      if (!moved && Math.hypot(dx, dy) < 4) return;
      moved = true; last = [dx, dy];
      if (!frame) frame = requestAnimationFrame(() => { frame = 0; api.drag_by(...last); });
    });
    const end = () => {
      if (!start) return;
      start = null;
      cancelAnimationFrame(frame); frame = 0;
      if (moved && last) api.drag_by(...last);
      last = null;
      const settled = api.drag_end();
      if (!moved) api.toggle_panel();
      else settled.then(refresh).catch(() => {});  // on the line or off it: the picture changes with it
    };
    orb.addEventListener("pointerup", end);
    orb.addEventListener("pointercancel", end);
    orb.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); api.toggle_panel(); } });
  }

  // The bubble beside the sticker: "writing" while a reply is on its way, "ready" once it waits.
  function orbBadge(kind) {
    const badge = $("orb").querySelector(".orb-badge");
    badge.toggleAttribute("hidden", !kind);
    badge.dataset.kind = kind;
    orbPose();
  }

  // Which pose stands in the corner. What the player asked for comes first, then
  // what capture is doing. A new line never changes it: only the player's own actions, the game
  // opening or closing, and trouble do.
  function poseOf(badge, capture) {
    return badge || { waiting: "waiting", paused: "asleep", stopped: "asleep", error: "error" }[capture] || "";
  }

  // On the dialogue's line it only lies there; the bubble still says when a reply waits.
  function orbPose() {
    const side = (state.snap && state.snap.perched) || "";
    $("orb").dataset.perched = side;
    const pose = side ? "perch" : poseOf($("orb").querySelector(".orb-badge").dataset.kind, $("orb").dataset.state);
    const src = picture(pose), art = $("orb").querySelector(".orb-art");
    if (src && art.getAttribute("src") !== src) art.src = src;
  }

  // Who stands there: the player picks, the store remembers. Unknown until the first snapshot.
  const FIGURES = { elio: "艾利欧", march: "三月七" };
  const figureName = () => FIGURES[state.figure] || "贴纸";
  const picture = (pose, figure = state.figure) => figure && `${figure}${pose ? `-${pose}` : ""}.webp`;
  function pickFigure(name) {
    if (!FIGURES[name] || name === state.figure) return;
    state.figure = state.picking = name;  // a snapshot taken before the choice must not undo it
    api.set_figure(name).finally(() => { state.picking = null; });
    orbPose();
    if (!state.expanded) return;
    if (document.querySelector(".start")) refresh();  // the guide shows the choice itself
    else toast(`换成${figureName()}了，收起面板就能看到。`);
  }
  const otherFigure = () => (state.figure === "march" ? "elio" : "march");

  // Light over the game unless the player likes it dark.
  function showTheme(theme) {
    document.documentElement.dataset.theme = theme === "dark" ? "dark" : "light";
    $("theme").setAttribute("aria-checked", String(theme === "dark"));
  }

  function openMenu(open) {
    $("menu").hidden = !open;
    $("more").setAttribute("aria-expanded", String(open));
    if (open) $("figure-text").textContent = `换成${FIGURES[otherFigure()]}`;
  }

  function setMode(expanded) {
    state.expanded = expanded;
    document.documentElement.className = expanded ? "is-panel" : "is-orb";
    if (expanded) {
      orbBadge("");
      state.moved = 0;
      refresh();  // no focus(): the text box takes the keyboard only when clicked
    } else {
      orbBadge(state.request ? "writing" : "");
    }
  }

  // Drag the corner to resize the panel; the size is kept for next time.
  function setupGrip() {
    const grip = $("grip");
    let start = null, frame = 0, last = null;
    grip.addEventListener("pointerdown", (e) => {
      e.preventDefault();
      start = { x: e.screenX, y: e.screenY };
      grip.setPointerCapture(e.pointerId);
      api.resize_start();
    });
    grip.addEventListener("pointermove", (e) => {
      if (!start) return;
      last = [e.screenX - start.x, e.screenY - start.y];
      if (!frame) frame = requestAnimationFrame(() => { frame = 0; api.resize_by(...last); });
    });
    const end = () => {
      if (!start) return;
      start = null;
      cancelAnimationFrame(frame); frame = 0;
      if (last) api.resize_by(...last);
      last = null;
      api.resize_end();
    };
    grip.addEventListener("pointerup", end);
    grip.addEventListener("pointercancel", end);
  }

  // ------------------------------------------------------------ routing
  // Who a message is for, read from the message itself, so there are no modes to switch:
  // "如果……" rewrites the story, a name in the scene talks to that person, "大家 / 你们"
  // or two names talk to everyone. The chips still choose by hand; an explicit "如果"
  // mode wins. "如果是你，你会怎么办？" asks someone, so a "你" outside quotes is a chat.
  function route(text) {
    const cast = (state.snap && state.snap.node && state.snap.node.cast) || [];
    const plain = text.replace(/「[^」]*」|“[^”]*”|"[^"]*"/g, "");  // quoted words are not who it is for
    if (state.whatif || (WHATIF_START.test(plain) && !plain.includes("你"))) return { whatif: true };
    // A one-character name ("刃") is an everyday word too: it counts only as a call at the start.
    const hits = cast.filter((name) => ([...name].length > 1 ? plain.includes(name) : plain.startsWith(name)));
    const named = hits.filter((name) => !hits.some((other) => other !== name && other.includes(name)));
    // Everyone, or several people named without picking one ("丹恒和三月七怎么看"): a group round.
    const several = named.length > 1 && !plain.includes("你");
    if (cast.length > 1 && (/大家|你们|各位/.test(plain) || several)) return { actor: GROUP };
    const called = named.find((name) => plain.trimStart().startsWith(name));  // "三月七，你还好吗？"
    if (called) return { actor: called };
    // Talking about someone to the person in front of you ("你觉得三月七怎么样") stays with them.
    const facing = state.actor === GROUP ? cast.length > 1 : cast.includes(state.actor);
    if (plain.includes("你") && facing) return { actor: state.actor };
    if (named.length === 1) return { actor: named[0] };
    return { actor: state.actor };
  }

  // Turn the panel to whoever the message is for, and show what was already said with
  // them here, before the new message goes out.
  async function aim(to) {
    const whatif = !!to.whatif, actor = whatif ? state.actor : to.actor;
    if (whatif === state.whatif && actor === state.actor) return;
    state.whatif = whatif; state.actor = actor;
    syncComposer();
    const node = state.snap && state.snap.node;
    if (node) renderCast(node.cast, node.speaker);
    state.threadKey = `${state.nodeId}|${state.actor}|${state.whatif}`;
    await loadThread();
  }

  // ------------------------------------------------------------ polling
  async function refresh() {
    // The collapsed orb only needs capture state; skip building the scene while the game runs.
    const brief = !state.expanded, asked = api;
    const snap = await api.snapshot(state.follow ? null : state.nodeId, brief);
    // The panel opened meanwhile, or the example did or closed: a refresh of its own is on its way.
    if ((brief && state.expanded) || asked !== api) return;
    if (state.sample && snap.began) { leaveSample(); toast("游戏里的剧情开始了，示例先收起来。"); return; }
    state.snap = snap;
    state.figure = state.picking || snap.figure;
    renderCapture(snap.capture);
    const latest = snap.latest;
    // A new line changes nothing on the orb: motion in the corner of the eye pulls the
    // player off the story (first live playtest). The badge is only for a waiting reply.
    if (state.lastLatest !== undefined && latest && latest !== state.lastLatest) state.moved += 1;
    state.lastLatest = latest;
    const taken = snap.hotkeys_taken || [];
    if (taken.length && !state.hotkeysNoted) {
      state.hotkeysNoted = true;
      $("orb").title = `${taken.join("、")} 被别的程序占用了：点${figureName()}展开面板，拖动换位置，右键换形态`;
    }
    $("perch").setAttribute("aria-checked", String(!!snap.perch));
    if (!state.theming) showTheme(snap.theme);
    if (state.expanded) {
      if (taken.length && !state.hotkeysToasted) {
        state.hotkeysToasted = true;
        toast(`快捷键 ${taken.join("、")} 被别的程序占用了：收起后点${figureName()}展开，读画面在右上角的「⋯」里。`);
      }
      renderPanel(snap);
      stepAside(snap);
      // A story but no model yet: offer to connect one, once. Before the first line it is step one of the list.
      if (snap.offer_setup && snap.node && !state.setupOffered) { state.setupOffered = true; openSetup(); }
    }
  }

  // ------------------------------------------------------------ the example scene
  // An original scene with its answers ready, for whoever has no model or no game at hand yet. It answers
  // the same calls as the program (sample_api.js), so everything on this page works in it as in a real story.
  const load = (src) => new Promise((done, failed) => {
    const script = el("script");
    script.src = src; script.onload = done; script.onerror = failed;
    document.head.append(script);
  });

  async function openSample() {
    if (state.sample || state.opening) return;
    state.opening = true;
    try {
      if (!window.SAMPLE) await load("sample.js");  // read only when it is wanted
      if (!window.sampleApi) await load("sample_api.js");
    } finally { state.opening = false; }
    const program = api;
    api = window.sampleApi(program, state.snap ? state.snap.latest : null);
    api.sample.program = program;
    showStory(api.sample);
  }

  function leaveSample() {
    if (!state.sample) return;
    state.sample.stop();
    api = state.sample.program;
    showStory(null);
  }

  // Another story from here on: nothing on the page may carry over from the one before.
  function showStory(sample) {
    if (state.request) finish();
    Object.assign(state, { sample, follow: true, nodeId: null, actor: null, whatif: false, threadKey: "", snap: null,
                           lastLatest: undefined, moved: 0, failure: null, prefill: null, offersKey: "", shown: null });
    $("input").value = "";
    $("thread").replaceChildren();
    syncComposer();
    return refresh();
  }

  // The example's own way on: in the game this is the player clicking to the next line.
  function advance() {
    if (state.follow && state.sample.last()) {
      if (state.request) finish();  // a reply cut off here never says that it is done
      state.sample.again();
      state.threadKey = state.offersKey = "";
      $("thread").replaceChildren();
    }
    else if (state.follow) state.sample.next();
    state.follow = true; state.nodeId = null; state.whatif = false; state.failure = null;
    syncComposer();
    refresh();
  }

  // Where the example ends and the player's own story would begin.
  function onward() {
    const go = el("button", "", WEB ? "装到电脑上" : state.snap.connected ? "退出示例" : "接上 AI 模型");
    go.type = "button";
    go.addEventListener("click", () => (WEB ? api.page({ install: true }) : state.snap.connected ? leaveSample() : openSetup()));
    return go;
  }

  // ------------------------------------------------------------ model setup
  // Pick a service, paste a key: the key is checked by listing the models it can use,
  // one is picked, and "连接" saves only after the model has answered once.
  async function openSetup() {
    const info = await api.model_setup();
    const current = info.current.provider || (info.ollama && info.ollama.length && !info.current.has_key ? "ollama" : "deepseek");
    state.setup = { info, provider: null, timer: 0 };
    $("providers").replaceChildren(...info.providers.map((p) => {
      const b = el("button", "provider", p.name);
      if (p.tag) b.append(el("small", "", p.tag));
      b.type = "button"; b.dataset.id = p.id; b.setAttribute("role", "radio");
      b.addEventListener("click", () => chooseProvider(p.id));
      return b;
    }));
    $("api-key").value = "";
    $("model-name").value = info.current.model || "";
    $("base-url").value = info.current.provider === "custom" ? info.current.base_url : "";
    $("setup-connect").textContent = "连接";
    $("setup-connect").classList.remove("is-done");
    $("setup").hidden = false;
    chooseProvider(current, true);
  }

  function closeSetup() {
    $("setup").hidden = true;
    state.setup = null;
    api.release_focus();
  }

  function chooseProvider(id, keepModel) {
    const setup = state.setup;
    if (!setup) return;
    const p = setup.info.providers.find((x) => x.id === id) || setup.info.providers[0];
    setup.provider = p.id;
    for (const b of $("providers").children) b.setAttribute("aria-checked", String(b.dataset.id === p.id));
    $("provider-note").textContent = p.note;
    $("key-row").hidden = p.local;
    $("base-row").hidden = p.id !== "custom";
    $("key-page").hidden = !p.key_page;
    $("key-page").textContent = p.local ? "还没装 Ollama？去下载" : `还没有密钥？去 ${p.name} 申请`;
    const saved = setup.info.current;
    $("api-key").placeholder = saved.has_key && saved.provider === p.id ? "已保存，留空就用原来的" : "粘贴这家服务给你的密钥";
    if (!keepModel) $("model-name").value = $("api-key").value = "";  // a key belongs to the service it was pasted for
    $("model-list").replaceChildren();
    setupStatus("");
    if (p.local) {
      const local = setup.info.ollama;
      if (local === null) setupStatus("没有检测到 Ollama：先安装并打开它，再点「连接」。", "error");
      else if (!local.length) setupStatus("Ollama 里还没有模型：在它的窗口里选一个（比如 qwen3）发句话就会下载，下完再点「连接」。", "error");
      else lookForModels();
    }
  }

  function setupStatus(text, tone) {
    const status = $("setup-status");
    status.textContent = text;
    status.dataset.tone = tone || "";
    if (text) status.scrollIntoView({ block: "nearest" });  // below the fold in a low panel
  }

  // Typing or pasting a key: look up the models it can use once the input settles.
  function keyChanged() {
    const setup = state.setup;
    if (!setup) return;
    clearTimeout(setup.timer);
    setup.timer = setTimeout(lookForModels, 600);
  }

  async function lookForModels() {
    const setup = state.setup;
    if (!setup) return;
    const provider = setup.provider, key = $("api-key").value.trim(), base = $("base-url").value.trim();
    const p = setup.info.providers.find((x) => x.id === provider);
    if (!p.local && !key) return;
    setupStatus("正在查能用的模型…");
    const r = await api.find_models(provider, key, base);
    if (state.setup !== setup || setup.provider !== provider) return;  // closed or switched meanwhile
    if (!r.ok) { setupStatus(r.error, "error"); return; }
    $("model-list").replaceChildren(...r.models.map((m) => { const o = el("option"); o.value = m; return o; }));
    if (!r.models.includes($("model-name").value)) $("model-name").value = r.pick;
    if (r.checked) setupStatus(`${p.local ? "" : "密钥可用，"}找到 ${r.models.length} 个对话模型，已选 ${$("model-name").value}。`, "ok");
    else setupStatus(`已选 ${$("model-name").value}，点「连接」试试这个密钥。`);
  }

  async function connectModel() {
    const setup = state.setup;
    if (!setup) return;
    const go = $("setup-connect");
    go.disabled = true;
    setupStatus("正在请模型说一句话，确认能用…");
    try {
      const r = await api.connect_model(setup.provider, $("api-key").value.trim(), $("model-name").value.trim(),
                                        $("base-url").value.trim());
      if (state.setup !== setup) return;
      if (!r.ok) { setupStatus(r.error, "error"); return; }
      setupStatus(`已连接 ${r.model}（${(r.latency / 1000).toFixed(1)} 秒回复）。`, "ok");
      go.textContent = "连上了";
      go.classList.add("is-done");
      $("api-key").value = "";
      state.threadKey = "";  // the offline notice goes away
      setTimeout(() => { if (state.setup === setup) closeSetup(); leaveSample(); refresh(); }, 900);
    } finally {
      go.disabled = false;
    }
  }

  // The story went on while the player played: get out of the way. Nothing is lost; the
  // conversation is there again when the panel opens.
  function stepAside(snap) {
    if (state.moved < STEP_ASIDE || state.request || state.setup || snap.focused || $("input").value.trim()) return;
    state.moved = 0;
    api.collapse();
  }

  function renderCapture(c) {
    const state_ = c.running ? c.state : (c.error ? "error" : "stopped");
    $("orb").dataset.state = state_;
    orbPose();
    const button = $("capture");
    button.dataset.state = state_;
    let text;
    if (c.elsewhere) text = `${c.elsewhere}正在记录`;
    else if (!c.running) text = c.error ? "记录停了，点此重试" : "没在记录，点此开始";
    else if (c.state === "waiting") text = "等待游戏窗口…";
    else if (c.state === "paused") text = `已暂停：被「${c.blocker}」挡住`;
    else if (c.state === "stopping") text = "正在收尾" + (c.backlog ? `，还有 ${c.backlog} 帧在识别` : "…");
    else text = `记录中，已存 ${c.saved} 句` + (c.backlog > 1 ? `，还有 ${c.backlog} 帧在识别` : "");
    button.querySelector("span").textContent = text;
    // Why it stopped belongs in view, not in a tooltip: once per reason, gone when capture runs again.
    if (!c.running && c.error && state.expanded && state.captureError !== c.error) {
      state.captureError = c.error;
      toast(c.error, null, true);
    } else if (c.running && state.captureError) {
      state.captureError = null;
      $("toast").hidden = true;
    }
    button.title = c.error || (c.state === "paused" && c.running
      ? `字幕区域被「${c.blocker}」挡住，切回游戏后会自动继续。点击停止记录`
      : c.state === "waiting" && c.running
        ? "打开《崩坏：星穹铁道》后会自动找到字幕位置开始记录（最小化时也会等待）。点击停止记录"
        : (c.running ? "点击停止记录" : "点击开始记录游戏字幕"));
  }

  // The speaker's splash art behind the moment card; no fade, so a new line moves nothing.
  function showArt(art) {
    if (art === state.art) return;
    state.art = art;
    $("art").style.backgroundImage = art ? `url("${art}")` : "";
    $("panel").classList.toggle("has-art", !!art);
  }

  function renderPanel(snap) {
    const node = snap.node;
    const moment = $("moment");
    const options = (node && node.options) || [];
    $("panel").classList.toggle("is-start", !node);  // nothing to talk about yet: only the three steps show
    moment.classList.toggle("is-fork", !!node && node.kind !== "capture");
    moment.classList.toggle("is-screen", !!node && node.kind === "capture" && node.speaker === SCREEN);
    moment.classList.toggle("is-choice", options.length > 0);
    renderUntaken(options);
    const sample = state.sample;
    $("panel").classList.toggle("is-sample", !!sample);
    $("sample").hidden = !sample;
    // A switch between the game and a moment held; in the example it only plays on.
    if (sample) $("follow").removeAttribute("aria-pressed"); else $("follow").setAttribute("aria-pressed", String(state.follow));
    $("follow").textContent = !sample ? (state.follow ? "跟随游戏" : "回到游戏进度")
      : !state.follow ? "回到最新一句" : sample.last() ? "从头再看" : "推进剧情";
    if (!node) {
      $("speaker").textContent = "";
      showArt("");
      $("line").textContent = "";
      renderCast([]);
      renderTerms([]);
      renderStart(snap);
      return;
    }
    $("prev").disabled = !node.prev;
    $("next").disabled = !node.next && !(sample && state.follow && !sample.last());
    state.nodeId = node.id;
    if (node.kind === "capture") nameTag($("speaker"), node.speaker);
    else $("speaker").textContent = node.title;
    showArt(node.kind === "capture" ? faceOf(node.speaker).art : "");
    $("line").textContent = node.line;
    const keep = state.actor === GROUP ? node.cast.length > 1 : node.cast.includes(state.actor);
    if (!keep) state.actor = node.cast[0] || null;
    if (sample && state.shown !== node.id) {
      state.shown = node.id;
      state.actor = sample.company(node.id, node.cast, state.actor);
      if (WEB) api.page({ moment: node.id });
    }
    renderCast(node.cast, node.speaker);
    renderTerms(node.terms || [], node.kind === "capture" ? node.speaker : "");
    $("whatif-toggle").hidden = !!sample && !sample.changes(node.id);
    if (sample) $("sample-at").textContent = sample.at(node.id) ? `${sample.at(node.id)} / ${sample.size}` : "如果";
    // What is offered above the text box depends on the moment: the replies not taken, the example's own questions.
    const offers = suggestions().join("|");
    if (offers !== state.offersKey) { state.offersKey = offers; syncComposer(); }
    const key = `${node.id}|${state.actor}|${state.whatif}`;
    if (key !== state.threadKey && !state.request) { state.threadKey = key; loadThread(); }
    $("input").placeholder = sample ? (offers ? "这是示例，先点上面的一句试试" : "没有备好的话了，换个人或推进剧情") : state.whatif ? "如果……写下这一刻不一样的地方" :
      (state.actor === GROUP ? "想对大家说什么？在场的人会轮流回应" :
        (state.actor ? `想对${state.actor}说什么？` : "这一刻还没有可以对话的人物"));
  }

  // At a captured choice, the replies not taken: one click turns one into a "what if".
  function renderUntaken(options) {
    const key = options.join("|");
    if (key === state.untakenKey) return;
    state.untakenKey = key;
    const box = $("untaken");
    box.hidden = !options.length;
    box.replaceChildren(...(options.length ? [el("small", "", "没选的回答，点一下看看会怎样")] : []), ...options.map((o) => {
      const b = el("button", "", o);
      b.type = "button";
      b.title = `写成「如果」：如果我当时回答「${o}」`;
      b.addEventListener("click", () => (state.sample ? send : startWhatif)(`如果我当时回答「${o}」`));
      return b;
    }));
  }

  function startWhatif(text) {
    if (!state.whatif) { state.whatif = true; syncComposer(); state.threadKey = ""; refresh(); }
    $("input").value = state.prefill = text;
    $("input").focus();
  }

  // 智库: names and terms in this line, already filtered to the player's progress.
  // The speaker's own entry opens from the name above the line, not from a second copy of it below.
  function renderTerms(all, speaker) {
    const own = all.find((t) => t.name === speaker), terms = all.filter((t) => t !== own);
    const key = `${own ? speaker : ""}|${terms.map((t) => t.name).join("|")}`;
    if (key === state.termsKey) return;
    state.termsKey = key;
    state.term = null;
    $("term-note").hidden = true;
    const name = $("speaker");
    name.classList.toggle("has-note", !!own);
    name.title = own ? `${own.kind}：${own.name}` : "";
    name.onclick = own ? () => toggleTerm(own, name) : null;
    $("terms").replaceChildren(...terms.map((t) => {
      const b = el("button", "term", t.name);
      b.type = "button";
      b.title = `${t.kind}：${t.name}`;
      b.setAttribute("aria-expanded", "false");
      b.addEventListener("click", () => toggleTerm(t, b));
      return b;
    }));
  }

  function closeTerm() {
    state.term = null;
    $("term-note").hidden = true;
    for (const b of $("terms").children) b.setAttribute("aria-expanded", "false");
  }

  function toggleTerm(t, button) {
    const note = $("term-note");
    const open = state.term !== t.name;
    state.term = open ? t.name : null;
    for (const b of $("terms").children) b.setAttribute("aria-expanded", String(open && b === button));
    note.hidden = !open;
    if (open) note.replaceChildren(el("b", "", t.name), el("small", "", t.kind), el("span", "", t.note));
  }

  function renderCast(names, speaker) {
    const key = `${speaker || ""}|${state.actor || ""}|${names.map((name) => {
      const info = faceOf(name);
      return `${name}:${info.avatar || ""}:${info.path || ""}`;
    }).join(",")}`;
    if (key === state.castKey) return;
    state.castKey = key;
    const nav = $("cast");
    nav.replaceChildren(...names.map((name) => {
      const b = el("button", "who" + (name === speaker ? " is-speaking" : ""));
      b.type = "button";
      b.style.setProperty("--hue", hue(name));
      b.setAttribute("aria-pressed", String(name === state.actor));
      b.append(face(name), el("span", "", name));
      const info = faceOf(name), path = PATHS[info.path];
      b.title = path ? `${name} · 命途「${path}」` : name;
      if (path && info.avatar) b.append(glyph(info.path));
      b.addEventListener("click", () => { state.actor = name; state.whatif = false; syncComposer(); refresh(); });
      return b;
    }));
    if (names.length > 1) {
      const all = el("button", "who is-group");
      all.type = "button";
      all.title = `对在场的所有人说，最多 3 人轮流回应：${names.slice(0, 3).join("、")}`;
      all.setAttribute("aria-pressed", String(state.actor === GROUP));
      all.append(el("b", "face", "众"), el("span", "", GROUP));
      all.addEventListener("click", () => { state.actor = GROUP; state.whatif = false; syncComposer(); refresh(); });
      nav.append(all);
    }
  }

  // ------------------------------------------------------------ thread
  // A fork or continuation is a story to read, not a subtitle: show it in full here.
  function storyCard() {
    const story = state.snap && state.snap.node && state.snap.node.story;
    if (!story) return null;
    const card = el("article", "story");
    for (const para of story.split(/\n+/)) if (para.trim()) card.append(el("p", "", para.trim()));
    return card;
  }

  async function loadThread() {
    const thread = $("thread");
    if (state.whatif) {
      const card = storyCard();
      fill([card, el("p", "hint", card
        ? "接着这条分支再写一个「如果」，会从这里继续分出新的分支。"
        : "写下一件和原剧情不一样的事，模型会把它当作已经发生，写出接下来的情节，并保存为新的分支。原来的剧情不会被改动。")].filter(Boolean), false);
      return;
    }
    if (!state.actor) { renderThreadEmpty(); return; }
    if (state.actor === GROUP) { await loadGroupThread(); return; }
    const key = state.threadKey;
    const chats = await api.chats(state.nodeId, state.actor);
    if (key !== state.threadKey) return;  // the scene, person or mode changed while loading
    if (state.request) { state.threadKey = ""; return; }  // a reply started; reload once it is done
    const items = [...leadItems(!chats.length), ...inOrder(chats, (c) => [bubble("me", c.q, !c.here), bubble("them", c.a, !c.here)])];
    if (!chats.length) items.push(el("p", "hint", `${state.sample ? "点下面的一句，" : ""}和${state.actor}聊聊这一刻吧。TA 只知道这条分支里已经发生的事。`));
    fill(items, chats.length);
  }

  // What was said, as it happened: a branch's story comes after what was said before the branch.
  function inOrder(rounds, bubbles) {
    const here = rounds.findIndex((r) => r.here), split = here < 0 ? rounds.length : here;
    return [...rounds.slice(0, split).flatMap(bubbles), storyCard(), ...rounds.slice(split).flatMap(bubbles)].filter(Boolean);
  }

  // Draw the thread anew: to its end, or to the start of a story just told, or of a recap. What
  // went wrong with the last message is saved nowhere, so it is drawn again too: the story moving
  // on (every few seconds in game) must not take the player's words and the retry button away.
  function fill(items, toEnd) {
    const thread = $("thread"), left = failureItems();
    if (state.sample && state.sample.last() && state.follow && !state.whatif) {
      const end = el("p", "msg system", "示例到这里就演完了。你自己的剧情，每一句都能这样聊。");
      end.append(onward());
      items = [...items, end];
    }
    thread.replaceChildren(...items.filter((n) => !left.length || !n.matches(".hint")), ...left);
    thread.classList.toggle("is-solo", state.actor !== GROUP);
    $("panel").classList.toggle("is-fresh", !thread.querySelector(".msg.me"));
    const story = thread.querySelector(".story:last-child");  // nothing said about it yet: read it first
    if (story) thread.scrollTop += story.getBoundingClientRect().top - thread.getBoundingClientRect().top - 14;  // clear of the fade
    else if (toEnd || left.length) scrollThread();
    else thread.scrollTop = 0;
  }

  // The message whose reply failed, why, and what to do about it: until something else is sent.
  function failureItems() {
    const f = state.failure;
    if (!f || f.whatif !== state.whatif) return [];
    // Someone else's conversation, unless the person it was for has left the scene.
    const cast = (state.snap && state.snap.node && state.snap.node.cast) || [];
    const here = f.actor === GROUP ? cast.length > 1 : cast.includes(f.actor);
    if (!f.whatif && f.actor !== state.actor && here) return [];
    if (f.note) return [noteItem(f.note)];
    const reply = bubble("them", f.reason, false, f.actor === GROUP ? "" : f.actor || "");
    if (f.whatif) reply.querySelector(".who-name").textContent = "改写中的分支";
    reply.classList.add("is-error");
    const actions = el("div", "error-actions");
    if (/密钥|模型（40[134]）|这个模型|接一次模型/.test(f.reason)) {  // the fix is in the setup sheet: offer it
      const again = el("button", "error-action", "重新接模型");
      again.type = "button";
      again.addEventListener("click", openSetup);
      actions.append(again);
    }
    const retry = el("button", "error-action is-retry", "重试");
    retry.type = "button";
    retry.addEventListener("click", () => { if (!state.request && !state.aiming) send(f.text, f); });
    actions.append(retry);
    reply.querySelector(".body").append(actions);
    return f.partly ? [reply] : [mine(f), reply];
  }

  function mine({ text, whatif }) {
    const said = bubble("me", whatif && !text.startsWith("如果") ? `如果：${text}` : text);
    said.classList.toggle("is-whatif", whatif);
    return said;
  }

  // What opens a conversation: the offline notice and, before the first message, the recap of
  // what came before (in a branch, its own story is what to read).
  function leadItems(fresh) {
    const items = [];
    if (state.snap && !state.snap.live) {
      const notice = el("p", "msg system", "没有连接模型，回复只是离线示意。");
      const connect = el("button", "", "接上模型");
      connect.type = "button";
      connect.addEventListener("click", openSetup);
      notice.append(connect);
      items.push(notice);
    }
    const node = state.snap && state.snap.node;
    if (fresh && node && node.recap && !node.story) items.push(recapCard(node.recap));
    return items;
  }

  async function loadGroupThread() {
    const key = state.threadKey;
    const rounds = await api.group_chats(state.nodeId);
    if (key !== state.threadKey) return;
    if (state.request) { state.threadKey = ""; return; }
    const items = [...leadItems(!rounds.length), ...inOrder(rounds, (r) =>
      [bubble("me", r.q, !r.here), ...r.replies.map((reply) => bubble("them", reply.a, !r.here, reply.who))])];
    if (!rounds.length) {
      items.push(el("p", "hint", "对在场的所有人说一句：最多三个人轮流回应，后说的人会接前面的话。点名谁，谁就先开口。"));
    }
    fill(items, rounds.length);
  }

  // The recap is read in place: four lines, then "展开" rather than a box that scrolls inside the panel.
  function recapCard(text) {
    const card = el("section", "recap");
    card.append(el("b", "", "前情提要"), el("p", "", text));
    if (text.length > 110) {
      const more = el("button", "", "展开全文");
      more.type = "button";
      more.setAttribute("aria-expanded", "false");
      more.addEventListener("click", () => {
        const open = card.classList.toggle("is-open");
        more.textContent = open ? "收起" : "展开全文";
        more.setAttribute("aria-expanded", String(open));
      });
      card.append(more);
    }
    return card;
  }

  // One line per step still open, in each one's own manner.
  const GUIDE = {
    elio: ["剧本我看过了，还差三步。\n先让他们能开口。", "能开口了。\n下一幕，你会打开游戏。", "一切如期。\n去推进一句剧情。"],
    march: ["三步就能开始。\n先让我能开口说话吧。", "可以说话了！\n接下来打开游戏。", "都准备好了！\n去推进一句剧情。"],
  };

  // No story yet: what is left to do, ticked off live as the model answers and the game opens.
  function renderStart(snap) {
    const c = snap.capture;
    const found = c.running && c.state !== "waiting" && c.state !== "stopping";
    const steps = [
      { done: snap.live, name: "接上 AI 模型", note: snap.live ? snap.model : "人物靠它开口，贴一个密钥就行", act: ["去接", openSetup] },
      { done: found, name: "打开《崩坏：星穹铁道》",
        note: found ? "已经找到游戏" : c.running ? "正在等游戏，找到后自动开始记录" : "现在没在记录",
        act: c.running ? null : ["开始记录", () => $("capture").click()] },
      { done: false, name: "推进一句剧情", note: "说话的人会出现在上面，点名字就能聊" },
    ];
    const now = steps.findIndex((s) => !s.done);
    const key = `start|${state.figure}|${steps.map((s) => `${s.done}${s.note}`).join("|")}`;
    if (key === state.threadKey) return;
    state.threadKey = key;
    const list = el("ol");
    list.append(...steps.map((s, i) => {
      const li = el("li", s.done ? "is-done" : i === now ? "is-now" : "");
      const text = el("span");
      text.append(el("b", "", s.name), el("small", "", s.note));
      li.append(el("i", "", s.done ? "✓" : String(i + 1)), text);
      if (!s.done && s.act) {
        const go = el("button", i === now ? "" : "later", s.act[0]);  // one gold button: the step to take now
        go.type = "button";
        go.addEventListener("click", s.act[1]);
        li.append(go);
      }
      return li;
    }));
    // Nothing to connect and no game to open first: what it is like, in two minutes.
    const example = el("div", "start-sample"), about = el("span"), look = el("button", "later", "看看");
    about.append(el("b", "", "先玩一段示例"), el("small", "", "不用密钥也能聊：三月七捡到一封信"));
    look.type = "button";
    look.addEventListener("click", openSample);
    example.append(el("i", "", "▶"), about, look);
    const other = el("p", "start-else", "现在不玩游戏？"), studio = el("button", "", "去工作室写一段原创开局");
    studio.type = "button";
    studio.addEventListener("click", () => api.open_studio());
    other.append(studio);
    // The sticker says how far along things are; the words are this project's, not the game's.
    const guide = el("div", "start-guide"), face = el("img");
    face.src = picture(["", "waiting", "ready"][now]); face.alt = "";
    const say = el("div", "start-say"), pick = el("div", "start-pick");
    pick.setAttribute("role", "group");
    pick.setAttribute("aria-label", "谁来陪你");
    pick.append(...Object.keys(FIGURES).map((name) => {
      const b = el("button", ""), img = el("img");
      b.type = "button";
      b.setAttribute("aria-pressed", String(name === state.figure));
      img.src = picture("", name); img.alt = "";
      b.append(img, el("span", "", FIGURES[name]));
      b.addEventListener("click", () => pickFigure(name));
      return b;
    }));
    say.append(el("p", "", GUIDE[state.figure === "march" ? "march" : "elio"][now]), pick);
    guide.append(face, say);
    const card = el("section", "start");
    card.append(guide, list, example, other, el("p", "note", "非官方同人推演，只用你已经看过的剧情"));
    $("thread").replaceChildren(card);
    $("thread").scrollTop = 0;
  }

  function renderThreadEmpty() {
    const hint = el("p", "hint", "这一刻还没有识别到人物。等有人开口，或者在工作室里手动建立一个开局。");
    fill([hint], false);
  }

  function bubble(who, text, earlier, speaker) {
    const m = el("div", `msg ${who}` + (earlier ? " is-earlier" : ""));
    if (who === "them") {
      const person = speaker ?? (state.actor === GROUP ? "" : state.actor || "");
      const name = el("span", "who-name"), body = el("span", "body", text);
      signed(name, person);
      m.dataset.who = person;
      m.append(name, body);
    } else {
      m.textContent = text;
    }
    return m;
  }

  // ------------------------------------------------------------ sending
  // `again`: the message that failed, sent as it was then (a retry keeps its mode and its person,
  // and leaves alone what is being typed meanwhile).
  async function send(text, again) {
    text = (text ?? $("input").value).trim();
    if (!text || state.request || state.aiming || !state.nodeId) return;
    const cast = (state.snap && state.snap.node && state.snap.node.cast) || [];
    const to = again || route(text);
    if (!to.whatif && !to.actor) { flash("这一刻还没有可以对话的人物。想改写剧情，可以写「如果……」。"); return; }
    state.aiming = true;  // loading the earlier conversation: a second Enter must not send twice
    try {
      // The story has moved on. A rewrite belongs to the moment it was written for, a broken-off
      // round to its scene, and someone who has left can only be asked back there.
      const stays = again && !again.whatif && !again.partly && (again.actor === GROUP ? cast.length > 1 : cast.includes(again.actor));
      if (again && !stays && again.nodeId !== state.nodeId) {
        state.follow = false; state.nodeId = again.nodeId;
        await refresh();
        if (state.nodeId !== again.nodeId) { flash("那一刻的剧情已经删掉了，换一句重新说吧。"); return; }
      }
      await aim(to);
    } finally { state.aiming = false; }
    const whatif = state.whatif, actor = state.actor, nodeId = state.nodeId, group = !whatif && actor === GROUP;
    // The page names the request: its first events can arrive before the call below returns.
    const request = `r${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
    const goesOn = !!(again && again.partly && group);  // the rest of a round some have answered
    const sent = state.lastSent = { text, whatif, actor, nodeId, round: goesOn ? again.round : request };
    state.failure = null;
    state.request = request;
    const thread = $("thread");
    thread.querySelectorAll(".hint, .msg.flash").forEach((n) => n.remove());
    if (again) {  // its place is taken by this try
      const old = thread.querySelector(".msg.is-error");
      if (old && old.previousElementSibling && old.previousElementSibling.matches(".me") && !again.partly) old.previousElementSibling.remove();
      if (old) old.remove();
    }
    if (state.term) closeTerm();  // give the reply the room
    const said = mine(sent);
    const reply = bubble("them", "");
    if (whatif) reply.querySelector(".who-name").textContent = "改写中的分支";
    reply.classList.add("is-streaming");
    reply.dataset.request = request;
    state.streamBody = reply.querySelector(".body");
    waitFor(state.streamBody, whatif ? "正在改写" : (group ? "大家在想" : `${actor}在想`));
    thread.append(...(goesOn ? [reply] : [said, reply]));
    $("panel").classList.remove("is-fresh");
    scrollThread();
    $("send").disabled = true;
    if (!again) $("input").value = "";
    api.release_focus();  // sent: the keyboard (and the game's sound) go back to the game
    let result;
    try {
      result = whatif ? await api.whatif(nodeId, text, request)
        : (group ? await api.ask_group(nodeId, text, request, goesOn ? sent.round : null) : await api.ask(nodeId, actor, text, request));
    } catch (err) {
      result = { ok: false, error: "悬浮助手没有响应，请重试。" };
    }
    if (!result.ok && state.request === request) {
      finish(); said.remove();
      thread.querySelectorAll(`.msg.them[data-request="${request}"]`).forEach((n) => n.remove());
      reply.remove();
      if (again) {  // still not sent: the button stays, and so does what is being typed
        state.failure = { ...again, reason: result.error };
        thread.append(...failureItems());
        scrollThread();
      } else {
        $("input").value = text;
        state.failure = { ...sent, note: result.error };
        flash(result.error);
      }
    }
  }

  // A note under the conversation: it stays until the player sends the next message, so a
  // reason that needs reading is not gone before it is read.
  function flash(message) {
    $("thread").querySelectorAll(".msg.flash").forEach((n) => n.remove());
    $("thread").append(noteItem(message));
    scrollThread();
  }

  function noteItem(message) {
    const note = el("p", "msg system flash", message);
    if (state.sample) note.append(onward());
    return note;
  }

  // Reasoning models think for 10-20 s before the first word; show that the wait is alive.
  function waitFor(body, label) {
    const started = Date.now();
    const tick = () => {
      const seconds = Math.round((Date.now() - started) / 1000);
      body.dataset.wait = seconds >= 3 ? `${label}… ${seconds} 秒` : `${label}…`;
    };
    tick();
    clearInterval(state.waitTimer);
    state.waitTimer = setInterval(tick, 1000);
  }

  function stopWaiting() {
    clearInterval(state.waitTimer);
    state.waitTimer = null;
  }

  function finish() {
    stopWaiting();
    state.request = null;
    $("send").disabled = false;
    const body = state.streamBody;
    state.streamBody = null;
    if (body) body.parentElement.classList.remove("is-streaming");
    return body;
  }

  // ------------------------------------------------------------ screen reads
  // A sticky toast stays until the next one (a read in progress has no fixed length).
  function toast(text, undoNode, sticky) {
    clearTimeout(state.toastTimer);
    $("toast-text").textContent = text;
    $("toast-undo").hidden = !undoNode;
    state.toastNode = undoNode || null;
    $("toast").hidden = false;
    if (!sticky) state.toastTimer = setTimeout(() => { $("toast").hidden = true; }, undoNode ? 12000 : 6000);
  }

  function setReading(busy) {
    state.reading = busy;
    $("read").disabled = busy;
    $("read").classList.toggle("is-busy", busy);
  }

  function showRead(result) {
    if (!result.ok) { toast(result.error); return; }
    const lines = result.text.split("\n").length;
    toast(`读到 ${lines} 行画面文字，已存入剧情`, result.node);
    state.follow = true; state.threadKey = "";
    refresh();
  }

  async function readScreen() {
    if (state.reading) return;
    setReading(true);
    toast("正在读取画面…", null, true);
    let result;
    try {
      result = await api.read_screen();
    } catch (err) {
      result = { ok: false, error: "悬浮助手没有响应，请重试。" };
    } finally {
      setReading(false);
    }
    showRead(result);
  }

  async function undoRead() {
    const node = state.toastNode;
    if (!node) return;
    const result = await api.undo_read(node);
    toast(result.ok ? "已撤销这次读到的画面" : result.error);
    if (result.ok) { state.threadKey = ""; refresh(); }
  }

  window.overlay = {
    receive(kind, request, payload) {
      if (kind === "mode") { setMode(payload.expanded); return; }
      if (kind === "screen") { showRead(payload); return; }  // read with the hotkey in game
      if (request !== state.request) return;
      if (kind === "speaker") { nextSpeaker(payload); return; }
      if (kind === "said") { closeReply(payload.name, payload.answer); return; }
      if (kind === "chunk" && state.streamBody) {
        stopWaiting();
        state.streamBody.textContent += payload;
        scrollThread();
      } else if (kind === "done") {
        const body = finish();
        if (payload.group) {
          // The round is already on screen; if the page moved on meanwhile, the next render reloads.
        } else if (payload.node) {          // a what-if fork: continue the story from there
          state.follow = false; state.nodeId = payload.node; state.whatif = false; syncComposer();
          state.threadKey = "";
          refresh();
        } else if (body) {
          body.textContent = payload.answer;
        }
        state.moved = 0;  // a fresh reply gets read before the panel steps aside
        if (!state.expanded) orbBadge("ready");  // a reply is waiting
      } else if (kind === "error") {
        // In a group round the failing reply may not have opened yet: keep the finished ones.
        const open = state.streamBody && state.streamBody.parentElement.classList.contains("is-streaming");
        const lastSent = state.lastSent;
        const body = finish();
        if (!state.expanded) orbBadge("ready");  // what went wrong is waiting to be read
        if (body && open && lastSent) {
          const msg = body.parentElement, before = msg.previousElementSibling;
          // Someone in the round has answered already: that much is saved with the question.
          const partly = !(before && before.classList.contains("me"));
          state.failure = { ...lastSent, reason: payload, partly };
          const items = failureItems();
          if (!items.length) { msg.classList.add("is-error"); body.textContent = payload; return; }  // turned to someone else meanwhile
          if (!partly) before.remove();
          msg.replaceWith(...items);
          scrollThread();  // the reason and its button in view
        } else flash(payload);
      }
    },
  };

  // A group round: one bubble per person, opened by "speaker" and closed by "said".
  function nextSpeaker(name) {
    let body = state.streamBody;
    if (!body || body.textContent) {  // the previous person has finished: open a new bubble
      const reply = bubble("them", "", false, name);
      reply.classList.add("is-streaming");
      reply.dataset.request = state.request;
      $("thread").append(reply);
      body = state.streamBody = reply.querySelector(".body");
    }
    const m = body.parentElement;
    m.dataset.who = name;
    signed(m.querySelector(".who-name"), name);
    waitFor(body, `${name}在想`);
    scrollThread();
  }

  function closeReply(name, answer) {
    const body = state.streamBody;
    if (!body) return;
    stopWaiting();
    body.textContent = answer;
    body.parentElement.classList.remove("is-streaming");
  }

  function syncComposer() {
    // Leaving "what if": a suggestion we typed must not go out as a chat message.
    if (!state.whatif && state.prefill && $("input").value === state.prefill) $("input").value = "";
    if (!state.whatif) state.prefill = null;
    $("whatif-toggle").setAttribute("aria-pressed", String(state.whatif));
    $("composer").classList.toggle("is-whatif", state.whatif);
    $("send").title = state.whatif ? "写下这个如果" : "发送";
    $("send").setAttribute("aria-label", $("send").title);
    $("quick").replaceChildren(...suggestions().map((q) => {
      const b = el("button", "", q);
      b.type = "button";
      b.addEventListener("click", () => {
        if (state.whatif && !state.sample) startWhatif(q); else send(q);
      });
      return b;
    }));
  }

  // At a choice the game offered, the replies not taken come first. The example has its own questions.
  function suggestions() {
    const node = state.snap && state.snap.node;
    if (state.sample) return node ? state.sample.ready(node.id, state.whatif ? null : state.actor) : [];
    if (!state.whatif) return state.actor === GROUP ? GROUP_QUICK : QUICK;
    return [...((node && node.options) || []).map((o) => `如果我当时回答「${o}」`), ...WHATIF_QUICK].slice(0, 3);
  }

  // ------------------------------------------------------------ wiring
  function wire() {
    setupOrb();
    $("composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
    $("input").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") { if (!$("menu").hidden) openMenu(false); else if (state.setup) closeSetup(); else api.collapse(); }
      const typing = e.target.closest && e.target.closest("textarea, input");
      if (!typing && (e.key === "ArrowLeft" || e.key === "ArrowRight")) { e.preventDefault(); step(e.key === "ArrowLeft" ? -1 : 1); }
    });
    $("collapse").addEventListener("click", () => api.collapse());
    $("figure").addEventListener("click", () => pickFigure(otherFigure()));
    $("perch").addEventListener("click", async () => {
      const on = await api.set_perch($("perch").getAttribute("aria-checked") !== "true");
      $("perch").setAttribute("aria-checked", String(!!on));
      toast(on ? `剧情对话时，${figureName()}会趴在名字下面那条线上；也可以直接拖到线的另一头。` : `${figureName()}回到自己的位置，不再趴到对话线上。`);
    });
    $("orb").addEventListener("contextmenu", (e) => { e.preventDefault(); pickFigure(otherFigure()); });
    $("studio").addEventListener("click", () => api.open_studio());
    $("theme").addEventListener("click", () => {
      const theme = document.documentElement.dataset.theme === "dark" ? "light" : "dark";
      state.theming = true;  // a snapshot taken before the choice must not undo it
      showTheme(theme);
      api.set_theme(theme).finally(() => { state.theming = false; });
    });
    $("more").addEventListener("click", () => openMenu($("menu").hidden));
    $("menu").addEventListener("click", (e) => { if (!e.target.closest("#quit")) openMenu(false); });  // closing the assistant asks once more, in place
    document.addEventListener("pointerdown", (e) => { if (!e.target.closest("#menu, #more")) openMenu(false); });
    $("read").addEventListener("click", readScreen);
    setupGrip();
    // Touching the panel means the player is here: it stays open. Letting go anywhere but
    // the text box (or a button that fills it) hands the keyboard straight back to the game.
    document.addEventListener("pointerdown", () => { state.moved = 0; }, true);
    document.addEventListener("pointerup", (e) => {
      if (!e.target.closest("textarea, input, .grip, .whatif-toggle, .untaken button")) api.release_focus();
    });
    $("input").addEventListener("input", () => { state.moved = 0; });
    $("toast-undo").addEventListener("click", undoRead);
    let armed = null;
    $("quit").addEventListener("click", () => {
      const quit = $("quit");
      if (armed) { api.quit(); return; }
      quit.classList.add("is-armed"); $("quit-text").textContent = "再点一次关闭，记录会一起停止";
      armed = setTimeout(() => { armed = null; quit.classList.remove("is-armed"); $("quit-text").textContent = "关闭悬浮助手"; }, 2500);
    });
    $("capture").addEventListener("click", async () => {
      const r = await api.toggle_capture();
      if (!r.ok) flash(r.error);
      refresh();
    });
    $("api-key").addEventListener("input", keyChanged);
    $("base-url").addEventListener("change", lookForModels);
    $("key-page").addEventListener("click", () => state.setup && api.open_key_page(state.setup.provider));
    $("setup-connect").addEventListener("click", connectModel);
    $("setup-skip").addEventListener("click", () => {
      const nothing = state.snap && !state.snap.live && !state.snap.node;
      if (!(state.snap && state.snap.live)) api.model_setup(true);
      closeSetup();
      if (nothing) openSample();  // "看看样子": there is no story of the player's own to look at yet
    });
    $("sample-exit").addEventListener("click", leaveSample);
    for (const id of ["api-key", "model-name", "base-url"]) {
      $(id).addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) { e.preventDefault(); connectModel(); } });
    }
    $("prev").addEventListener("click", () => step(-1));
    $("next").addEventListener("click", () => step(1));
    $("follow").addEventListener("click", () => {
      if (state.sample) { advance(); return; }
      state.follow = !state.follow;
      if (state.follow) state.nodeId = null;
      refresh();
    });
    $("whatif-toggle").addEventListener("click", () => {
      state.whatif = !state.whatif; syncComposer(); state.threadKey = ""; refresh(); $("input").focus();
    });
    syncComposer();
  }

  // Walk the captured lines; stepping onto the newest line resumes following the game.
  function step(direction) {
    const node = state.snap && state.snap.node;
    const target = node && (direction < 0 ? node.prev : node.next);
    if (!target) { if (direction > 0 && state.sample && state.follow && !state.sample.last()) advance(); return; }
    state.follow = target === state.snap.latest;
    state.nodeId = state.follow ? null : target;
    refresh();
  }

  function loop() {
    refresh().catch(() => {}).finally(() => setTimeout(loop, state.expanded || (state.snap && state.snap.perch) ? 1000 : 2000));
  }

  // On the website the page around the panel plays the game's part: it shows the line, a click on it plays on.
  if (WEB) {
    load("sample.js").then(() => load("sample_api.js")).then(() => {
      document.documentElement.dataset.web = "";
      api = window.webApi();
      wire();
      openSample();
      setMode(true);
      loop();
      window.addEventListener("message", (e) => {
        if (e.source === window.parent && e.origin === location.origin && e.data.next) advance();
      });
    });
  }

  window.addEventListener("pywebviewready", () => {
    api = window.pywebview.api;
    wire();
    // First launch opens the panel from Python, maybe before this page could hear it.
    api.snapshot(null, true).then((snap) => { if (snap.expanded && !state.expanded) setMode(true); }).catch(() => {});
    loop();
  });
})();
