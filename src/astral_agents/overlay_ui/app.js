// 悬浮助手 page logic. All data comes from Python through window.pywebview.api;
// streamed replies come back through window.overlay.receive(kind, request, payload).
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const QUICK = ["你在想什么？", "怎么看刚才的事？", "我站你这边呢？"];
  const WHATIF_QUICK = ["如果我当场拦住了TA", "如果这句话没说出口", "如果我们晚到一步"];
  const GROUP = "大家";  // the cast chip that talks to everyone in the scene at once
  const GROUP_QUICK = ["你们怎么看刚才的事？", "接下来该怎么办？", "你们谁同意我？"];
  const SCREEN = "画面文字";  // overlay.py names screen reads this way
  const state = {
    snap: null, follow: true, nodeId: null, actor: null, whatif: false,
    request: null, streamBody: null, threadKey: "", lastLatest: undefined, expanded: false,
  };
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

  // ------------------------------------------------------------ voice
  // Replies read aloud by a system voice (Web Speech API: offline, nothing leaves the
  // machine), so the eyes can stay on the game. A generic voice on purpose: cloning
  // the cast's voice actors is not ours to do.
  const speech = { voice: null, auto: localStorage.getItem("wf-voice-auto") === "1", button: null };

  function pickVoice() {
    const all = window.speechSynthesis ? speechSynthesis.getVoices() : [];
    const zh = all.filter((v) => /^zh[-_](CN|Hans)/i.test(v.lang));
    speech.voice = zh.find((v) => /Xiaoxiao|Xiaoyi|Natural/i.test(v.name)) || zh.find((v) => /Huihui|Yaoyao/i.test(v.name)) || zh[0] || null;
    const toggle = $("voice");
    toggle.hidden = !speech.voice;
    toggle.setAttribute("aria-pressed", String(speech.auto));
    if (speech.voice) toggle.title = `${speech.auto ? "自动朗读已开" : "自动朗读已关"}：新回复用系统语音读出来（${speech.voice.name.replace(/^Microsoft\s+/, "").replace(/\s+-.*$/, "")}）`;
    document.querySelectorAll(".say").forEach((b) => { b.hidden = !speech.voice; });
  }

  // Stage directions in brackets are acted, not said.
  const spoken = (text) => text.replace(/（[^）]*）|\([^)]*\)/g, " ").replace(/\s+/g, " ").trim();

  function release() {
    if (speech.button) { speech.button.textContent = "朗读"; speech.button.classList.remove("is-on"); }
    speech.button = null;
  }

  function quiet() {
    if (window.speechSynthesis) speechSynthesis.cancel();
    release();
  }

  function mark(button) {
    release();
    speech.button = button;
    button.textContent = "停止"; button.classList.add("is-on");
  }

  // One system voice for everyone, so each person gets a slightly different pitch:
  // in a group reply you can still hear who is talking.
  function utter(text, button, name) {
    const words = spoken(text);
    if (!speech.voice || !words) return;
    const u = new SpeechSynthesisUtterance(words);
    u.voice = speech.voice; u.lang = speech.voice.lang; u.rate = 1.08;
    u.pitch = name ? 0.9 + (hue(name) % 21) / 100 : 1;
    u.onstart = () => mark(button);
    u.onend = u.onerror = () => { if (speech.button === button) release(); };
    speechSynthesis.speak(u);  // queued behind whatever is still being read
  }

  function say(text, button, name) {
    const again = speech.button === button;
    quiet();
    if (!again) utter(text, button, name);  // a second press stops it
  }

  function sayButton(read, name) {
    const b = el("button", "say", "朗读");
    b.type = "button"; b.hidden = !speech.voice;
    b.addEventListener("click", () => say(read(), b, name));
    return b;
  }

  // ------------------------------------------------------------ orb
  function setupOrb() {
    const orb = $("orb");
    let start = null, moved = false, frame = 0, last = null;
    orb.addEventListener("pointerdown", (e) => {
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
      api.drag_end();
      if (!moved) api.toggle_panel();
    };
    orb.addEventListener("pointerup", end);
    orb.addEventListener("pointercancel", end);
    orb.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); api.toggle_panel(); } });
  }

  function setMode(expanded) {
    state.expanded = expanded;
    document.documentElement.className = expanded ? "is-panel" : "is-orb";
    if (expanded) {
      $("orb").querySelector(".orb-badge").hidden = true;
      refresh().then(() => $("input").focus());
    }
  }

  // ------------------------------------------------------------ polling
  async function refresh() {
    // The collapsed orb only needs capture state; skip building the scene while the game runs.
    const brief = !state.expanded;
    const snap = await api.snapshot(state.follow ? null : state.nodeId, brief);
    if (brief && state.expanded) return;  // the panel opened meanwhile; a full refresh is on its way
    state.snap = snap;
    renderCapture(snap.capture);
    const latest = snap.latest;
    if (state.lastLatest !== undefined && latest && latest !== state.lastLatest && !state.expanded) {
      const orb = $("orb");
      orb.querySelector(".orb-badge").hidden = false;
      orb.classList.remove("is-new"); void orb.offsetWidth; orb.classList.add("is-new");
    }
    state.lastLatest = latest;
    if (state.expanded) renderPanel(snap);
  }

  function renderCapture(c) {
    const state_ = c.running ? c.state : (c.error ? "error" : "stopped");
    $("orb").dataset.state = state_;
    const button = $("capture");
    button.dataset.state = state_;
    let text;
    if (c.elsewhere) text = `${c.elsewhere}正在采集`;
    else if (!c.running) text = c.error ? "采集出错，点此重试" : (c.configured ? "未采集，点此开始" : "先设置字幕区域");
    else if (c.state === "paused") text = `已暂停：被「${c.blocker}」挡住`;
    else if (c.state === "stopping") text = "正在收尾" + (c.backlog ? `，还有 ${c.backlog} 帧在识别` : "…");
    else text = `采集中，已存 ${c.saved} 句` + (c.backlog > 1 ? `，还有 ${c.backlog} 帧在识别` : "");
    button.querySelector("span").textContent = text;
    button.title = c.error || (c.state === "paused" && c.running
      ? `字幕区域被「${c.blocker}」挡住，切回游戏后会自动继续。点击停止采集`
      : (c.running ? "点击停止采集" : "点击开始采集游戏字幕"));
  }

  function renderPanel(snap) {
    const node = snap.node;
    const moment = $("moment");
    const options = (node && node.options) || [];
    moment.classList.toggle("is-empty", !node);
    moment.classList.toggle("is-fork", !!node && node.kind !== "capture");
    moment.classList.toggle("is-screen", !!node && node.kind === "capture" && node.speaker === SCREEN);
    moment.classList.toggle("is-choice", options.length > 0);
    renderUntaken(options);
    $("follow").setAttribute("aria-pressed", String(state.follow));
    $("follow").textContent = state.follow ? "跟随游戏" : "回到游戏进度";
    if (!node) {
      $("speaker").textContent = "";
      $("line").textContent = snap.capture.configured
        ? "还没有捕捉到台词。开始采集后，游戏里的对白会出现在这里。"
        : "先在工作室里框选字幕区域，再回来开始采集。";
      $("whatif-toggle").hidden = true;
      $("prev").disabled = $("next").disabled = true;
      renderCast([]);
      renderTerms([]);
      renderThreadEmpty(snap);
      return;
    }
    $("whatif-toggle").hidden = false;
    $("prev").disabled = !node.prev;
    $("next").disabled = !node.next;
    state.nodeId = node.id;
    $("speaker").textContent = node.kind === "capture" ? node.speaker : node.title;
    $("line").textContent = node.line;
    const keep = state.actor === GROUP ? node.cast.length > 1 : node.cast.includes(state.actor);
    if (!keep) state.actor = node.cast[0] || null;
    renderCast(node.cast, node.speaker);
    renderTerms(node.terms || []);
    if (options.join("|") !== state.optionsKey) { state.optionsKey = options.join("|"); syncComposer(); }
    const key = `${node.id}|${state.actor}|${state.whatif}`;
    if (key !== state.threadKey && !state.request) { state.threadKey = key; loadThread(); }
    $("input").placeholder = state.whatif ? "如果……写下这一刻不一样的地方" :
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
      b.addEventListener("click", () => startWhatif(`如果我当时回答「${o}」`));
      return b;
    }));
  }

  function startWhatif(text) {
    if (!state.whatif) { state.whatif = true; syncComposer(); state.threadKey = ""; refresh(); }
    $("input").value = state.prefill = text;
    $("input").focus();
  }

  // 智库: names and terms in this line, already filtered to the player's progress.
  function renderTerms(terms) {
    const key = terms.map((t) => t.name).join("|");
    if (key === state.termsKey) return;
    state.termsKey = key;
    state.term = null;
    $("term-note").hidden = true;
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
    const nav = $("cast");
    nav.replaceChildren(...names.map((name) => {
      const b = el("button", "who" + (name === speaker ? " is-speaking" : ""));
      b.type = "button";
      b.style.setProperty("--hue", hue(name));
      b.setAttribute("aria-pressed", String(name === state.actor));
      b.append(el("b", "", [...name.replace(/^@/, "")][0] || "?"), el("span", "", name));
      b.addEventListener("click", () => { state.actor = name; state.whatif = false; syncComposer(); refresh(); });
      return b;
    }));
    if (names.length > 1) {
      const all = el("button", "who is-group");
      all.type = "button";
      all.title = `对在场的人一起说，最多 3 人轮流回应：${names.slice(0, 3).join("、")}`;
      all.setAttribute("aria-pressed", String(state.actor === GROUP));
      all.append(el("b", "", "众"), el("span", "", GROUP));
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
    const node = state.snap.node;
    for (const para of story.split(/\n+/)) if (para.trim()) card.append(el("p", "", para.trim()));
    // After the last line, where a reader ends up: share it or hear it again.
    const tools = el("div", "story-tools");
    tools.append(keepButton({ title: node.title, premise: node.line, story }), sayButton(() => story));
    card.append(tools);
    return card;
  }

  // A share card: drawn by card.js from text only, saved to Pictures and, where the
  // page may, also put on the clipboard so it pastes straight into a chat.
  function keepButton(card) {
    const b = el("button", "keep", "存成图片");
    b.type = "button";
    b.title = "把这段分支故事画成一张图：存到「图片\\WhatIfStarRail」，并复制到剪贴板";
    b.addEventListener("click", async () => {
      if (b.disabled) return;
      b.disabled = true; b.textContent = "正在画…";
      try {
        const canvas = await window.shareCard.draw(card);
        const saved = await api.save_card(canvas.toDataURL("image/png"), card.title);
        let copied = false;
        try {
          const blob = await new Promise((done) => canvas.toBlob(done, "image/png"));
          await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
          copied = true;
        } catch (err) { /* no clipboard access: the saved file is enough */ }
        flash(saved.ok ? `已存到 ${saved.path}` + (copied ? "，也复制到了剪贴板，可以直接粘贴发送" : "") : saved.error);
      } catch (err) {
        flash("分享卡没有画出来，请重试。");
      } finally {
        b.disabled = false; b.textContent = "存成图片";
      }
    });
    return b;
  }

  async function loadThread() {
    const thread = $("thread");
    if (state.whatif) {
      const card = storyCard();
      thread.replaceChildren(...[card, el("p", "hint", card
        ? "接着这条分支再写一个「如果」，会从这里继续分出新的分支。"
        : "写下一件和原剧情不一样的事，模型会把它当作已经发生，写出接下来的情节，并保存为新的分支。原来的剧情不会被改动。")].filter(Boolean));
      thread.scrollTop = 0;
      return;
    }
    if (!state.actor) { renderThreadEmpty(state.snap); return; }
    if (state.actor === GROUP) { loadGroupThread(); return; }
    const key = state.threadKey;
    const chats = await api.chats(state.nodeId, state.actor);
    if (key !== state.threadKey) return;  // the scene, person or mode changed while loading
    if (state.request) { state.threadKey = ""; return; }  // a reply started; reload once it is done
    const items = leadItems(!chats.length);
    if (!chats.length) items.push(el("p", "hint", `和${state.actor}聊聊这一刻吧。TA 只知道这条分支里已经发生的事。`));
    for (const c of chats) {
      items.push(bubble("me", c.q, !c.here));
      items.push(bubble("them", c.a, !c.here));
    }
    thread.replaceChildren(...items);
    if (!chats.length) thread.scrollTop = 0;  // a story or recap is read from its start
    else scrollThread();
  }

  // What opens a conversation: the offline notice, the branch story, and (before the
  // first message) the recap of what came before.
  function leadItems(fresh) {
    const items = [];
    if (state.snap && !state.snap.live) {
      items.push(el("p", "msg system", "没有连接模型，回复只是离线示意。可以在工作室的「连接与设置」里配置。"));
    }
    const card = storyCard();
    if (card) items.push(card);
    const recap = state.snap && state.snap.node && state.snap.node.recap;
    if (fresh && recap && !card) items.push(recapCard(recap));
    return items;
  }

  async function loadGroupThread() {
    const thread = $("thread"), key = state.threadKey;
    const rounds = await api.group_chats(state.nodeId);
    if (key !== state.threadKey) return;
    if (state.request) { state.threadKey = ""; return; }
    const items = leadItems(!rounds.length);
    if (!rounds.length) {
      items.push(el("p", "hint", "对在场的人一起说一句：最多三个人轮流回应，后说的人会接前面的话。点名谁，谁就先开口。"));
    }
    for (const r of rounds) {
      items.push(bubble("me", r.q, !r.here));
      for (const reply of r.replies) items.push(bubble("them", reply.a, !r.here, reply.who));
    }
    thread.replaceChildren(...items);
    if (rounds.length) scrollThread(); else thread.scrollTop = 0;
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

  function renderThreadEmpty(snap) {
    const hint = el("p", "hint");
    if (snap && !snap.capture.configured) {
      hint.append("字幕区域还没设置。");
      const go = el("button", "", "打开工作室设置");
      go.type = "button"; go.addEventListener("click", () => api.open_studio());
      hint.append(go);
    } else {
      hint.textContent = "这一刻还没有识别到人物。等有人开口，或者在工作室里手动建立一个开局。";
    }
    $("thread").replaceChildren(hint);
  }

  function bubble(who, text, earlier, speaker) {
    const m = el("div", `msg ${who}` + (earlier ? " is-earlier" : ""));
    if (who === "them") {
      const person = speaker ?? (state.actor === GROUP ? "" : state.actor || "");
      const name = el("span", "who-name", person), body = el("span", "body", text);
      m.dataset.who = person;
      if (text) name.append(sayButton(() => body.textContent, person));
      m.append(name, body);
    } else {
      m.textContent = text;
    }
    return m;
  }

  // ------------------------------------------------------------ sending
  async function send(text) {
    text = (text ?? $("input").value).trim();
    if (!text || state.request || !state.nodeId) return;
    const whatif = state.whatif, actor = state.actor, nodeId = state.nodeId, group = !whatif && actor === GROUP;
    // The page names the request: its first events can arrive before the call below returns.
    const request = `r${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
    state.request = request;
    const thread = $("thread");
    thread.querySelectorAll(".hint").forEach((n) => n.remove());
    if (state.term) closeTerm();  // give the reply the room
    const mine = bubble("me", whatif && !text.startsWith("如果") ? `如果：${text}` : text);
    mine.classList.toggle("is-whatif", whatif);
    quiet();  // a new question: the last answer has had its turn
    const reply = bubble("them", "");
    if (whatif) reply.querySelector(".who-name").textContent = "改写中的分支";
    reply.classList.add("is-streaming");
    reply.dataset.request = request;
    state.streamBody = reply.querySelector(".body");
    waitFor(state.streamBody, whatif ? "正在改写" : (group ? "大家在想" : `${actor}在想`));
    thread.append(mine, reply);
    scrollThread();
    $("send").disabled = true;
    $("input").value = "";
    let result;
    try {
      result = whatif ? await api.whatif(nodeId, text, request)
        : (group ? await api.ask_group(nodeId, text, request) : await api.ask(nodeId, actor, text, request));
    } catch (err) {
      result = { ok: false, error: "悬浮助手没有响应，请重试。" };
    }
    if (!result.ok && state.request === request) {
      finish(); mine.remove();
      thread.querySelectorAll(`.msg.them[data-request="${request}"]`).forEach((n) => n.remove());
      reply.remove();
      $("input").value = text;
      flash(result.error);
    }
  }

  function flash(message) {
    const note = el("p", "msg system", message);
    $("thread").append(note);
    scrollThread();
    setTimeout(() => note.remove(), 4000);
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
          const say = sayButton(() => body.textContent);
          body.parentElement.querySelector(".who-name").append(say);
          if (speech.auto && speech.voice) say.click();
        }
      } else if (kind === "error") {
        // In a group round the failing reply may not have opened yet: keep the finished ones.
        const open = state.streamBody && state.streamBody.parentElement.classList.contains("is-streaming");
        const body = finish();
        if (body && open) { body.parentElement.classList.add("is-error"); body.textContent = payload; }
        else flash(payload);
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
    m.querySelector(".who-name").textContent = name;
    waitFor(body, `${name}在想`);
    scrollThread();
  }

  function closeReply(name, answer) {
    const body = state.streamBody;
    if (!body) return;
    stopWaiting();
    body.textContent = answer;
    body.parentElement.classList.remove("is-streaming");
    const say = sayButton(() => body.textContent, name);
    body.parentElement.querySelector(".who-name").append(say);
    if (speech.auto && speech.voice) utter(answer, say, name);  // read each one as it lands, in turn
  }

  function syncComposer() {
    // Leaving "what if": a suggestion we typed must not go out as a chat message.
    if (!state.whatif && state.prefill && $("input").value === state.prefill) $("input").value = "";
    if (!state.whatif) state.prefill = null;
    $("whatif-toggle").setAttribute("aria-pressed", String(state.whatif));
    $("composer").classList.toggle("is-whatif", state.whatif);
    $("send").textContent = state.whatif ? "写下这个如果" : "发送";
    const quick = $("quick");
    // At a choice the game offered, the replies not taken come first.
    const taken = (state.snap && state.snap.node && state.snap.node.options) || [];
    const whatifs = [...taken.map((o) => `如果我当时回答「${o}」`), ...WHATIF_QUICK].slice(0, 3);
    const chat = state.actor === GROUP ? GROUP_QUICK : QUICK;
    quick.replaceChildren(...(state.whatif ? whatifs : chat).map((q) => {
      const b = el("button", "", q);
      b.type = "button";
      b.addEventListener("click", () => {
        if (state.whatif) startWhatif(q); else send(q);
      });
      return b;
    }));
  }

  // ------------------------------------------------------------ wiring
  function wire() {
    setupOrb();
    $("composer").addEventListener("submit", (e) => { e.preventDefault(); send(); });
    $("input").addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); send(); }
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") api.collapse();
      const typing = e.target.closest && e.target.closest("textarea, input");
      if (!typing && (e.key === "ArrowLeft" || e.key === "ArrowRight")) { e.preventDefault(); step(e.key === "ArrowLeft" ? -1 : 1); }
    });
    $("collapse").addEventListener("click", () => api.collapse());
    $("studio").addEventListener("click", () => api.open_studio());
    $("read").addEventListener("click", readScreen);
    $("voice").addEventListener("click", () => {
      speech.auto = !speech.auto;
      localStorage.setItem("wf-voice-auto", speech.auto ? "1" : "0");
      if (!speech.auto) quiet();
      pickVoice();
    });
    if (window.speechSynthesis) speechSynthesis.addEventListener("voiceschanged", pickVoice);  // voices load late
    pickVoice();
    $("toast-undo").addEventListener("click", undoRead);
    let armed = null;
    $("quit").addEventListener("click", () => {
      const quit = $("quit");
      if (armed) { api.quit(); return; }
      quit.classList.add("is-armed"); quit.title = "再点一次关闭（采集会一起停止）";
      armed = setTimeout(() => { armed = null; quit.classList.remove("is-armed"); quit.title = "关闭悬浮助手"; }, 2500);
    });
    $("capture").addEventListener("click", async () => {
      const c = state.snap && state.snap.capture;
      if (c && !c.configured && !c.running) { api.open_studio(); return; }
      const r = await api.toggle_capture();
      if (!r.ok) flash(r.error);
      refresh();
    });
    $("prev").addEventListener("click", () => step(-1));
    $("next").addEventListener("click", () => step(1));
    $("follow").addEventListener("click", () => {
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
    if (!target) return;
    state.follow = target === state.snap.latest;
    state.nodeId = state.follow ? null : target;
    refresh();
  }

  function loop() {
    refresh().catch(() => {}).finally(() => setTimeout(loop, state.expanded ? 1000 : 2000));
  }

  window.addEventListener("pywebviewready", () => {
    api = window.pywebview.api;
    wire();
    loop();
  });
})();
