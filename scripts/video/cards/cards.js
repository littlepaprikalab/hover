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
      d.byline ? h("div", { class: "byline rise", text: d.byline }) : null,
    ].filter(Boolean);
    root.append(h("div", { class: "band" }), h("div", { class: "title-wrap" }, parts));
    return { start: () => parts.forEach((p, i) => later(150 + i * 220, () => p.classList.add("in"))) };
  }

  function closingParts(d) {
    return [
      h("div", { class: "wordmark rise" }, "hover"),
      h("div", { class: "rule rise" }),
      h("div", { class: "tagline rise", text: d.tagline || "Keep flying when a computer fails." }),
      h("div", { class: "url rise", text: d.repo || "" }),
      h("div", { class: "small rise", text: d.credit || "" }),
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
            // A "# " line is our own note, not command output: shown as a quiet comment.
            const note = l.startsWith("# ");
            const div = h("div", { class: note ? "out note" : "out" });
            if (note) div.textContent = l;
            else div.innerHTML = hot(l) || "&nbsp;";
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
    function show(n, instant = false) {
      const set = d.sets[n];
      if (!instant) holder.classList.add("gone");
      later(instant ? 0 : 180, () => {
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
        if (ev.op === "show") show(ev.set, ev.instant);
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
    // Only the figures the narration says, each lit as it is said (plan.RESULTS).
    const tile = (t) =>
      h("div", { class: `tile${t.tone ? ` tone-${t.tone}` : ""}`, "data-tile": t.key }, h("div", { class: "lab", text: t.lab }), h("div", { class: "big", text: t.big }));
    const res = h(
      "div",
      { class: "res fade" },
      h("h1", { text: d.heading || "On QNX 8.0" }),
      h("div", { class: "tiles" }, (d.tiles || []).map(tile)),
      h("div", { class: "repo", "data-tile": "repo" }, h("span", { class: "url", text: d.repo || "" }), h("span", { class: "what", text: d.repo_note || "" })),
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

  // ----- diagrams: the explainer, inside one node, the drone view ----------------------------
  // Plain words on purpose: "in command", "standby", "heartbeats", "commands". The
  // architecture page (docs) has the full diagrams with ports and process names.

  const SVGNS = "http://www.w3.org/2000/svg";
  function svg(tag, attrs, ...kids) {
    const el = document.createElementNS(SVGNS, tag);
    for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, v);
    for (const kid of kids.flat()) if (kid != null) el.append(kid);
    return el;
  }
  const on = (el, cls, yes = true) => el.classList.toggle(cls, yes);

  function droneIcon() {
    // A side view that hovers: the craft sways, bobs and tilts a little, at unrelated periods so
    // it never looks mechanical, and each rotor spins. A rotor is a blade turning inside a
    // squashed circle, which traces the ellipse of a rotor seen from the side, over a faint
    // motion-blur disc. The two rotors turn opposite ways, as on a real multirotor. CSS runs it
    // (cards.css): the drone view slows the blades and stills the craft while it has no
    // commands (motors idle), and stops both once it has crashed.
    const rotor = (cx, dir) =>
      svg(
        "g",
        { class: `rotor ${dir}`, transform: `translate(${cx} 26)` },
        svg("ellipse", { class: "disc", rx: 40, ry: 7 }),
        svg("g", { transform: "scale(1 0.2)" }, svg("line", { class: "blade", x1: -40, y1: 0, x2: 40, y2: 0, "vector-effect": "non-scaling-stroke" })),
        svg("circle", { class: "hub", r: 4 }),
      );
    return svg(
      "svg",
      { viewBox: "0 0 260 110", class: "drone-icon" },
      svg(
        "g",
        { class: "sway" },
        svg(
          "g",
          { class: "bobble" },
          svg(
            "g",
            { class: "tilt" },
            svg("line", { x1: 40, y1: 30, x2: 105, y2: 55, class: "arm" }),
            svg("line", { x1: 220, y1: 30, x2: 155, y2: 55, class: "arm" }),
            rotor(40, "cw"),
            rotor(220, "ccw"),
            svg("rect", { x: 95, y: 44, width: 70, height: 30, rx: 10, class: "body" }),
            svg("line", { x1: 110, y1: 74, x2: 100, y2: 96, class: "arm" }),
            svg("line", { x1: 150, y1: 74, x2: 160, y2: 96, class: "arm" }),
          ),
        ),
      ),
    );
  }

  const ROLE_TEXT = { command: "Main", standby: "Backup", handing: "Handing over", stepped: "Stepped down", frozen: "Silent", off: "" };

  function nodeCard(name, id) {
    const role = h("span", { class: "ex-role" });
    const procs = ["health", "control", "redundancy", "I/O gateway"].map((p) =>
      h("div", { class: "ex-proc", "data-p": p }, h("i"), h("span", { text: p }), h("em")),
    );
    const miss = h("div", { class: "ex-miss" });
    const el = h(
      "div",
      { class: "ex-node", id },
      h("div", { class: "ex-head" }, h("span", { class: "ex-name", text: name }), role),
      h("div", { class: "ex-procs" }, procs),
      h("div", { class: "ex-foot", text: "on board · QNX 8.0 · same software" }),
      miss,
    );
    const api = {
      el,
      role(r) {
        el.dataset.role = r;
        role.textContent = ROLE_TEXT[r];
      },
      proc(p, state, note = "") {
        const row = procs.find((x) => x.dataset.p === p);
        row.dataset.state = state;
        row.querySelector("em").textContent = note;
      },
      miss(n) {
        miss.textContent = n ? `missed signals: ${"●".repeat(n)} ${n}` : "";
        on(miss, "in", Boolean(n));
      },
    };
    api.role("off");
    return api;
  }

  function explainer() {
    const A = nodeCard("Node A", "exA");
    const B = nodeCard("Node B", "exB");
    const wires = svg(
      "svg",
      { class: "ex-wires", viewBox: "0 0 1920 1080" },
      svg("path", { id: "cmdA", class: "cmd idle", d: "M 520 500 L 860 330" }),
      svg("path", { id: "cmdB", class: "cmd idle", d: "M 1400 500 L 1060 330" }),
    );
    const cmdA = wires.querySelector("#cmdA");
    const cmdB = wires.querySelector("#cmdB");
    const labA = h("div", { class: "ex-cmdlab a", style: "left:520px;top:368px" });
    const labB = h("div", { class: "ex-cmdlab b", style: "left:1240px;top:368px" });
    const drone = h("div", { class: "ex-drone" }, droneIcon(), h("div", { class: "ex-dlab", text: "the drone · holding 10 m" }));
    const dotsAB = h("div", { class: "hb-dots ab" }, h("i"), h("i"), h("i"));
    const dotsBA = h("div", { class: "hb-dots ba" }, h("i"), h("i"), h("i"));
    const hb = h("div", { class: "ex-hb" }, dotsAB, dotsBA, h("div", { class: "hb-lab", text: "\u201cI\u2019m alive\u201d · 50 times a second" }));
    // Each rung: what hover does, when (its cause), and who flies after it. L2 and L3 end the
    // same way, the backup flies, for different causes (plan.LADDER_CUES).
    const RUNGS = [
      ["Write a warning", "when a check-in is late", "main keeps flying", "a"],
      ["Restart the broken part", "when a part hangs or crashes", "main keeps flying", "a"],
      ["Hand over on purpose", "when a part keeps crashing", "backup flies", "b"],
      ["Backup takes over", "when the main computer goes silent", "backup flies", "b"],
    ];
    const rungs = RUNGS.map(([name, when, who, node], i) =>
      h(
        "div",
        { class: "rung2" },
        h("b", { text: `L${i}` }),
        h("div", { class: "rung-text" }, h("span", { class: "rung-name", text: name }), h("span", { class: "rung-when", text: when })),
        h("span", { class: `rung-who ${node}`, text: who }),
      ),
    );
    const ladder = h("div", { class: "ex-ladder" }, h("div", { class: "ex-kicker", text: "Recovery ladder" }), rungs);
    const stage = h("div", { class: "ex" }, wires, drone, labA, labB, A.el, B.el, hb, ladder);
    root.append(stage);
    const flow = (node, yes) => {
      const [path, lab] = node === "A" ? [cmdA, labA] : [cmdB, labB];
      on(path, "idle", !yes);
      lab.textContent = yes ? "commands" : "ready";
      on(lab, "live", yes);
    };
    const rung = (n) => rungs.forEach((r, i) => (on(r, "lit", i === n), on(r, "done", i < n)));
    // A rung's follow-ups are cancelled by the next rung, so a late reset from one cannot
    // wipe what the next one shows (L1's "restarted" cleared L2's "keeps crashing").
    let pending = [];
    const soon = (ms, fn) => pending.push(later(ms, fn));
    const nextRung = (n) => {
      pending.forEach(clearTimeout);
      pending = [];
      rung(n);
    };
    const show = (el) => el.classList.add("in");
    return {
      run(ev) {
        switch (ev.op) {
          case "nodes":
            show(A.el);
            later(250, () => show(B.el));
            break;
          case "hb":
            show(hb);
            break;
          case "fly":
            show(drone);
            A.role("command");
            flow("A", true);
            show(labA);
            break;
          case "standby":
            B.role("standby");
            flow("B", false);
            show(labB);
            break;
          case "ladder":
            show(ladder);
            break;
          case "L0":
            nextRung(0);
            A.proc("control", "late", "late · logged");
            soon(1200, () => A.proc("control", "", ""));
            break;
          case "L1":
            nextRung(1);
            A.proc("control", "down", "hung · restarting");
            soon(600, () => A.proc("control", "back", "restarted"));
            soon(1600, () => A.proc("control", "", ""));
            break;
          // L2 and L3 end the same way, the backup flies, for different causes, and the
          // narration says which: "if it keeps breaking, hand over to the backup on purpose; and
          // if the main computer goes silent, the backup takes over by itself".
          case "L2":
            nextRung(2);
            A.proc("control", "down", "keeps crashing");
            A.role("handing");
            break;
          case "handover":
            // The main computer, still alive, hands command to the backup on purpose.
            A.role("stepped");
            flow("A", false);
            labA.textContent = "";
            B.role("command");
            flow("B", true);
            break;
          case "L3":
            // "And if ...": the other case, from a fresh start. The stage dips briefly so it
            // reads as a new case, not as command going back to A.
            nextRung(3);
            stage.classList.remove("reset");
            void stage.offsetWidth; // restart the dip
            stage.classList.add("reset");
            soon(220, () => {
              A.proc("control", "", "");
              A.role("command");
              flow("A", true);
              B.role("standby");
              flow("B", false);
            });
            break;
          case "silent":
            A.role("frozen");
            on(A.el, "frozen");
            on(dotsAB, "stopped");
            flow("A", false);
            labA.textContent = ""; // a silent computer is not "ready"
            for (const n of [1, 2, 3]) soon(150 + n * 330, () => B.miss(n));
            break;
          case "takeover":
            // Nobody hands over: the backup counted three missed signals and takes over itself.
            B.role("command");
            flow("B", true);
            on(drone, "dip");
            break;
          default:
        }
      },
    };
  }

  function insideNode(d) {
    const box = (id, name, sub, x, y, w) =>
      h("div", { class: "nd-box", id, style: `left:${x}px;top:${y}px;width:${w}px` }, h("i", { class: "nd-tag" }), h("b", { text: name }), h("span", { text: sub }), h("em"));
    const health = box("ndHealth", "health", "the watchdog: starts every part, restarts what breaks", 640, 150, 640);
    const kids = [
      box("ndControl", "control", "flies the drone", 250, 500, 400),
      box("ndRed", "redundancy", "main or backup?", 760, 500, 400),
      box("ndIo", "I/O gateway", "talks to the machine", 1270, 500, 400),
    ];
    const xs = [450, 960, 1470];
    const wires = svg(
      "svg",
      { class: "nd-wires", viewBox: "0 0 1920 1080" },
      xs.map((x, i) => svg("path", { class: "pulse", id: `ndP${i}`, d: `M ${x} 500 L ${x === 960 ? 960 : x + (960 - x) * 0.55} 258` })),
      svg("path", { class: "spawn", id: "ndSpawn", d: "M 880 258 L 480 500" }),
    );
    const pulseLab = h("div", { class: "nd-lab pulse-lab", text: "reports: QNX pulses · MsgSendPulse()" });
    const spawnLab = h("div", { class: "nd-lab spawn-lab", text: "restart one part: posix_spawn()" });
    const chip = h("div", { class: "nd-chip" });
    const steps = ["L0 write a warning", "L1 restart the part", "L2 hand over", "L3 backup takes over"].map((t) => h("span", { text: t }));
    const ladder = h("div", { class: "nd-ladder" }, steps);
    const zone = h(
      "div",
      { class: "nd-zone" },
      h("div", { class: "nd-title" }, h("b", { text: "Node A" }), h("span", { text: " · QNX 8.0 · one computer, separate programs" })),
      chip,
    );
    root.append(h("div", { class: "nd" }, zone, wires, health, kids, pulseLab, spawnLab, ladder));
    const show = (el) => el.classList.add("in");
    const state = (el, s, note = "") => {
      el.dataset.state = s;
      el.querySelector("em").textContent = note;
    };
    return {
      run(ev) {
        switch (ev.op) {
          case "frame":
            show(zone);
            break;
          case "procs":
            [health, ...kids].forEach((b, i) => later(i * 220, () => show(b)));
            later(900, () => (on(wires, "in"), show(pulseLab)));
            break;
          case "fail":
            state(kids[0], "down", "✕ crashed");
            on(wires.querySelector("#ndP0"), "stopped");
            break;
          case "restart":
            on(wires.querySelector("#ndSpawn"), "in");
            show(spawnLab);
            later(500, () => {
              state(kids[0], "back", d.restart || "restarted");
              on(wires.querySelector("#ndP0"), "stopped", false);
            });
            break;
          case "steady":
            on(wires.querySelector("#ndSpawn"), "in", false);
            spawnLab.classList.remove("in");
            chip.textContent = "still the main computer · no reboot";
            show(chip);
            kids.slice(1).forEach((k) => state(k, "fine", "kept running"));
            break;
          case "ladder":
            show(ladder);
            on(steps[1], "lit");
            break;
          case "last":
            on(steps[1], "lit", false);
            on(steps[3], "last");
            break;
          case "app": {
            // "Only the control program knows it's a drone; hover is everything around it."
            // Amber for the app, blue for the kit, as in docs/diagrams.
            const tag = (b, text, cls) => {
              const t = b.querySelector(".nd-tag");
              t.textContent = text;
              t.classList.add(cls);
              show(t);
            };
            tag(kids[0], "your app", "app");
            [health, kids[1], kids[2]].forEach((b, i) => later(250 + i * 150, () => tag(b, "hover", "kit")));
            break;
          }
          default:
        }
      },
    };
  }

  // ----- the drone view: the simulated drone, replayed from the rig's altitude stream ------

  function drone(d) {
    document.body.classList.add("dv-page");
    const alt = d.alt || [];
    const state = d.state || [];
    const TOP = 150; // y of the 12 m mark
    const GROUND = window.innerHeight - 70; // y of the ground (the strip is the frame's height)
    const perM = (GROUND - TOP) / 12;
    const yOf = (m) => GROUND - m * perM;
    const ticks = [0, 2, 4, 6, 8, 10, 12].map((m) =>
      h("div", { class: "dv-tick", style: `top:${yOf(m)}px` }, h("span", { text: `${m} m` })),
    );
    const target = h("div", { class: "dv-target", style: `top:${yOf(d.target || 10)}px` }, h("span", { text: "target" }));
    const icon = droneIcon();
    const who = h("div", { class: "dv-who" });
    const craft = h("div", { class: "dv-drone" }, icon, who);
    const readout = h("div", { class: "dv-alt" });
    root.append(
      h("div", { class: "dv" },
        h("div", { class: "dv-head" }, h("div", { class: "dv-kicker", text: "Demo app · simulated drone" }), readout),
        ticks, target, h("div", { class: "dv-ground" }), craft),
    );
    const altAt = (t) => {
      if (!alt.length) return d.target || 10;
      if (t <= alt[0][0]) return alt[0][1];
      let lo = 0, hi = alt.length - 1;
      if (t >= alt[hi][0]) return alt[hi][1];
      while (hi - lo > 1) {
        const mid = (lo + hi) >> 1;
        if (alt[mid][0] <= t) lo = mid; else hi = mid;
      }
      const [t0, a0] = alt[lo], [t1, a1] = alt[hi];
      return a0 + ((a1 - a0) * (t - t0)) / Math.max(1e-6, t1 - t0);
    };
    const stateAt = (t) => {
      let s = state[0] || [0, null, false, false];
      for (const x of state) { if (x[0] <= t) s = x; else break; }
      return s;
    };
    let start = null;
    function draw() {
      const t = (performance.now() - start) / 1000;
      // "No commands" once the drone has had none for 300 ms: a frozen computer shows within
      // a third of a second, and one late snapshot does not make the label flicker.
      const [, owner, crashed, age] = stateAt(t);
      const fresh = age != null && age < 300;
      const a = crashed ? 0 : Math.max(0, altAt(t));
      readout.textContent = `${a.toFixed(2)} m`;
      craft.style.transform = `translateY(${yOf(a) - GROUND}px)`;
      craft.dataset.who = crashed ? "crashed" : fresh && owner ? owner : "none";
      who.textContent = crashed ? "crashed" : fresh && owner ? `commands from Node ${owner}` : "no commands";
      requestAnimationFrame(draw);
    }
    return { start: () => { start = performance.now(); draw(); } };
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

  const kinds = { title, closing, terminal, code, results, caption, badge, karaoke, blank, explainer, insideNode, drone };
  const view = kinds[C.kind](C.data || {});
  window.cardReady = document.fonts.ready.then(() => new Promise((r) => requestAnimationFrame(() => r(true))));
  window.startCard = () => {
    view.start?.();
    for (const ev of C.schedule || []) later(ev.t * 1000, () => view.run(ev));
  };
})();
