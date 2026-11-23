// The Console screen (docs/05, "Console", mockup H): who is in command, what was injected,
// what should happen, and what did. Built once; update() brings it up to date from the store.

import { box, h, list, s, setAttr, setBox, setClass, setText } from "./dom.js";
import { dur, eventLine, measured, metres, PROC_NAMES, QUIET, rel, resetInjects, ROLE_WORDS } from "./format.js";
import { grid } from "./grid.js";
import { busy, catalogue, faultTime, runStatus, send, store } from "./store.js";

const NODES = ["A", "B"];
const PROCS = ["control", "health", "redundancy", "iogw"];
const STORE_KEY = "hover.console.scenario";
const SPARK_S = 10;

function readSelected() {
  try {
    return localStorage.getItem(STORE_KEY);
  } catch {
    return null;
  }
}

function saveSelected(id) {
  try {
    localStorage.setItem(STORE_KEY, id);
  } catch {
    /* private window: keep it for this page only */
  }
}

// ----- status line and system row (shared with the Scenarios screen) ----------------------

export function headline(snap) {
  const p = snap?.plant;
  if (!snap) return "Connecting to the rig…";
  if (!p) return "Waiting for the drone";
  if (p.crashed) return "The drone has crashed";
  if (p.held || !p.armed) return "The drone is on its stand";
  if (p.owner && (p.last_accept_age_ms ?? 1e9) < 200) return `Node ${p.owner} is flying the drone`;
  return "Nobody is flying the drone";
}

export function runName(run) {
  if (!run) return null;
  if (run.mode === "suite" && run.scenarios.length === 1) return run.scenarios[0].name;
  return run.script === "gauntlet" ? "Gauntlet" : run.script === "suite" ? "Test suite" : run.script;
}

/**
 * Whether a run can start, in words (with a glyph, so colour is not the only signal).
 * Read from the connection and the rig's run status; the dashboard decides nothing else.
 */
export function readiness(st) {
  if (st.conn !== "open") {
    return { text: st.conn === "lost" ? "Not connected: lost the rig" : "Not connected yet", tone: "alert", mark: "!" };
  }
  const r = st.snap?.run || {};
  const done = (r.steps_passed || 0) + (r.steps_failed || 0);
  if (r.finishing) return { text: "Run failed · recording what followed…", tone: "busy", mark: "…" };
  if (r.status === "resetting") return { text: "Resetting both nodes", tone: "busy", mark: "…" };
  if (r.status === "running") {
    const where = r.step_index ? `step ${r.step_index} of ${r.steps_total}` : done ? "between steps" : "resetting both nodes";
    return { text: `Running · ${where}`, tone: "busy", mark: "▶" };
  }
  if (r.status === "paused") return { text: `Paused after step ${done} of ${r.steps_total}`, tone: "busy", mark: "❚❚" };
  const silent = ["A", "B"].filter((n) => !st.snap?.nodes?.[n]?.alive);
  if (silent.length) {
    const frozen = silent.every((n) => st.snap?.nodes?.[n]?.frozen);
    const nodes = `Node ${silent.join(" and Node ")}`;
    return frozen
      ? { text: `Ready · ${nodes} frozen; a run's reset resumes ${silent.length > 1 ? "them" : "it"}`, tone: "ok", mark: "✓" }
      : { text: `Not ready · ${nodes} silent`, tone: "alert", mark: "!" };
  }
  return { text: "Ready to run", tone: "ok", mark: "✓" };
}

/** The readiness chip, and a second chip while the rig runs with overridden limits. */
export function statusChips() {
  const mark = h("span", { class: "status-mark", "aria-hidden": "true" });
  const text = h("span");
  const chip = h("span", { class: "status-chip" }, mark, text);
  const limits = h("span", { class: "status-chip override" });
  const el = h("div", { class: "ready-row", role: "status", "aria-live": "polite" }, chip, limits);
  return {
    el,
    update(st) {
      const r = readiness(st);
      setText(mark, r.mark);
      setText(text, r.text);
      setClass(chip, "status-chip", { [r.tone]: true });
      const over = Object.entries(st.scripts?.limit_overrides || {});
      setText(limits, over.length ? `Limits overridden: ${over.map(([k, v]) => `${k} = ${v}`).join(", ")}` : "");
      setAttr(limits, "hidden", over.length ? null : true);
    },
  };
}

