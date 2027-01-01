// Plays the example scene (sample.js) through the calls the program answers (OverlayApi in overlay.py), so
// the page that shows a real story shows this one too. What the scene has nothing to say about goes on to
// `real`: the program, or on the website, where there is none, the stand-in at the end of this file.
// Every answer was written by a model beforehand; nothing said here is saved.
(() => {
  "use strict";
  const { order, nodes, asks, whatifs } = window.SAMPLE;
  const GROUP = "大家";
  const THINKS = 700, TICK = 50;  // ms before the first word, and between two pieces of a reply
  const PIECE = 3, PAGE = 9;      // characters in a piece: someone talking, a story being told
  const bare = (text) => text.replace(/[\s，。！？、：；「」“”"'…—,.!?:;]/g, "");
  const find = (items, text) => (items || []).find((item) => bare(item.q) === bare(text));
  const wait = (ms) => new Promise((go) => setTimeout(go, ms));

  // `began`: the player's newest line when the example was opened.
  window.sampleApi = (real, began) => {
    let at = 0;       // how far the scene has been played on
    let said = [];    // { node, who, q, a } or { node, who: GROUP, q, replies }
    let playing = "";

    // Root to this moment. A branch leaves the scene where it was changed.
    const lineage = (id) => (nodes[id].prev ? [...lineage(nodes[id].prev), id] : order.slice(0, order.indexOf(id) + 1));
    function view(id) {
      const i = order.indexOf(id);
      return { id, recap: "", prev: order[i - 1] || null, next: (i >= 0 && i < at && order[i + 1]) || null, ...nodes[id] };
    }
    const spoken = (id, who) => {
      const path = lineage(id);
      return said.filter((s) => s.who === who && path.includes(s.node)).map(({ node, ...s }) => ({ ...s, here: node === id }));
    };

    const send = (kind, request, payload) => { if (request === playing) window.overlay.receive(kind, request, payload); };
    async function write(request, text, piece = PIECE) {
      await wait(THINKS);
      const step = matchMedia("(prefers-reduced-motion: reduce)").matches ? text.length : piece;
      for (let i = 0; i < text.length && request === playing; i += step) {
        send("chunk", request, text.slice(i, i + step));
        await wait(TICK);
      }
    }
    function answer(item, request, tell) {
      if (!item) return { ok: false, error: "示例里只备好了下面这几句，回答都是事先写好的。" };
      playing = request;
      tell(item);
      return { ok: true, request };
    }

    return Object.assign(Object.create(real), {
      async snapshot(id, brief) {
        const snap = await real.snapshot(null, true);
        return {
          ...snap, capture: { ...snap.capture, saved: snap.capture.saved ?? at + 1 },
          live: true, connected: snap.live, offer_setup: false, focused: true,
          began: snap.latest !== began,  // the player's own story goes on: that one is worth watching
          latest: order[at], node: brief ? null : view(nodes[id] ? id : order[at]),
        };
      },
      chats: async (id, who) => spoken(id, who),
      group_chats: async (id) => spoken(id, GROUP),
      ask: async (id, who, question, request) => answer(find(asks[id][who], question), request, async ({ q, a }) => {
        await write(request, a);
        if (request !== playing) return;  // starting over has emptied what was said
        said.push({ node: id, who, q, a });
        send("done", request, { answer: a });
      }),
      ask_group: async (id, question, request) => answer(find(asks[id][GROUP], question), request, async ({ q, replies }) => {
        for (const r of replies) {
          send("speaker", request, r.who);
          await write(request, r.a);
          send("said", request, { name: r.who, answer: r.a });
        }
        if (request !== playing) return;
        said.push({ node: id, who: GROUP, q, replies });
        send("done", request, { group: true });
      }),
      whatif: async (id, change, request) => answer(find(whatifs[id], change), request, async ({ node }) => {
        await write(request, nodes[node].story, PAGE);
        send("done", request, { node });
      }),

      // What only the page asks for, while it shows the example.
      sample: {
        size: order.length,
        at: (id) => order.indexOf(id) + 1,  // 0 in a branch
        last: () => at === order.length - 1,
        // The questions ready for someone at this moment and not asked yet; null: what could have been different.
        ready: (id, who) => ((who === null ? whatifs[id] : asks[id][who]) || []).map((item) => item.q)
          .filter((q) => !said.some((s) => s.node === id && s.who === who && s.q === q)),
        changes: (id) => !!whatifs[id],
        // Who to turn to when a moment comes up: everyone, where there is something to ask them all, or
        // whoever was being talked to, as long as there is something to ask them.
        company: (id, cast, who) => [GROUP, who, ...cast].find((one) => asks[id][one]) || who,
        next() { at = Math.min(at + 1, order.length - 1); },
        again() { at = 0; said = []; playing = ""; },
        stop() { playing = ""; },
      },
    });
  };

  // The website (site/) shows the panel in a frame: what the program would do with its window, the page around it does.
  window.webApi = () => {
    let figure = "elio", theme = "light";
    const page = (message) => window.parent.postMessage(message, window.location.origin);
    // On a phone the frame takes the screen's whole width: there is nothing to size.
    const room = window.parent.matchMedia("(min-width: 900px)");
    const fit = () => document.documentElement.toggleAttribute("data-fixed", !room.matches);
    room.addEventListener("change", fit);
    fit();
    const capture = { running: true, state: "running", saved: null, backlog: 0, blocker: "", error: "", elsewhere: "" };
    return {
      page,
      snapshot: async () => ({ capture, live: false, latest: null, expanded: true, figure, theme, perch: "", perched: "", hotkeys_taken: [] }),
      set_figure: async (name) => { figure = name; page({ figure }); },
      set_theme: async (name) => { theme = name; page({ theme }); },
      collapse: async () => page({ collapse: true }),
      release_focus: async () => {},
      resize_start: async () => page({ resize: "start" }),
      resize_by: async (dx, dy) => page({ resize: [dx, dy] }),
      resize_end: async () => {},
      toggle_capture: async () => ({ ok: false, error: "这是网页上的示例。装到电脑上以后，它会自己找到游戏，开始记录台词。" }),
    };
  };
})();
