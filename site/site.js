// The page around the panel. On the first screen it plays the game's part: it says the line the panel is at
// (panel/sample.js, the same file the panel reads), and a click on the picture plays on. The panel tells it
// what the program would have done with its window: collapse, change the sticker (webApi in sample_api.js).
(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const still = matchMedia("(prefers-reduced-motion: reduce)"), stacked = matchMedia("(max-width: 899px)");
  const stage = $("stage"), panel = $("panel"), sticker = $("sticker");
  const { order, nodes } = window.SAMPLE;

  // ------------------------------------------------------------ the line being said
  // All of it is laid out from the start, so that the centred text stays where it is while it is typed.
  let typing = 0, at = "";
  function say(id) {
    const { speaker, line } = nodes[id], shown = document.createElement("span"), rest = document.createElement("span");
    rest.className = "rest";
    at = id;
    clearInterval(typing);
    $("who").textContent = speaker;
    $("said").replaceChildren(shown, rest);
    const show = (n) => { shown.textContent = line.slice(0, n); rest.textContent = line.slice(n); };
    let n = still.matches ? line.length : 0;
    show(n);
    typing = n < line.length ? setInterval(() => { show(++n); if (n === line.length) said(); }, 36) : 0;
    if (!typing) said();
  }
  function said() {
    clearInterval(typing);
    typing = 0;
    $("said").replaceChildren(nodes[at].line);
    if (heard && !met) setTimeout(() => { if (!met) open(true); }, 500);
  }

  // ------------------------------------------------------------ the picture
  // The letter lies there closed, then open; in the last line the train arrives.
  const PICTURES = [["s1", 1], ["s6", 2], ["s8", 3]];
  const pictures = { 1: $("scenes").firstElementChild };
  function picture(n) {
    if (!pictures[n]) {
      const img = new Image();
      Object.assign(img, { alt: "", sizes: pictures[1].sizes, srcset: `img/scene-${n}-s.webp 1280w, img/scene-${n}.webp 2560w` });
      pictures[n] = img;
      $("scenes").append(img);
    }
    return pictures[n];
  }
  function look(id) {
    const now = order.indexOf(id);
    const n = PICTURES.findLast(([from]) => order.indexOf(from) <= now)[1];
    const next = picture(n);
    if (n < PICTURES.length) picture(n + 1);  // ready before it is wanted
    next.decode().catch(() => {}).then(() => {
      if (at !== id) return;
      for (const img of Object.values(pictures)) img.classList.toggle("on", img === next);
    });
  }

  // ------------------------------------------------------------ the panel
  let heard = false;  // the panel has loaded and said where the story is
  let met = false;    // it has been open once
  function open(on) {
    met = true;
    stage.classList.toggle("open", on);
    sticker.disabled = on;
    panel.inert = !on;
  }
  function play() {
    if (typing) { said(); return; }
    if (!heard) return;
    stage.classList.add("played-on");
    panel.contentWindow.postMessage({ next: true }, location.origin);
  }
  addEventListener("message", (e) => {
    if (e.source !== panel.contentWindow || e.origin !== location.origin) return;
    const { moment, collapse, figure, theme, install } = e.data;
    if (theme) panel.style.colorScheme = theme;  // an iframe is see-through only in its page's own scheme
    // A "what if" changes nothing here: in the game, too, the story stays what it was.
    if (moment && order.includes(moment) && (moment !== at || !heard)) {
      const first = !heard;
      heard = true;
      if (!first || moment !== order[0]) { say(moment); look(moment); }
      else if (stacked.matches || still.matches) open(true);
      else if (!typing) said();
    }
    if (collapse) { open(false); sticker.focus({ preventScroll: !stacked.matches }); }  // above the panel on a phone: go to it
    if (figure) dress(figure);
    if (install) $("install").scrollIntoView();
  });
  stage.addEventListener("click", (e) => {
    const on = e.target.closest("a, button, header");
    if (on && on !== $("line")) return;
    play();
  });
  sticker.addEventListener("click", () => { open(true); panel.focus(); });
  sticker.disabled = false;
  say(order[0]);
  panel.src = "panel/index.html?try";  // from here: named in the page it could be ready, and say so, before anyone listens

  // ------------------------------------------------------------ the two stickers
  const NAMES = { elio: "艾利欧", march: "三月七" };
  function dress(figure) {
    for (const img of document.querySelectorAll("[data-pose]")) img.src = `panel/${figure}${img.dataset.pose}.webp`;
    $("swap").textContent = `换成${figure === "elio" ? NAMES.march : NAMES.elio}`;
    $("swap").dataset.next = figure === "elio" ? "march" : "elio";
  }
  $("swap").addEventListener("click", () => dress($("swap").dataset.next || "march"));

  // ------------------------------------------------------------ taking it home
  const tell = (text) => { $("status").textContent = text; };
  async function copy(code, button) {
    try {
      await navigator.clipboard.writeText(code.textContent);
      tell("已复制。到 PowerShell 里点右键，或者按 Ctrl+V 粘贴。");
      button.textContent = "已复制";
      setTimeout(() => { button.textContent = "复制"; }, 2400);
    } catch {
      getSelection().selectAllChildren(code);
      tell("没能自动复制，这一行已经选中，按 Ctrl+C。");
    }
  }
  if ("commandForElement" in HTMLButtonElement.prototype) {
    addEventListener("command", (e) => { if (e.command === "--copy") copy(e.target, e.source); }, true);  // does not bubble
  } else {
    for (const button of document.querySelectorAll(".copy")) {
      button.addEventListener("click", () => copy($(button.getAttribute("commandfor")), button));
    }
  }
  $("send").addEventListener("click", async () => {
    const url = document.querySelector("link[rel=canonical]").href;
    try {
      if (navigator.share) { await navigator.share({ title: "星铁如果说", url }); return; }
      await navigator.clipboard.writeText(url);
      tell("网址已复制，发给电脑上的自己就行。");
    } catch (e) {
      if (e.name !== "AbortError") tell(`在电脑上打开这个网址：${url}`);
    }
  });
})();