export function lastTest(snapRun) {
  const r = snapRun || {};
  switch (r.status) {
    case "running":
    case "paused":
      return { text: `${r.status === "paused" ? "Paused" : "Running"} · ${r.checks_passed} of ${r.checks_total}`, tone: "running" };
    case "resetting":
      return { text: "Resetting", tone: "running" };
    case "passed":
      return { text: `Passed ${r.checks_passed} of ${r.checks_total}`, tone: "ok" };
    case "failed":
      return { text: `Failed · ${r.checks_passed} of ${r.checks_total} met`, tone: "alert" };
    case "stopped":
      return { text: "Stopped", tone: "" };
    default:
      return { text: "Not run", tone: "" };
  }
}

export function statusLine({ compact = false } = {}) {
  const caption = h("span", { class: "caption" });
  const title = h("h1", { class: "headline" });
  const epoch = h("span", { class: "epoch-circle", "aria-hidden": "true" });
  const epochNote = h("span", { class: "stat-note", text: "goes up by 1 at each takeover" });
  const epochText = h("span", { class: "visually-hidden" });
  const cycle = h("span", { class: "stat-value" });
  const test = h("span", { class: "pill-chip" });
  const extra = h("div", { class: "status-extra" });
  const el = h(
    "section",
    { class: "status", "aria-label": "Status" },
    h("div", { class: "status-main" }, caption, title),
    h("div", { class: "epoch" }, epoch, h("div", { class: "stat" }, h("span", { class: "stat-label", text: "Epoch" }), epochNote, epochText)),
    compact ? null : h("div", { class: "stat" }, h("span", { class: "stat-label", text: "Cycle" }), cycle),
    compact ? null : h("div", { class: "stat" }, h("span", { class: "stat-label", text: "Last test" }), test),
    extra,
  );
  let lastEpoch = null;
  return {
    el,
    extra,
    epochNote,
    update(st, captionText) {
      const snap = st.snap;
      setText(caption, captionText);
      setText(title, headline(snap));
      const e = snap?.plant?.epoch ?? 0;
      setText(epoch, String(e));
      setText(epochText, `Epoch ${e}`);
      if (lastEpoch !== null && e !== lastEpoch) {
        epoch.classList.remove("bump");
        void epoch.offsetWidth; // restart the animation
        epoch.classList.add("bump");
      }
      lastEpoch = e;
      setText(cycle, snap ? `${snap.cycle_ms} ms` : "—");
      const t = lastTest(snap?.run);
      setText(test, t.text);
      setClass(test, "pill-chip", { ok: t.tone === "ok", alert: t.tone === "alert", running: t.tone === "running" });
    },
  };
}

