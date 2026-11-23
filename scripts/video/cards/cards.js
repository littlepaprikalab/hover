// Video cards (scripts/video/README.md). record.py sets window.CARD = {kind, skin, preview,
// data, schedule} before the page loads, waits for window.cardReady, starts recording and
// calls window.startCard(); each schedule entry then runs at its time `t` (seconds).
(function () {
  "use strict";
  const C = window.CARD || { kind: "title", data: {} };
  document.documentElement.dataset.skin = C.skin || "chart";
  document.getElementById("preview").hidden = !C.preview;
  const root = document.getElementById("card");

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") el.className = v;
      else if (k === "text") el.textContent = v;
      else el.setAttribute(k, v);
    }
    for (const kid of kids.flat()) if (kid != null) el.append(kid);
    return el;
  }
  const later = (ms, fn) => setTimeout(fn, ms);

  // ----- title and closing -----------------------------------------------------------------

  function title(d) {
    const parts = [
      h("div", { class: "wordmark rise" }, "hover"),
      h("div", { class: "rule rise" }),
      h("div", { class: "tagline rise", text: d.tagline || "a failover kit for QNX 8.0" }),
      h("div", { class: "small rise", text: d.small || "" }),
    ];
    root.append(h("div", { class: "band" }), h("div", { class: "title-wrap" }, parts));
    return { start: () => parts.forEach((p, i) => later(150 + i * 220, () => p.classList.add("in"))) };
  }

  function closingParts(d) {
    return [
      h("div", { class: "wordmark rise" }, "hover"),
      h("div", { class: "rule rise" }),
      h("div", { class: "tagline rise", text: d.tagline || "Keep flying when a computer fails." }),
      h("div", { class: "url rise", text: d.repo || "" }),
    ];
  }

  function closing(d) {
    const parts = closingParts(d);
    root.append(h("div", { class: "band" }), h("div", { class: "title-wrap" }, parts));
    return { start: () => parts.forEach((p, i) => later(100 + i * 200, () => p.classList.add("in"))) };
  }

  // ----- terminal ---------------------------------------------------------------------------

  const esc = (s) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

  function hot(line) {
    // Pick out what the narration is about: QNX and its version, and the priorities.
    return esc(line)
      .replace(/\b(QNX|8\.\d+\.\d+)\b/g, '<span class="hot">$1</span>')
      .replace(/(\s)(\d{1,3}[frob])(\s|$)/g, '$1<span class="hot">$2</span>$3');
  }

  function terminal(d) {
    const body = h("div", { class: "term-body" });
    root.append(
      h("div", { class: "term" }, h("div", { class: "term-bar" }, h("i"), h("i"), h("i"), h("span", { text: d.title || "" })), body),
    );
    const prompt = d.prompt || "$ ";
    let cursor = null;
    function newPrompt() {
      cursor?.remove();
      const line = h("div", {}, h("span", { class: "prompt", text: prompt }), h("span", { class: "typed" }));
      cursor = h("span", { class: "cursor" });
      line.append(cursor);
      body.append(line);
      return line;
    }
    let current = newPrompt();
    return {
      run(ev) {
        if (ev.op === "type") {
          const typed = current.querySelector(".typed");
          let i = 0;
          const step = setInterval(() => {
            i += 1;
            typed.textContent = ev.text.slice(0, i);
            if (i >= ev.text.length) clearInterval(step);
          }, 1000 / (ev.cps || 20));
        } else if (ev.op === "print") {
          cursor?.remove();
          for (const l of ev.lines) {
            const div = h("div", { class: "out" });
            div.innerHTML = hot(l) || "&nbsp;";
            body.append(div);
          }
          current = newPrompt();
          body.scrollTop = body.scrollHeight;
        }
      },
    };
  }

  // ----- code -------------------------------------------------------------------------------

  const KW = new Set(("if else for while return static const struct int char void pid_t " +
    "sizeof break continue switch case default unsigned long").split(" "));

  function highlight(lines, apis) {
    let inComment = false;
    return lines.map((line) => {
      let out = "";
      let i = 0;
      while (i < line.length) {
        if (inComment) {
          const end = line.indexOf("*/", i);
          const stop = end < 0 ? line.length : end + 2;
          out += `<span class="c-com">${esc(line.slice(i, stop))}</span>`;
          inComment = end < 0;
          i = stop;
        } else if (line.startsWith("/*", i)) {
          const end = line.indexOf("*/", i + 2);
          const stop = end < 0 ? line.length : end + 2;
          out += `<span class="c-com">${esc(line.slice(i, stop))}</span>`;
          inComment = end < 0;
          i = stop;
        } else if (line.startsWith("//", i)) {
          out += `<span class="c-com">${esc(line.slice(i))}</span>`;
          i = line.length;
        } else if (line[i] === '"') {
          let j = i + 1;
          while (j < line.length && line[j] !== '"') j += line[j] === "\\" ? 2 : 1;
          out += `<span class="c-str">${esc(line.slice(i, j + 1))}</span>`;
          i = j + 1;
        } else if (/[A-Za-z_]/.test(line[i])) {
          const m = /^[A-Za-z_][A-Za-z0-9_]*/.exec(line.slice(i))[0];
          out += apis.has(m) ? `<span class="c-api" data-api="${m}">${m}</span>` : KW.has(m) ? `<span class="c-kw">${m}</span>` : m;
          i += m.length;
        } else {
          out += esc(line[i]);
          i += 1;
        }
      }
      return out;
    });
  }

  function code(d) {
    const apis = new Set(d.apis || []);
    const holder = h("div", { class: "fade" });
    root.append(holder);
    let panes = [];
    function show(n) {
      const set = d.sets[n];
      holder.classList.add("gone");
      later(set.instant ? 0 : 180, () => {
        holder.replaceChildren();
        panes = set.panes.map((p) => {
          // rows: {no, text}; a row without a number is the "⋮" between two excerpts.
          const body = h("div", { class: "pane-body" });
          highlight(p.rows.map((r) => r.text), apis).forEach((html, k) => {
            const r = p.rows[k];
            const ln = h("div", { class: "ln" }, h("span", { class: "no", text: r.no ? String(r.no) : "" }), h("span", { class: "src" }));
            ln.lastChild.innerHTML = html || " ";
            ln.dataset.text = r.text;
            body.append(ln);
          });
          return h("section", { class: "pane" }, h("div", { class: "pane-head" }, h("span", { text: p.path }), h("span", { class: "tag", text: p.tag || "" })), body);
        });
        holder.append(h("div", { class: "code-set" }, panes));
        holder.classList.remove("gone");
      });
    }
    return {
      run(ev) {
        if (ev.op === "show") show(ev.set);
        else if (ev.op === "mark") {
          root.querySelectorAll(".c-api").forEach((s) => s.classList.toggle("marked", ev.names.includes(s.dataset.api)));
        } else if (ev.op === "line") {
          const pane = panes[ev.pane];
          if (!pane) return;
          const lines = [...pane.querySelectorAll(".ln")];
          lines.forEach((l) => l.classList.remove("on"));
          lines.find((l) => l.dataset.text.includes(ev.match))?.classList.add("on");
        }
      },
    };
  }

  // ----- results ----------------------------------------------------------------------------

  function results(d) {
    const tile = (key, lab, big, sub) =>
      h("div", { class: "tile", "data-tile": key }, h("div", { class: "lab", text: lab }), h("div", { class: "big", text: big }), h("div", { class: "sub", text: sub }));
    const res = h(
      "div",
      { class: "res fade" },
      h("h1", { text: d.heading || "On QNX 8.0" }),
      h("div", { class: "tiles" }, (d.tiles || []).map((t) => tile(t.key, t.lab, t.big, t.sub))),
      h("div", { class: "repo", "data-tile": "repo" }, h("span", { class: "url", text: d.repo || "" }), h("span", { class: "what", text: d.repo_note || "" })),
      h("div", { class: "note", text: d.note || "" }),
    );
    const close = closingParts(d.closing || {});
    const closeWrap = h("div", { class: "title-wrap fade gone" }, close);
    root.append(res, closeWrap);
    return {
      run(ev) {
        if (ev.op === "focus") root.querySelectorAll("[data-tile]").forEach((t) => t.classList.toggle("focus", t.dataset.tile === ev.tile));
        else if (ev.op === "show" && ev.card === "closing") {
          res.classList.add("gone");
          later(300, () => {
            root.prepend(h("div", { class: "band" }));
            closeWrap.classList.remove("gone");
            close.forEach((p, i) => later(i * 180, () => p.classList.add("in")));
          });
        }
      },
    };
  }

  // ----- captions and badges, on a clear background ----------------------------------------

  function caption(d) {
    document.body.classList.add("clear");
    root.append(h("div", { class: "cap-wrap" }, h("div", { class: "cap", text: d.text })));
    return {};
  }

  function badge(d) {
    document.body.classList.add("clear");
    root.append(h("div", { class: "badge", text: d.text }));
    return {};
  }

  function karaoke() {
    document.body.classList.add("clear");
    const line = h("div", { class: "kara" });
    line.hidden = true;
    root.append(h("div", { class: "kara-wrap" }, line));
    // words: the phrase; now: the word being said (-1: none, the line is hidden).
    window.setKaraoke = (words, now) => {
      line.hidden = now < 0;
      line.replaceChildren(
        ...words.flatMap((w, i) => [
          h("span", { class: `w ${i < now ? "said" : i === now ? "said now" : ""}`, text: w }),
          ...(i < words.length - 1 ? [" "] : []),
        ]),
      );
    };
    return {};
  }

  function blank() {
    document.body.classList.add("clear");
    return {};
  }

  const kinds = { title, closing, terminal, code, results, caption, badge, karaoke, blank };
  const view = kinds[C.kind](C.data || {});
  window.cardReady = document.fonts.ready.then(() => new Promise((r) => requestAnimationFrame(() => r(true))));
  window.startCard = () => {
    view.start?.();
    for (const ev of C.schedule || []) later(ev.t * 1000, () => view.run(ev));
  };
})();
