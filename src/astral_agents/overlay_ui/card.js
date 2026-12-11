// 分享卡 · a "what if" branch drawn as one image to send to friends.
// Drawn from text only (never a game frame, so no UID can slip in) and carries no
// captured subtitles: the branch title, its premise and the generated story, plus
// the unofficial-fan-work notice. Light paper, because it is read on phones in chat apps.
// The one bold element is the fork glyph at the top: the original story runs on in
// grey, the branch bends away in lilac and ends in the orb's four-point star.
(() => {
  "use strict";
  const W = 1080, M = 96, TEXT = W - 2 * M, MAX_H = 4200;
  const C = {
    paper: "#f6f5fb", ink: "#1f2342", body: "#30354f", muted: "#6d7192", rule: "#dcd8ea",
    main: "#c5c2d6", lilac: "#7a66c9", lilacSoft: "#e9e4fa",
  };
  const SERIF = '"Noto Serif SC", "Source Han Serif SC", "Songti SC", "STZhongsong", "SimSun", serif';
  const SANS = '"HarmonyOS Sans SC", "Microsoft YaHei UI", "PingFang SC", "MiSans", sans-serif';
  // Chinese line breaking: closing marks never start a line (they hang at the end of
  // the previous one), opening marks never end one.
  const NO_START = new Set("，。、；：？！…）》」』”’,.;:?!)%");
  const NO_END = new Set("（《「『“‘(");

  function wrap(ctx, text, width, indent = 0) {
    const lines = [];
    let line = "", room = width - indent;
    for (const ch of text) {
      if (line && ctx.measureText(line + ch).width > room && !NO_START.has(ch)) {
        let carry = "";
        while (line.length > 1 && NO_END.has(line.at(-1))) { carry = line.at(-1) + carry; line = line.slice(0, -1); }
        lines.push(line);
        line = carry;
        room = width;
      }
      line += ch;
    }
    if (line) lines.push(line);
    return lines;
  }

  // At most n lines; a cut shows as "……" on the last one kept (whole characters, not halves of an emoji).
  function clip(lines, n) {
    if (lines.length <= n) return lines;
    const kept = lines.slice(0, n);
    kept[n - 1] = [...kept[n - 1]].slice(0, -1).join("").replace(/[，。、；：？！…]+$/, "") + "……";
    return kept;
  }

  function star(ctx, x, y, r, color) {
    const k = r * 0.32;
    ctx.beginPath();
    ctx.moveTo(x, y - r); ctx.lineTo(x + k, y - k); ctx.lineTo(x + r, y); ctx.lineTo(x + k, y + k);
    ctx.lineTo(x, y + r); ctx.lineTo(x - k, y + k); ctx.lineTo(x - r, y); ctx.lineTo(x - k, y - k);
    ctx.closePath();
    ctx.fillStyle = color;
    ctx.fill();
  }

  // The original line runs straight on (dashed after the fork: the story you did not
  // see); the branch leaves it at the moment the "what if" was asked.
  function fork(ctx, y) {
    const at = M + 250, end = W - M - 14, low = y + 62;
    ctx.lineWidth = 3; ctx.lineCap = "round";
    ctx.strokeStyle = C.main;
    ctx.beginPath(); ctx.moveTo(M, y); ctx.lineTo(at, y); ctx.stroke();
    ctx.setLineDash([2, 12]);
    ctx.beginPath(); ctx.moveTo(at + 12, y); ctx.lineTo(W - M, y); ctx.stroke();
    ctx.setLineDash([]);
    for (const x of [M, M + 90, M + 175]) { ctx.beginPath(); ctx.arc(x, y, 6, 0, 7); ctx.fillStyle = C.main; ctx.fill(); }
    ctx.strokeStyle = C.lilac; ctx.lineWidth = 4;
    ctx.beginPath(); ctx.moveTo(at, y); ctx.bezierCurveTo(at + 120, y, at + 130, low, at + 260, low); ctx.lineTo(end - 20, low); ctx.stroke();
    ctx.beginPath(); ctx.arc(at, y, 9, 0, 7); ctx.fillStyle = C.lilac; ctx.fill();
    star(ctx, end, low, 20, C.lilac);
    ctx.font = `24px ${SANS}`; ctx.textBaseline = "alphabetic";
    ctx.fillStyle = C.muted; ctx.fillText("原来的剧情", M, y - 22);
    ctx.fillStyle = C.lilac; ctx.fillText("在这里分岔", at + 270, low + 44);
    return low + 44;
  }

  // Lay everything out once to know the height, then paint on a canvas of that size.
  function layout(ctx, card) {
    const items = [];
    let y = 150;
    items.push({ kind: "fork", y });
    y = 150 + 62 + 44 + 96;
    ctx.font = `700 60px ${SERIF}`;
    for (const line of clip(wrap(ctx, card.title, TEXT), 3)) { items.push({ kind: "text", font: ctx.font, color: C.ink, x: M, y, line }); y += 84; }
    if (card.premise) {
      y += 6;
      ctx.font = `30px ${SANS}`;
      const lines = clip(wrap(ctx, card.premise, TEXT - 36), 4);
      items.push({ kind: "bar", y: y - 34, h: lines.length * 50 - 6 });
      for (const line of lines) { items.push({ kind: "text", font: ctx.font, color: C.lilac, x: M + 36, y, line }); y += 50; }
      y += 40;
    }
    ctx.font = `32px ${SERIF}`;
    const paras = card.story.split(/\n+/).map((p) => p.trim()).filter(Boolean);
    let cut = false, midParagraph = false;
    for (const para of paras) {
      const lines = wrap(ctx, para, TEXT, 64);
      for (let i = 0; i < lines.length; i++) {
        if (y > MAX_H - 260) { cut = true; midParagraph = i > 0; break; }
        items.push({ kind: "text", font: ctx.font, color: C.body, x: M + (i === 0 ? 64 : 0), y, line: lines[i] });
        y += 60;
      }
      if (cut) break;
      y += 22;
    }
    if (cut) {
      // Cut inside a paragraph: that line trails off. Cut between paragraphs: the last one is whole.
      if (midParagraph) { const last = items[items.length - 1]; last.line = clip([last.line, ""], 1)[0]; }
      y += 12;
      items.push({ kind: "text", font: `26px ${SANS}`, color: C.muted, x: M, y, line: `（节选，全文 ${card.story.replace(/\s/g, "").length} 字）` });
      y += 50;
    }
    y += 40;
    items.push({ kind: "footer", y });
    return { items, height: y + 150 };
  }

  function paint(ctx, items, height) {
    ctx.fillStyle = C.paper; ctx.fillRect(0, 0, W, height);
    for (const it of items) {
      if (it.kind === "fork") fork(ctx, it.y);
      else if (it.kind === "bar") { ctx.fillStyle = C.lilacSoft; ctx.fillRect(M, it.y, 6, it.h); }
      else if (it.kind === "text") { ctx.font = it.font; ctx.fillStyle = it.color; ctx.fillText(it.line, it.x, it.y); }
      else if (it.kind === "footer") {
        ctx.fillStyle = C.rule; ctx.fillRect(M, it.y, TEXT, 2);
        star(ctx, M + 12, it.y + 62, 12, C.lilac);
        ctx.font = `600 28px ${SANS}`; ctx.fillStyle = C.ink; ctx.fillText("星铁如果说", M + 38, it.y + 72);
        ctx.font = `24px ${SANS}`; ctx.fillStyle = C.muted;
        const note = "非官方同人推演，与游戏官方无关";
        ctx.fillText(note, W - M - ctx.measureText(note).width, it.y + 72);
      }
    }
  }

  // card: {title, premise, story} -> a 1080-wide PNG canvas.
  async function draw(card) {
    if (document.fonts && document.fonts.load) {
      await Promise.allSettled([document.fonts.load(`32px ${SERIF}`, "如果"), document.fonts.load(`30px ${SANS}`, "如果")]);
    }
    const probe = document.createElement("canvas").getContext("2d");
    const { items, height } = layout(probe, card);
    const canvas = document.createElement("canvas");
    canvas.width = W; canvas.height = Math.min(height, MAX_H);
    paint(canvas.getContext("2d"), items, canvas.height);
    return canvas;
  }

  window.shareCard = { draw, wrap };
})();