/** What a node card shows, from the snapshot (presentation only). */
export function nodeView(n, snap) {
  const d = snap?.nodes?.[n];
  const peer = n === "A" ? "B" : "A";
  const out = { tab: "Waiting", tone: "plain", frame: "", since: "", role: "no heartbeat yet", foot: null };
  if (!d) return out;
  const now = snap.t_ns;
  const t0 = faultTime();
  if (!d.alive) {
    out.tab = d.last_hb_rx_ns ? (d.frozen ? "Failed · silent" : "Silent") : "Waiting";
    out.tone = d.last_hb_rx_ns ? "alert" : "plain";
    out.frame = d.last_hb_rx_ns ? "frame-alert" : "";
    out.since = d.last_hb_rx_ns ? `${dur((now - d.last_hb_rx_ns) / 1e6)} ago` : "";
    out.role = d.last_role ? `was ${ROLE_WORDS[d.last_role] || d.last_role} · epoch ${d.epoch}` : "no heartbeat yet";
  } else {
    const tabs = {
      PRIMARY: ["In command", "ok"],
      STANDBY: ["Standby", "oktint"],
      YIELDING: ["Handing over", "alerttint"],
      HALTED: ["Halted", "alert"],
      BOOT: ["Booting", "plain"],
    };
    [out.tab, out.tone] = tabs[d.role] || [d.role, "plain"];
    out.frame = d.role === "PRIMARY" ? "frame-ok" : d.role === "HALTED" ? "frame-alert" : "";
    out.role = `${ROLE_WORDS[d.role] || d.role} · epoch ${d.epoch}`;
    if (d.role_since_ns) {
      out.since =
        t0 && d.role_since_ns >= t0 && now - t0 < 60e9
          ? `since ${rel(d.role_since_ns, t0)}`
          : `for ${dur((now - d.role_since_ns) / 1e6)}`;
    }
  }
  if (d.role === "HALTED" || d.frozen) out.foot = { kind: "recover", text: `Recover Node ${n}` };
  else if (d.alive && d.role === "PRIMARY" && d.flags.includes("no_standby")) {
    out.foot = { kind: "warn", text: `No standby until Node ${peer} recovers` };
  } else if (d.alive && d.flags.includes("peer_link_lost")) {
    out.foot = { kind: "warn", text: `Cannot hear Node ${peer}; the drone shows it still in command` };
  }
  out.procs = PROCS.map((p) => procView(p, d, snap));
  const age = d.last_hb_rx_ns ? (now - d.last_hb_rx_ns) / 1e6 : null;
  out.heartbeat = d.alive ? `every ${snap.cycle_ms} ms` : age !== null ? `none for ${dur(age)}` : "none yet";
  const c = d.commands;
  if (c.last && c.age_ms !== null && c.age_ms < 200) {
    out.commands = c.last === "accepted" ? `accepted by the drone, epoch ${c.epoch}` : `rejected by the drone (${c.last.replace("rejected_", "").replaceAll("_", " ")})`;
  } else if (d.alive && d.role !== "PRIMARY" && d.role !== "YIELDING") {
    out.commands = "none sent: output off";
  } else {
    out.commands = c.age_ms !== null ? `none for ${dur(c.age_ms)}` : "none sent";
  }
  return out;
}

function procView(p, d, snap) {
  const name = PROC_NAMES[p];
  if (!d.alive) return { name, status: d.last_hb_rx_ns ? "no response" : "—", box: d.last_hb_rx_ns ? "bad" : "", tone: d.last_hb_rx_ns ? "alert" : "" };
  const st = d.procs[p] || {};
  if (p === "health") {
    const lvl = st.level;
    return { name, status: lvl === "ok" ? "all on time" : lvl === "yield" ? "handing over" : "degraded", box: lvl === "ok" ? "ok" : "wait", tone: lvl === "ok" ? "ok" : "alert" };
  }
  const states = {
    restarting: ["restarting", "wait", "alert"],
    starting: ["starting", "wait", ""],
    given_up: ["gave up", "bad", "alert"],
    spawn_failed: ["failed to start", "bad", "alert"],
  };
  if (states[st.state]) {
    const [status, b, tone] = states[st.state];
    return { name, status, box: b, tone };
  }
  let status = "running";
  let tone = "ok";
  if (p === "control") {
    status = `${st.missed} missed`;
    if (st.restarts) status += ` · ${st.restarts} restart${st.restarts === 1 ? "" : "s"}`;
    tone = st.missed || st.restarts ? "alert" : "ok";
  } else if (p === "redundancy") {
    status = ROLE_WORDS[d.role] || d.role.toLowerCase();
  } else if (p === "iogw") {
    status = d.flags.includes("output_enabled") ? "output on" : "output off";
  }
  return { name, status, box: "ok", tone };
}

export function nodeCard(n) {
  const tab = h("span", { class: "tab" });
  const since = h("span", { class: "tab time" });
  const role = h("span", { class: "unit-role" });
  const procs = h("ul", { class: "procs" });
  const hb = h("dd");
  const cmds = h("dd");
  const foot = h("div", { class: "unit-foot" });
  const recover = h("button", { type: "button", class: "btn small wide", onclick: () => send({ type: "recover", node: n }) });
  const warn = h("p", { class: "warn" });
  const el = h(
    "section",
    { class: "card unit", "aria-label": `Node ${n}` },
    h("div", { class: "tabs" }, tab, since),
    h("div", { class: "unit-head" }, h("h2", { class: "unit-name", text: `Node ${n}` }), role),
    procs,
    h("dl", { class: "facts" }, h("dt", { text: "Heartbeat" }), hb, h("dt", { text: "Its commands" }), cmds),
    foot,
  );
  return {
    el,
    update(snap) {
      const v = nodeView(n, snap);
      setText(tab, v.tab);
      setClass(tab, "tab", { [`tone-${v.tone}`]: true });
      setText(since, v.since || "—");
      setAttr(since, "hidden", v.since ? null : true);
      setText(role, v.role);
      setClass(el, "card unit", { [v.frame]: !!v.frame });
      list(
        procs,
        v.procs || PROCS.map((p) => ({ name: PROC_NAMES[p], status: "—", box: "", tone: "" })),
        (p) => p.name,
        () => h("li", { class: "proc" }, box(""), h("span", { class: "proc-name" }), h("span", { class: "chip" })),
        (li, p) => {
          setBox(li.children[0], p.box);
          setText(li.children[1], p.name);
          setText(li.children[2], p.status);
          setClass(li.children[2], "chip", { ok: p.tone === "ok", alert: p.tone === "alert" });
        },
      );
      setText(hb, v.heartbeat || "—");
      setText(cmds, v.commands || "—");
      const want = v.foot?.kind === "recover" ? recover : v.foot?.kind === "warn" ? warn : null;
      if (want === recover) {
        setText(recover, v.foot.text);
        recover.disabled = busy();
      }
      if (want === warn) setText(warn, v.foot.text);
      if (want && foot.firstChild !== want) foot.replaceChildren(want);
      if (!want && foot.firstChild) foot.replaceChildren();
    },
  };
}

export function wire(kind) {
  const label = h("span", { class: "wire-label" });
  const line =
    kind === "link"
      ? h(
          "div",
          { class: "wire-line", "aria-hidden": "true" },
          h("span", { class: "wire-seg" }),
          h("span", { class: "wire-x" }, s("svg", { viewBox: "0 0 20 20" }, s("path", { d: "M5 5l10 10M15 5L5 15" }))),
          h("span", { class: "wire-seg" }),
        )
      : h(
          "div",
          { class: "wire-line", "aria-hidden": "true" },
          h("span", { class: "wire-seg" }),
          s("svg", { class: "wire-head", viewBox: "0 0 12 16" }, s("path", { d: "M0 0L12 8L0 16z" })),
        );
  const el = h("div", { class: "wire", role: "img" }, line, label);
  return {
    el,
    update(snap) {
      let text;
      let broken;
      if (kind === "link") {
        const st = snap?.link?.state;
        broken = st !== "ok";
        text = st === "cut" ? "link cut" : st === "ok" ? "heartbeats both ways" : "heartbeat lost";
      } else {
        const p = snap?.plant;
        const flowing = p && p.owner && (p.last_accept_age_ms ?? 1e9) < 200;
        broken = !flowing;
        text = flowing ? `commands, epoch ${p.epoch}` : "no commands";
      }
      setText(label, text);
      setAttr(el, "aria-label", text);
      setClass(el, "wire", { broken });
    },
  };
}

export function sparkline(st, { width = 320, height = 96, seconds = SPARK_S } = {}) {
  const snap = st.snap;
  const now = snap?.t_ns ?? 0;
  const target = snap?.plant?.target_m ?? st.scripts?.target_m ?? 10;
  const from = now - seconds * 1e9;
  const pts = st.alt.filter(([t]) => t >= from);
  const dev = pts.reduce((m, [, a]) => Math.max(m, Math.abs(a - target)), 0);
  const range = Math.max(0.1, dev * 1.25);
  const x = (t) => ((t - from) / (now - from)) * width;
  const y = (a) => height / 2 - ((a - target) / range) * (height / 2 - 8);
  const marks = st.events.filter((e) => e.type === "takeover" && e.rx_ns >= from);
  const lowest = pts.length ? Math.min(...pts.map(([, a]) => a)) : target;
  const desc = pts.length
    ? `Altitude over the last ${seconds} seconds: lowest ${lowest.toFixed(3)} m against a target of ${target.toFixed(1)} m` +
      (marks.length ? `, ${marks.length} takeover${marks.length === 1 ? "" : "s"} marked.` : ".")
    : "No altitude data yet.";
  return s(
    "svg",
    { class: "spark", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": desc },
    s("line", { class: "target", x1: 0, y1: y(target), x2: width, y2: y(target) }),
    marks.map((e) => [
      s("line", { class: "mark", x1: x(e.rx_ns), y1: 4, x2: x(e.rx_ns), y2: height - 4 }),
      s("text", { class: "mark-label", x: Math.min(x(e.rx_ns) + 6, width - 60), y: 16, text: "takeover" }),
    ]),
    pts.length > 1 ? s("polyline", { class: "trace", points: pts.map(([t, a]) => `${x(t).toFixed(1)},${y(a).toFixed(1)}`).join(" ") }) : null,
    s("text", { class: "axis", x: 0, y: height - 2, text: `−${seconds} s` }),
    s("text", { class: "axis", x: width, y: height - 2, "text-anchor": "end", text: "now" }),
  );
}

function droneCard() {
  const tab = h("span", { class: "tab" });
  const live = h("span", { class: "tab time" });
  const alt = h("div", { class: "readout-value" });
  const tgt = h("div", { class: "readout-value dim" });
  const spark = h("div");
  const gap = h("dd");
  const dip = h("dd");
  const el = h(
    "section",
    { class: "card unit", "aria-label": "Drone simulator" },
    h("div", { class: "tabs" }, tab, live),
    h("h2", { class: "unit-name", text: "Drone" }),
    h(
      "div",
      { class: "readouts" },
      h("div", { class: "readout" }, h("div", { class: "readout-label", text: "Altitude" }), alt),
      h("div", { class: "readout" }, h("div", { class: "readout-label", text: "Target" }), tgt),
    ),
    spark,
    h("dl", { class: "facts" }, h("dt", { text: "Longest without a command" }), gap, h("dt", { text: "Largest dip" }), dip),
  );
  return {
    el,
    update(st) {
      const p = st.snap?.plant;
      let t = ["No data", "plain"];
      if (p) {
        const off = Math.abs(p.altitude_m - p.target_m);
        if (p.crashed) t = ["Crashed", "alert"];
        else if (p.held || !p.armed) t = ["On its stand", "plain"];
        else if ((p.last_accept_age_ms ?? 1e9) > 100) t = ["No command", "alerttint"];
        else if (off > 0.1) t = ["Off target", "alerttint"];
        else t = ["Holding altitude", "oktint"];
      }
      setText(tab, t[0]);
      setClass(tab, "tab", { [`tone-${t[1]}`]: true });
      setText(live, p?.held ? "held" : p ? "live" : "—");
      setText(alt, p ? metres(p.altitude_m, 2) : "—");
      setText(tgt, p ? metres(p.target_m, 2) : "—");
      spark.replaceChildren(sparkline(st));
      const tot = st.snap?.flight?.totals;
      setText(gap, tot ? `${tot.longest_gap_ms} ms` : "—");
      setText(dip, tot ? `${metres(tot.biggest_dip_m)} (limit ${tot.dip_limit_m} m)` : "—");
    },
  };
}

export function systemRow() {
  const a = nodeCard("A");
  const link = wire("link");
  const b = nodeCard("B");
  const arrow = wire("arrow");
  const drone = droneCard();
  const el = h("div", { class: "system" }, a.el, link.el, b.el, arrow.el, drone.el);
  return {
    el,
    update(st) {
      for (const part of [a, link, b, arrow]) part.update(st.snap);
      drone.update(st);
    },
  };
}

// ----- the lower area ---------------------------------------------------------------------

export function sentenceEl(story) {
  return h(
    "p",
    { class: "sentence" },
    story.map(([text, tone]) => (tone ? h("span", { class: `hl ${tone}`, text }) : text)),
  );
}

function stories(run) {
  if (!run) return [];
  const steps = run.scenarios.flatMap((sc) => sc.steps.map((st) => ({ ...st, sc: sc.id })));
  const told = steps.filter((st) => st.story);
  if (run.mode === "suite" && run.scenarios.length === 1) return told;
  told.sort((x, y) => (x.t0_rx_ns || 0) - (y.t0_rx_ns || 0));
  return told.slice(-1);
}

function panel(title, note, ...body) {
  const noteEl = h("span", { class: "panel-note", text: note });
  const el = h(
    "section",
    { class: "card panel" },
    h("div", { class: "panel-head" }, h("h2", { class: "panel-title", text: title }), noteEl),
    ...body,
  );
  return { el, noteEl };
}

function storyPanel() {
  const body = h("div");
  const p = panel("How did it go?", "Written from the last run", body);
  let key = "";
  return {
    el: p.el,
    update(st) {
      const told = stories(st.run);
      const running = ["running", "paused"].includes(runStatus());
      const k = JSON.stringify([told.map((x) => x.story), running, st.run?.state]);
      if (k === key) return;
      key = k;
      setText(p.noteEl, running ? "Written as the run goes" : "Written from the last run");
      if (told.length) body.replaceChildren(...told.map((x) => sentenceEl(x.story)));
      else if (running) body.replaceChildren(h("p", { class: "sentence placeholder", text: "Running. The result is written here when the step finishes." }));
      else if (st.run) body.replaceChildren(h("p", { class: "sentence placeholder", text: "The last run has no result to tell yet." }));
      else body.replaceChildren(h("p", { class: "sentence placeholder", text: "No fault injected yet. Pick one on the right." }));
    },
  };
}

export function latestRecord(st) {
  return st.records.reduce((best, r) => (!best || r.t0_rx_ns > best.t0_rx_ns ? r : best), null);
}

export function gridPanel(title = "Cycle by cycle") {
  const body = h("div", { class: "grid-body" });
  const note = h("p", { class: "fineprint" });
  const p = panel(title, "Each square is one 20 ms cycle. Columns are ms from the fault.", body, note);
  let key = null;
  return {
    el: p.el,
    update(st, rec = latestRecord(st), emptyNote = null) {
      const cycleMs = st.snap?.cycle_ms || st.scripts?.cycle_ms || 20;
      const k = rec ? `${rec.scenario}/${rec.step}/${rec.t0_rx_ns}` : `none:${emptyNote}`;
      if (k === key) return;
      const play = key !== null && rec !== null; // animate records that arrive while watching
      key = k;
      setText(p.noteEl, `Each square is one ${cycleMs} ms cycle. Columns are ms from the fault.`);
      const g = grid(rec, { cycleMs, play, caption: rec ? `Cycle by cycle record of step ${rec.step}` : "Empty cycle grid" });
      body.replaceChildren(g.table, g.legend);
      setText(note, rec ? "" : emptyNote || "");
      setAttr(note, "hidden", rec || !emptyNote ? true : null);
    },
  };
}

export function logPanel(limit = 14) {
  const ol = h("ol", { class: "log" });
  const p = panel("Event log", "Times from the injected fault", ol);
  let seenSeq = 0;
  return {
    el: p.el,
    update(st) {
      const t0 = faultTime();
      const now = st.snap?.t_ns ?? 0;
      let evs = st.events.filter((e) => !QUIET.has(e.type));
      if (t0) evs = evs.filter((e) => e.rx_ns >= t0 - 1e6);
      evs = evs.slice(-limit);
      setText(p.noteEl, t0 ? "Times from the injected fault" : "Times before now");
      const fresh = st.lastEventSeq !== seenSeq;
      const reset = resetInjects(st.events);
      if (!evs.length) {
        if (!ol.querySelector(".log-empty")) ol.replaceChildren(h("li", { class: "log-empty", text: "Nothing yet." }));
        return;
      }
      if (ol.querySelector(".log-empty")) ol.replaceChildren();
      list(
        ol,
        evs,
        (e) => `${e.rx_ns}/${e.node}/${e.seq ?? e.type}`,
        () => {
          const li = h("li", { class: fresh && seenSeq ? "new" : "" }, h("span", { class: "log-t" }), h("span", { class: "log-dot", "aria-hidden": "true" }), h("span", { class: "log-body" }, h("span", { class: "tag" }), h("span", { class: "log-text" })));
          return li;
        },
        (li, e) => {
          const line = eventLine(e, reset.has(e.rx_ns));
          setText(li.children[0], t0 ? rel(e.rx_ns, t0) : `−${dur((now - e.rx_ns) / 1e6)}`);
          setClass(li.children[1], "log-dot", { alert: line.tone === "alert", ok: line.tone === "ok" });
          const tag = li.children[2].children[0];
          setText(tag, line.tag);
          setClass(tag, "tag", { alert: line.tone === "alert", ok: line.tone === "ok" });
          setText(li.children[2].children[1], line.text);
        },
      );
      seenSeq = st.lastEventSeq;
    },
  };
}

// ----- the inject panel -------------------------------------------------------------------

/** The selected scenario's results in the current or last run, if it ran. */
function resultsFor(run, id) {
  if (!run || run.mode !== "suite") return null;
  return run.scenarios.find((sc) => sc.id === id) || null;
}

function checkRows(sc, res) {
  const rowsOut = [];
  sc.steps.forEach((step, si) => {
    const sr = res?.steps?.[si];
    if (sc.steps.length > 1) rowsOut.push({ key: `h/${step.id}`, heading: `Step ${step.id} · ${step.name}` });
    step.expect.forEach((ex, i) => rowsOut.push({ key: `${step.id}/${i}`, ex, check: sr?.checks?.[i] || null }));
  });
  return rowsOut;
}

export function banner(res, sc) {
  // A suite under way lists every scenario: the ones still to come have not run yet either.
  if (!res || res.state === "pending") return { text: "Not run yet. These are the checks it will be scored on.", tone: "" };
  const checks = res.steps.flatMap((st) => st.checks);
  const passed = checks.filter((c) => c.state === "passed").length;
  const total = sc.steps.reduce((n, st) => n + st.expect.length, 0);
  if (res.state === "running") return { text: `Running · ${passed} of ${total} checks met so far`, tone: "running" };
  if (res.state === "passed") return { text: `Passed: ${passed} of ${total} checks met`, tone: "ok" };
  const failed = checks.find((c) => c.state === "failed");
  if (failed) return { text: `Failed: ${failed.text}, ${failed.message}`, tone: "alert" };
  return { text: res.message ? `Did not finish: ${res.message}` : "Did not finish.", tone: "alert" };
}

function injectPanel() {
  let selected = readSelected();
  const picker = h("div", { class: "picker", role: "group", "aria-label": "Scenarios" });
  const ladder = h("div", { class: "ladder" });
  const ladderNote = h("span", { class: "panel-note" });
  const does = h("p", { class: "does" });
  const checks = h("div", { class: "checks" });
  const result = h("div", { class: "banner", role: "status" });
  const runLabel = h("span");
  const run = h(
    "button",
    { type: "button", class: "btn go", onclick: () => selected && send({ type: "run_scenario", scenario: selected }) },
    h("span", { class: "play", "aria-hidden": "true" }, s("svg", { viewBox: "0 0 20 20" }, s("path", { d: "M6 4l10 6-10 6z" }))),
    runLabel,
  );
  const reset = h("button", { type: "button", class: "btn", onclick: () => send({ type: "stop_and_reset" }) });
  const record = h("a", { class: "btn", download: "" , text: "Download run record" });
  const chips = statusChips();
  const el = h(
    "section",
    { class: "card panel col-side", "aria-label": "Inject a fault" },
    h("div", { class: "panel-head stacked" }, h("h2", { class: "panel-title", text: "Inject a fault" }), h("span", { class: "panel-note", text: "Pick one to see what should happen before you run it" })),
    chips.el,
    picker,
    h("div", { class: "stack" }, h("h3", { class: "sub-title", text: "Recovery ladder" }), ladder, ladderNote),
    h("div", { class: "stack" }, h("h3", { class: "sub-title", text: "What this does" }), does),
    h("div", { class: "stack" }, h("h3", { class: "sub-title", text: "What should happen" }), checks, result),
    h("div", { class: "actions" }, run, reset, record),
  );
  return {
    el,
    update(st) {
      chips.update(st);
      const cat = catalogue();
      if (!cat.length) {
        setText(does, st.scripts ? "No scenarios could be loaded." : "Waiting for the rig…");
        return;
      }
      if (!cat.some((sc) => sc.id === selected)) selected = cat.find((sc) => sc.id === "primary_silent")?.id || cat[0].id;
      const sc = cat.find((x) => x.id === selected);
      const res = resultsFor(st.run, sc.id);
      const status = runStatus();
      const runningId = ["running", "paused"].includes(status) && st.run?.mode === "suite" && st.run.scenarios.length === 1 ? st.run.scenarios[0].id : null;
      list(
        picker,
        cat,
        (x) => x.id,
        (x) =>
          h(
            "button",
            {
              type: "button",
              class: "pick",
              onclick: () => {
                selected = x.id;
                saveSelected(x.id);
                update(store);
              },
            },
            h("span", { class: "pick-name" }),
            h("span", { class: "pick-level" }),
          ),
        (btn, x) => {
          setText(btn.children[0], x.name);
          setText(btn.children[1], x.level_tag);
          setAttr(btn, "aria-pressed", String(x.id === selected));
          setClass(btn, "pick", { running: x.id === runningId });
        },
      );
      const rungs = st.scripts?.ladder || [];
      list(
        ladder,
        rungs,
        (r) => r.n,
        () => h("div", { class: "rung" }, h("span", { class: "rung-n" }), h("span", { class: "rung-name" })),
        (div, r, i) => {
          setText(div.children[0], r.n);
          setText(div.children[1], r.name);
          setClass(div, "rung", { on: sc.level === i });
          setAttr(div, "aria-current", sc.level === i ? "true" : null);
        },
      );
      setText(ladderNote, sc.ladder_note);
      setText(does, sc.does);
      list(
        checks,
        checkRows(sc, res),
        (r) => r.key,
        (r) =>
          r.heading
            ? h("div", { class: "check-step" })
            : h("div", { class: "check" }, box(""), h("span", { class: "check-text" }), h("span", { class: "chip" }), h("span", { class: "check-why" })),
        (div, r) => {
          if (r.heading) {
            setText(div, r.heading);
            return;
          }
          const m = measured(r.check, r.ex.unit);
          setBox(div.children[0], r.check?.state === "passed" ? "ok" : r.check?.state === "failed" ? "bad" : "");
          setText(div.children[1], r.ex.text);
          setText(div.children[2], m.text);
          setClass(div.children[2], "chip", { ok: m.tone === "ok", alert: m.tone === "alert" });
          setClass(div, "check", { failed: r.check?.state === "failed" });
          const why = r.check?.state === "failed" ? r.check.message : "";
          setText(div.children[3], why);
          setAttr(div.children[3], "hidden", why ? null : true);
        },
      );
      const b = banner(res, sc);
      setText(result, b.text);
      setClass(result, "banner", { ok: b.tone === "ok", alert: b.tone === "alert", running: b.tone === "running" });
      const isBusy = busy();
      run.disabled = isBusy || st.conn !== "open";
      setText(runLabel, runningId === sc.id ? "Running…" : sc.run_label);
      setText(reset, ["running", "paused"].includes(status) ? "Stop and reset" : status === "resetting" ? "Resetting…" : "Reset both nodes");
      reset.disabled = status === "resetting" || st.conn !== "open";
      const url = res && res.state !== "running" ? st.run?.record_url : null;
      setAttr(record, "href", url);
      setAttr(record, "hidden", url ? null : true);
    },
  };
}

// ----- the screen -------------------------------------------------------------------------

let update = () => {};

export function mountConsole(root) {
  const status = statusLine();
  const system = systemRow();
  const story = storyPanel();
  const gridP = gridPanel();
  const log = logPanel();
  const inject = injectPanel();
  root.append(
    status.el,
    system.el,
    h("div", { class: "columns" }, h("div", { class: "col-main" }, story.el, gridP.el, log.el), inject.el),
  );
  update = (st) => {
    const run = st.run;
    const rs = runStatus();
    let caption = "No run yet";
    if (rs === "resetting") caption = "Resetting both nodes";
    else if (run && ["running", "paused"].includes(rs)) {
      const r = st.snap.run;
      caption = `${rs === "paused" ? "Paused" : "Running"} · ${runName(run)}${r.step_index ? ` · step ${r.step_index} of ${r.steps_total}` : ""}`;
    } else if (run) caption = `Last run · ${runName(run)}`;
    status.update(st, caption);
    system.update(st);
    story.update(st);
    const finished = run && !["running", "paused"].includes(rs);
    gridP.update(st, latestRecord(st), finished ? "No handover in this run, so there is no grid to show." : null);
    log.update(st);
    inject.update(st);
  };
  return (st) => update(st);
}
