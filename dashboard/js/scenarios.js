// The Scenarios screen (docs/05, "Gauntlet", mockup I): the gauntlet and the test suite.
// One continuous flight on the left (timeline, totals, handover close-up); the steps and
// their live checks on the right. Every number shown is one the rig measured.

import { gridPanel, nodeView, runName, sentenceEl, statusChips, statusLine } from "./console.js";
import { box, h, list, s, setAttr, setBox, setClass, setText } from "./dom.js";
import { clock, dur, measured, metres } from "./format.js";
import { busy, faultTime, runStatus, send, store } from "./store.js";

const MODE_KEY = "hover.scenarios.mode";
const VIEW = { w: 860, h: 256, x0: 120, x1: 840 };

function readMode() {
  const fromHash = location.hash.split("/")[1];
  if (fromHash === "suite" || fromHash === "gauntlet") return fromHash;
  try {
    return localStorage.getItem(MODE_KEY) || null;
  } catch {
    return null;
  }
}

function saveMode(mode) {
  try {
    localStorage.setItem(MODE_KEY, mode);
  } catch {
    /* private window */
  }
}

/** The run this view shows: the gauntlet's, or the suite's (a full suite or one scenario). */
function viewRun(st, mode) {
  const r = st.run;
  if (!r) return null;
  return r.script === mode ? r : null;
}

// ----- compact system row ---------------------------------------------------------------

function pill(name) {
  const label = h("span", { class: "pill-label", text: name });
  const text = h("span", { class: "pill-text" });
  return { el: h("div", { class: "pill" }, label, text), label, text };
}

function compactSystem() {
  const a = pill("Node A");
  const b = pill("Node B");
  const drone = pill("Drone");
  const linkText = h("span", { class: "wire-label" });
  const link = h("div", { class: "wire inline" }, h("span", { class: "wire-seg", "aria-hidden": "true" }), linkText, h("span", { class: "wire-seg", "aria-hidden": "true" }));
  const arrow = h(
    "div",
    { class: "wire inline short", "aria-hidden": "true" },
    h("span", { class: "wire-seg" }),
    s("svg", { class: "wire-head", viewBox: "0 0 12 16" }, s("path", { d: "M0 0L12 8L0 16z" })),
  );
  const el = h("section", { class: "system compact", "aria-label": "System" }, a.el, link, b.el, arrow, drone.el);
  return {
    el,
    update(st) {
      const snap = st.snap;
      const t0 = faultTime();
      for (const [n, p] of [["A", a], ["B", b]]) {
        const v = nodeView(n, snap);
        const d = snap?.nodes?.[n];
        let text = v.role;
        if (d?.alive && d.role === "PRIMARY") text = `in command · epoch ${d.epoch}`;
        else if (d && !d.alive && d.last_hb_rx_ns) {
          text = d.frozen && t0 ? `silent · fault injected ${dur((snap.t_ns - t0) / 1e6)} ago` : `silent for ${dur((snap.t_ns - d.last_hb_rx_ns) / 1e6)}`;
        } else if (d?.alive) text = `${v.tab.toLowerCase()} · epoch ${d.epoch}`;
        setText(p.text, text);
        setClass(p.label, "pill-label", { [`tone-${v.tone}`]: true });
      }
      const ls = snap?.link?.state;
      setText(linkText, ls === "cut" ? "link cut" : ls === "ok" ? "heartbeats" : "heartbeat lost");
      setClass(link, "wire inline", { broken: ls !== "ok" });
      const p = snap?.plant;
      const flowing = p && p.owner && (p.last_accept_age_ms ?? 1e9) < 200;
      setClass(arrow, "wire inline short", { broken: !flowing });
      setText(drone.text, p ? `${metres(p.altitude_m, 2)} · target ${metres(p.target_m, 2)}` : "—");
      setClass(drone.label, "pill-label", { "tone-oktint": p && !p.crashed, "tone-alert": p?.crashed });
    },
  };
}

// ----- the flight so far ------------------------------------------------------------------

function steps(run) {
  return run ? run.scenarios.flatMap((sc) => sc.steps.map((st) => ({ ...st, scenario: sc.id }))) : [];
}

/** The steps on this flight's timeline: all of a gauntlet's, or one suite scenario's. */
function flightSteps(run) {
  if (!run || run.mode !== "suite") return steps(run);
  const sc =
    run.scenarios.find((x) => x.state === "running") ||
    [...run.scenarios].reverse().find((x) => x.state !== "pending") ||
    run.scenarios[0];
  return sc.steps.map((st) => ({ ...st, scenario: sc.id }));
}

/** The SVG timeline of one flight (docs/05): steps, who held command, the standby, altitude. */
function timeline(st, run) {
  const f = run ? st.snap?.flight : null; // the flight belongs to the run this view shows
  const now = st.snap?.t_ns ?? 0;
  const { w, h: H, x0, x1 } = VIEW;
  const svgAttrs = { class: "timeline", viewBox: `0 0 ${w} ${H}`, role: "img" };
  if (!f) {
    return s(
      "svg",
      { ...svgAttrs, "aria-label": "No flight yet." },
      s("text", { x: x0, y: 120, class: "tl-empty", text: run ? "Resetting both nodes; the flight starts when they are ready." : "No flight yet. Run the gauntlet to start one." }),
    );
  }
  const end = f.end_ns ?? now;
  const elapsed = (end - f.start_ns) / 1e9;
  // Scale to the whole flight: what has been flown, plus the steps still to come at the
  // pace of those already done (3 s each before any is done), so markers do not pile up.
  const all0 = flightSteps(run);
  const done = all0.filter((x) => x.state === "passed" || x.state === "failed").length;
  const left = all0.filter((x) => x.state === "pending" || x.state === "running").length;
  const pace = done ? elapsed / done : 3;
  const estimate = elapsed + left * pace;
  const tick = estimate > 150 ? 30 : estimate > 50 ? 15 : 5;
  const span = Math.max(tick * 2, Math.ceil((estimate * 1.04 + 0.5) / tick) * tick);
  const x = (t) => x0 + ((t - f.start_ns) / 1e9 / span) * (x1 - x0);
  const xEnd = x(end);
  const parts = [];

  // Row labels.
  [["Steps", 35], ["In command", 81], ["Standby", 129], ["Altitude", 190]].forEach(([t, y]) =>
    parts.push(s("text", { x: 0, y, class: "tl-row", text: t })),
  );

  // Who held command.
  f.owner.forEach(([t, node, epoch], i) => {
    const t1 = i + 1 < f.owner.length ? f.owner[i + 1][0] : end;
    const xa = Math.max(x0, x(t));
    const wd = Math.max(1, x(t1) - xa);
    const cls = node === "B" ? "tl-own b" : node === "A" ? "tl-own a" : "tl-own none";
    parts.push(s("rect", { class: cls, x: xa, y: 62, width: wd, height: 32, rx: 6 }));
    const label = node ? (wd > 96 ? `${node} · epoch ${epoch}` : wd > 22 ? node : "") : wd > 70 ? "nobody" : "";
    if (label) parts.push(s("text", { class: `tl-own-t ${node === "B" ? "b" : ""}`, x: xa + wd / 2, y: 83, "text-anchor": "middle", text: label }));
  });

  // Which node was a healthy standby.
  f.standby.forEach(([t, node], i) => {
    const t1 = i + 1 < f.standby.length ? f.standby[i + 1][0] : end;
    const xa = Math.max(x0, x(t));
    const wd = Math.max(1, x(t1) - xa);
    parts.push(s("rect", { class: node ? "tl-sb" : "tl-sb none", x: xa, y: 110, width: wd, height: 30, rx: 6 }));
    const label = node ? (wd > 22 ? node : "") : wd > 50 ? "none" : "";
    if (label) parts.push(s("text", { class: `tl-sb-t ${node ? "" : "none"}`, x: xa + wd / 2, y: 130, "text-anchor": "middle", text: label }));
  });

  // Not flown yet.
  const running = ["running", "paused", "resetting"].includes(runStatus()) && !f.end_ns;
  const unflown = all0.some((x) => x.state === "pending");
  if ((running || unflown) && xEnd < x1 - 40) {
    parts.push(s("rect", { class: "tl-future", x: xEnd + 4, y: 62, width: x1 - xEnd - 4, height: 32, rx: 6 }));
    const why = running ? "not flown yet" : "not flown: the run stopped";
    parts.push(s("text", { class: "tl-future-t", x: (xEnd + x1) / 2, y: 83, "text-anchor": "middle", text: why }));
  }

  // Altitude.
  const target = st.snap?.plant?.target_m ?? 10;
  const pts = st.alt.filter(([t]) => t >= f.start_ns && t <= end);
  const dev = pts.reduce((m, [, a]) => Math.max(m, Math.abs(a - target)), 0);
  const range = Math.max(0.1, dev * 1.15);
  const y = (a) => 186 - Math.max(-1, Math.min(1, (a - target) / range)) * 36;
  parts.push(s("line", { class: "tl-target", x1: x0, y1: 186, x2: x1, y2: 186 }));
  if (pts.length > 1) {
    parts.push(s("polyline", { class: "tl-alt", points: pts.map(([t, a]) => `${x(t).toFixed(1)},${y(a).toFixed(1)}`).join(" ") }));
  }
  parts.push(s("text", { class: "tl-scale", x: x1, y: 148, "text-anchor": "end", text: `±${range.toFixed(2)} m` }));

  // Step markers: done and running where they happened, pending spread over what is left.
  const all = all0;
  const pending = all.filter((x) => !x.t0_rx_ns);
  const free0 = Math.min(x1 - 12, xEnd + 40);
  all.forEach((stp) => {
    let cx;
    if (stp.t0_rx_ns) cx = x(stp.t0_rx_ns);
    else {
      const i = pending.indexOf(stp);
      cx = pending.length === 1 ? (free0 + x1) / 2 : free0 + ((x1 - 12 - free0) * i) / Math.max(1, pending.length - 1);
    }
    const cls = stp.state === "passed" ? "done" : stp.state === "failed" ? "failed" : stp.state === "running" ? "running" : "pending";
    // The timeline is rebuilt every frame while the flight is live: start the running step's
    // pulse as far in as it already is, so it plays once from the injection, not every frame.
    const age = stp.t0_rx_ns ? Math.max(0, (now - stp.t0_rx_ns) / 1e6) : 1e6;
    const style = cls === "running" ? { animationDelay: `${-Math.round(age)}ms` } : null;
    parts.push(s("circle", { class: `tl-step ${cls}`, cx, cy: 30, r: 12, style }));
    parts.push(s("text", { class: `tl-step-t ${cls}`, x: cx, y: 35, "text-anchor": "middle", text: String(stp.id) }));
  });

  // Command gap at each handover.
  for (const rec of st.records) {
    if (rec.t0_rx_ns < f.start_ns) continue;
    parts.push(s("text", { class: "tl-gap", x: x(rec.t0_rx_ns) + 8, y: 56, text: `${rec.summary.gap_ms} ms` }));
  }

  // Now.
  if (!f.end_ns) {
    parts.push(s("line", { class: "tl-now", x1: xEnd, y1: 48, x2: xEnd, y2: 226 }));
    parts.push(s("text", { class: "tl-now-t", x: Math.min(xEnd + 6, x1 - 24), y: 218, text: "now" }));
  }

  // Time axis.
  for (let t = 0; t <= span; t += tick) {
    const xt = x0 + (t / span) * (x1 - x0);
    parts.push(s("text", { class: "tl-axis", x: xt, y: 248, "text-anchor": t === span ? "end" : t === 0 ? "start" : "middle", text: clock(t * 1000) }));
  }

  // A plain-words description for screen readers.
  const said = f.owner
    .filter(([, n]) => n)
    .map(([t, n, e]) => `Node ${n} in command from ${clock((t - f.start_ns) / 1e6)} at epoch ${e}`)
    .join("; ");
  const label = `Flight timeline, ${clock(elapsed * 1000)} so far. ${said || "Nobody in command yet"}. ${all.filter((x) => x.state === "passed").length} of ${all.length} steps passed.`;
  return s("svg", { ...svgAttrs, "aria-label": label }, parts);
}

function totals() {
  const el = h("div", { class: "totals" });
  const tile = (label) => {
    const v = h("span", { class: "total-value" });
    const n = h("span", { class: "total-note" });
    el.append(h("div", { class: "total" }, h("span", { class: "total-label", text: label }), v, n));
    return [v, n];
  };
  const handovers = tile("Handovers");
  const gap = tile("Longest gap");
  const dip = tile("Biggest dip");
  const checks = tile("Checks passed");
  return {
    el,
    update(st, run) {
      const f = run ? st.snap?.flight : null;
      const t = f?.totals;
      const r = run ? st.snap?.run : null;
      setText(handovers[0], t ? String(t.handovers) : "—");
      const owners = [];
      for (const [, n] of f?.owner || []) if (n && n !== owners[owners.length - 1]) owners.push(n);
      const trail = owners.length > 1 ? owners.slice(1).map((n, i) => `${owners[i]} to ${n}`).join(", then ") : "none yet";
      setText(handovers[1], trail);
      setText(gap[0], t ? `${t.longest_gap_ms} ms` : "—");
      const where = (label) => {
        if (label === null || label === undefined) return "";
        const text = String(label);
        return text.includes("/") ? `in ${text.split("/")[0].replaceAll("_", " ")}` : `in step ${text}`;
      };
      setText(gap[1], t ? where(t.longest_gap_step) : "");
      setText(dip[0], t ? metres(t.biggest_dip_m) : "—");
      setText(dip[1], t ? `limit ${t.dip_limit_m} m` : "");
      setText(checks[0], r?.checks_total ? `${r.checks_passed} of ${r.checks_total}` : "—");
      const left = r?.checks_total ? r.checks_total - r.checks_passed - r.checks_failed : 0;
      setText(checks[1], r?.checks_failed ? `${r.checks_failed} failed` : ["running", "paused"].includes(r?.status) && left ? `${left} still to check` : "");
    },
  };
}

function flightPanel() {
  const body = h("div", { class: "grid-scroll" });
  const t = totals();
  const el = h(
    "section",
    { class: "card panel" },
    h("div", { class: "panel-head" }, h("h2", { class: "panel-title", text: "The flight so far" }), h("span", { class: "panel-note", text: "One continuous flight, no resets between steps" })),
    body,
    t.el,
  );
  const note = el.querySelector(".panel-note");
  let drawn = null;
  return {
    el,
    update(st, run, mode) {
      setText(note, mode === "suite" ? "Each scenario flies from a fresh reset" : "One continuous flight, no resets between steps");
      // Rebuilding the SVG costs a few ms a frame, on a host the rig and nodes may share; once
      // the flight has ended (or before one starts) it only changes when its inputs do.
      const key = timelineKey(st, run);
      if (key === null || key !== drawn) body.replaceChildren(timeline(st, run));
      drawn = key;
      t.update(st, run);
    },
  };
}

/** Everything a finished (or absent) flight's timeline is drawn from; null while it is live. */
function timelineKey(st, run) {
  const f = run ? st.snap?.flight : null;
  if (f && !f.end_ns) return null; // live: the "now" line moves every frame
  const stepsKey = flightSteps(run).map((x) => [x.id, x.state, x.t0_rx_ns]);
  const pts = f ? st.alt.filter(([t]) => t >= f.start_ns && t <= f.end_ns) : [];
  return JSON.stringify([
    Boolean(run),
    f && [f.start_ns, f.end_ns, f.owner.length, f.standby.length],
    stepsKey,
    st.records.length,
    runStatus(),
    st.snap?.plant?.target_m,
    pts.length,
    pts[0]?.[0],
  ]);
}

// ----- handover close-up ------------------------------------------------------------------

function closeUp() {
  const picks = h("div", { class: "picks", role: "group", "aria-label": "Pick a handover" });
  const story = h("div");
  const g = gridPanel("Handover close-up");
  let selected = null;
  let picked = false; // the close-up follows the newest handover until one is picked
  const head = g.el.querySelector(".panel-head");
  head.after(picks, story);
  return {
    el: g.el,
    update(st, run) {
      const recs = run ? st.records.slice().sort((p, q) => p.t0_rx_ns - q.t0_rx_ns) : [];
      const keyOf = (r) => `${r.scenario}/${r.step}/${r.t0_rx_ns}`;
      if (!picked || !recs.some((r) => keyOf(r) === selected)) {
        picked = false;
        selected = recs.length ? keyOf(recs[recs.length - 1]) : null;
      }
      list(
        picks,
        recs,
        keyOf,
        (r) =>
          h(
            "button",
            {
              type: "button",
              class: "handover",
              onclick: () => {
                selected = keyOf(r);
                picked = true;
                refresh(store);
              },
            },
            h("span", { class: "handover-step" }),
            h("span", { class: "handover-name" }),
            h("span", { class: "handover-gap" }),
          ),
        (btn, r) => {
          const sm = r.summary;
          setText(btn.children[0], run?.mode === "suite" ? r.scenario.replaceAll("_", " ") : `step ${r.step}`);
          setText(btn.children[1], `${sm.failed} to ${sm.survivor}, ${sm.kind}`);
          setText(btn.children[2], `${sm.gap_ms} ms`);
          setAttr(btn, "aria-pressed", String(keyOf(r) === selected));
          const where = run?.mode === "suite" ? r.scenario.replaceAll("_", " ") : `Step ${r.step}`;
          setAttr(btn, "aria-label", `${where}: Node ${sm.failed} to Node ${sm.survivor}, ${sm.kind}; the drone went ${sm.gap_ms} ms without a command`);
        },
      );
      const rec = recs.find((r) => keyOf(r) === selected) || null;
      const stp = rec && steps(run).find((x) => x.id === rec.step && x.scenario === rec.scenario);
      const k = JSON.stringify(stp?.story || null);
      if (story.dataset.key !== k) {
        story.dataset.key = k;
        story.replaceChildren(stp?.story ? sentenceEl(stp.story) : h("p", { class: "sentence placeholder", text: rec ? "" : "No handover yet. Steps 3 and 7 of the gauntlet hand over; their cycles show here." }));
      }
      g.update(st, rec, null);
    },
  };
}

// Redraws the whole screen (a handover button changes what the close-up shows).
let refresh = () => {};

// ----- the step list ----------------------------------------------------------------------

/** A compact chip for a finished step: its key measurement ("takeover 85 ms"). */
function stepChip(stp, info) {
  if (stp.state === "pending") return null;
  // On connect the run arrives before the first snapshot (docs/03): no snapshot, no clock yet.
  if (stp.state === "running") return { text: stp.t0_rx_ns && store.snap ? `running ${dur((store.snap.t_ns - stp.t0_rx_ns) / 1e6)}` : "starting", tone: "alert" };
  if (stp.state === "failed") return { text: "failed", tone: "alert" };
  const pairs = (info?.expect || []).map((ex, i) => ({ ex, c: stp.checks[i] })).filter((p) => p.c?.state === "passed" && p.c.measured !== null);
  const pick =
    pairs.find((p) => p.ex.unit === "ms") || pairs.find((p) => p.ex.unit === "at_ms" && p.ex.short !== "roles") || pairs.find((p) => p.ex.unit === "at_ms");
  if (!pick) return { text: "passed", tone: "ok" };
  return { text: `${pick.ex.short} ${measured(pick.c, pick.ex.unit).text}`, tone: "ok" };
}

function checkList(stp, info) {
  return (info?.expect || []).map((ex, i) => ({ ex, c: stp.checks[i] || null, key: `${stp.id}/${i}` }));
}

function stepItem() {
  const num = h("span", { class: "step-num" });
  const name = h("span", { class: "step-name" });
  const tag = h("span", { class: "step-tag" });
  const outcome = h("span", { class: "step-outcome" });
  const chip = h("span", { class: "chip" });
  const checks = h("div", { class: "step-checks" });
  const why = h("p", { class: "step-why" });
  const li = h(
    "li",
    { class: "step" },
    h(
      "div",
      { class: "step-row" },
      box(""),
      h("div", { class: "step-main" }, h("div", { class: "step-title" }, num, name, tag, chip), outcome),
    ),
    why,
    checks,
  );
  li._parts = { num, name, tag, outcome, chip, checks, why };
  return li;
}

/** Fill a step row. opts.open shows its checks (default: while it runs or after it failed);
 * opts.compact hides its "what should happen" line (a finished step during a run: its chip says
 * how it went, and the Now card shows the step in focus in full). */
function updateStep(li, stp, info, opts = {}) {
  const p = li._parts;
  setText(p.num, String(stp.id));
  setText(p.name, stp.name);
  setText(p.tag, info?.target || "");
  setAttr(p.tag, "hidden", info?.target ? null : true);
  setText(p.outcome, info?.outcome || "");
  const c = stepChip(stp, info);
  setText(p.chip, c?.text || "");
  setAttr(p.chip, "hidden", c ? null : true);
  setClass(p.chip, "chip", { ok: c?.tone === "ok", alert: c?.tone === "alert" });
  setClass(li, "step", { running: stp.state === "running", failed: stp.state === "failed", pending: stp.state === "pending", compact: Boolean(opts.compact) });
  setBox(li.querySelector(".box"), stp.state === "passed" ? "ok" : stp.state === "failed" ? "bad" : stp.state === "running" ? "wait" : "");
  const open = opts.open ?? (stp.state === "running" || stp.state === "failed");
  setText(p.why, stp.state === "failed" ? stp.message : "");
  setAttr(p.why, "hidden", stp.state === "failed" && stp.message ? null : true);
  list(
    p.checks,
    open ? checkList(stp, info) : [],
    (r) => r.key,
    () => h("div", { class: "check small" }, box(""), h("span", { class: "check-text" }), h("span", { class: "chip" }), h("span", { class: "check-why" })),
    (div, r) => {
      const m = measured(r.c, r.ex.unit);
      setBox(div.children[0], r.c?.state === "passed" ? "ok" : r.c?.state === "failed" ? "bad" : "");
      setText(div.children[1], r.ex.text);
      const unchecked = stp.state === "failed" && (!r.c || r.c.state === "pending");
      setText(div.children[2], unchecked ? "not checked" : r.c ? m.text : "not yet");
      setClass(div.children[2], "chip", { ok: m.tone === "ok", alert: m.tone === "alert" });
      setClass(div, "check small", { failed: r.c?.state === "failed" });
      const msg = r.c?.state === "failed" ? `${r.c.message}${r.c.limit !== null && r.c.limit !== undefined ? ` (limit ${r.c.limit})` : ""}` : "";
      setText(div.children[3], msg);
      setAttr(div.children[3], "hidden", msg ? null : true);
    },
  );
}

// ----- the right-hand panel ---------------------------------------------------------------

function runPanel() {
  // The name, then what it means on its own line: "Gauntlet" is an idiom, not a description.
  const titleName = h("span");
  const titleMeaning = h("span", { class: "panel-meaning" });
  const title = h("h2", { class: "panel-title" }, titleName, titleMeaning);
  const note = h("span", { class: "panel-note" });
  const progress = h("div", { class: "progress", "aria-hidden": "true" });
  const summary = h("span", { class: "progress-text" });
  const stopped = h("div", { class: "banner alert", role: "status" });
  const stepsOl = h("ol", { class: "steps" });
  // The Now card: the step in focus, in full, above the list, so it is on screen however far
  // the run has gone (docs/05). The list below keeps the order.
  const focusHead = h("div", { class: "focus-head" });
  const focusOl = h("ol", { class: "focus-list" });
  const focus = h("div", { class: "focus-step", role: "status" }, focusHead, focusOl);
  const goLabel = h("span");
  const go = h(
    "button",
    { type: "button", class: "btn go", onclick: () => send({ type: "run", script: go.dataset.script }) },
    h("span", { class: "play", "aria-hidden": "true" }, s("svg", { viewBox: "0 0 20 20" }, s("path", { d: "M6 4l10 6-10 6z" }))),
    goLabel,
  );
  const pause = h(
    "button",
    { type: "button", class: "btn", onclick: () => send({ type: runStatus() === "paused" ? "resume" : "pause_after_step" }) },
    s("svg", { class: "icon", viewBox: "0 0 20 20", "aria-hidden": "true" }, s("path", { d: "M6 4v12M14 4v12" })),
    h("span"),
  );
  const stop = h("button", { type: "button", class: "btn", onclick: () => send({ type: "stop_and_reset" }) });
  const record = h("a", { class: "btn", download: "", text: "Download run record" });
  const fine = h("p", { class: "fineprint" });
  const chips = statusChips();
  // The status and the buttons come first, so they are on screen without scrolling past the
  // ten steps; the note on what a failure does stays with them.
  const el = h(
    "section",
    { class: "card panel col-side" },
    h("div", { class: "panel-head stacked" }, title, note),
    chips.el,
    h("div", { class: "actions" }, go, pause, stop, record),
    fine,
    h("div", { class: "stack" }, progress, summary),
    stopped,
    focus,
    stepsOl,
  );
  return {
    el,
    update(st, run, mode, scriptInfo) {
      chips.update(st);
      const sc = scriptInfo?.scenarios || [];
      const isG = mode === "gauntlet";
      const n = isG ? sc[0]?.steps.length || 0 : sc.length;
      setText(titleName, isG ? "Gauntlet" : "Test suite");
      setText(titleMeaning, isG ? `${n} failures, one flight` : `${n} scenarios, each from a reset`);
      setText(
        note,
        isG
          ? "No resets between steps: each step waits for its checks before the next one starts."
          : "A failure is recorded and the suite carries on.",
      );
      // One row per gauntlet step, or per suite scenario.
      const rows = isG
        ? (sc[0]?.steps || []).map((info, i) => {
            const res = run?.scenarios[0]?.steps[i];
            return { key: `g/${info.id}`, info, stp: res || { id: info.id, name: info.name, state: "pending", checks: [] } };
          })
        : sc.map((info, n) => {
            const res = run?.scenarios.find((x) => x.id === info.id);
            const live = res?.steps.find((x) => x.state === "running" || x.state === "failed") || res?.steps[res.steps.length - 1];
            const liveInfo = live ? info.steps.find((x) => x.id === live.id) : info.steps[0];
            return {
              key: `s/${info.id}`,
              info: { ...liveInfo, target: info.level_tag, outcome: info.steps.map((x) => x.name).join(", then ") },
              stp: res
                ? { ...(live || {}), id: n + 1, name: info.name, state: res.state, message: res.message || live?.message, checks: live?.checks || [] }
                : { id: n + 1, name: info.name, state: "pending", checks: [] },
            };
          });
      list(progress, rows, (r) => r.key, () => h("span", { class: "seg" }), (seg, r) => setClass(seg, "seg", { done: r.stp.state === "passed", running: r.stp.state === "running", failed: r.stp.state === "failed" }));
      const passed = rows.filter((r) => r.stp.state === "passed").length;
      const failed = rows.filter((r) => r.stp.state === "failed").length;
      const runningRow = rows.find((r) => r.stp.state === "running");
      const word = isG ? "step" : "scenario";
      const what = runningRow ? (isG ? `${word} ${runningRow.stp.id}` : runningRow.stp.name) : "";
      setText(summary, `${passed} of ${rows.length} passed${runningRow ? ` · ${what} running` : ""} · ${failed} failed`);

      // The step in focus: the one running; else the one that failed; else, while the run is
      // paused or between steps, the one just finished. None before a run or after it passed.
      const status = runStatus();
      const failedRow = rows.find((r) => r.stp.state === "failed");
      const live = run && ["running", "paused"].includes(status);
      const lastDone = [...rows].reverse().find((r) => r.stp.state === "passed");
      const focusRow = run ? runningRow || failedRow || (live ? lastDone : null) : null;
      if (focusRow) {
        const of = `${word} ${focusRow.stp.id} of ${rows.length}`;
        const s = focusRow.stp.state;
        setText(focusHead, s === "running" ? `Now · ${of}` : s === "failed" ? `Stopped here · ${of}` : `Just finished · ${of}`);
      }
      setAttr(focus, "hidden", focusRow ? null : true);
      list(focusOl, focusRow ? [focusRow] : [], (r) => r.key, stepItem, (li, r) => updateStep(li, r.stp, r.info, { open: true }));
      list(stepsOl, rows, (r) => r.key, stepItem, (li, r) =>
        updateStep(li, r.stp, r.info, { open: focusRow ? false : undefined, compact: Boolean(run) && r.stp.state !== "pending" }),
      );

      // Stopped on a failure: say where, and that the drone is still flying.
      const showStop = isG && run && run.state === "failed" && failedRow;
      const owner = st.snap?.plant?.owner;
      setText(
        stopped,
        showStop
          ? `Stopped at step ${failedRow.stp.id}: ${failedRow.stp.message}. Nothing more was injected and nothing was reset${owner ? `; Node ${owner} is still flying the drone` : ""}.`
          : "",
      );
      setAttr(stopped, "hidden", showStop ? null : true);

      const mine = run && ["running", "paused"].includes(status);
      go.dataset.script = mode;
      setText(goLabel, isG ? "Run the gauntlet" : "Run the test suite");
      go.disabled = busy() || st.conn !== "open";
      setAttr(go, "hidden", mine ? true : null);
      setText(pause.lastChild, status === "paused" ? "Continue" : "Pause after this step");
      const icon = pause.querySelector("path");
      setAttr(icon, "d", status === "paused" ? "M6 4l10 6-10 6z" : "M6 4v12M14 4v12");
      setAttr(icon, "fill", status === "paused" ? "currentColor" : "none");
      setAttr(pause, "hidden", mine ? null : true);
      setText(stop, mine ? "Stop and reset" : status === "resetting" ? "Resetting…" : "Reset both nodes");
      stop.disabled = status === "resetting" || st.conn !== "open";
      const url = run && !["running", "paused"].includes(run.state) && run.state !== "pending" ? run.record_url : null;
      setAttr(record, "href", url);
      setAttr(record, "hidden", url ? null : true);
      setText(
        fine,
        isG
          ? "If any check fails, the run stops at that step and keeps the drone flying, so you can inspect what happened."
          : "Each scenario starts from a reset: Node A primary at epoch 1, Node B standby.",
      );
    },
  };
}

// ----- the screen -------------------------------------------------------------------------

export function mountScenarios(root) {
  const status = statusLine({ compact: true });
  let mode = readMode();
  const switcher = h("div", { class: "segmented", role: "group", "aria-label": "Mode" });
  for (const [m, label] of [["suite", "Test suite"], ["gauntlet", "Gauntlet"]]) {
    switcher.append(
      h("button", {
        type: "button",
        "data-mode": m,
        text: label,
        onclick: () => {
          mode = m;
          saveMode(m);
          history.replaceState(null, "", `#scenarios/${m}`);
          update(store);
        },
      }),
    );
  }
  status.extra.append(switcher);
  const system = compactSystem();
  const flight = flightPanel();
  const close = closeUp();
  const side = runPanel();
  root.append(status.el, system.el, h("div", { class: "columns" }, h("div", { class: "col-main" }, flight.el, close.el), side.el));

  function update(st) {
    const hashMode = location.hash.split("/")[1];
    if (hashMode === "suite" || hashMode === "gauntlet") mode = hashMode;
    if (!mode) mode = st.run?.script === "suite" ? "suite" : "gauntlet";
    for (const b of switcher.children) setAttr(b, "aria-pressed", String(b.dataset.mode === mode));
    const run = viewRun(st, mode);
    const info = st.scripts?.scripts?.[mode];
    const r = st.snap?.run;
    const rs = runStatus();
    const name = mode === "gauntlet" ? "Gauntlet" : "Test suite";
    let caption = `${name} · not run yet`;
    const f = st.snap?.flight;
    const flown = f ? clock(((f.end_ns ?? st.snap.t_ns) - f.start_ns) / 1e6) : null;
    if (run && ["running", "paused"].includes(rs)) {
      const done = r.steps_passed + r.steps_failed;
      let where = r.step_index ? `step ${r.step_index} of ${r.steps_total}` : done ? "between steps" : "resetting both nodes";
      if (rs === "paused") where = done ? `paused after step ${done} of ${r.steps_total}` : "paused before step 1";
      caption = `${name} · ${where}${flown ? ` · ${flown} into the flight` : ""}`;
    } else if (run) {
      caption = `${name} · ${run.state}${flown ? ` · ${flown} flight` : ""}`;
    } else if (st.run && busy()) {
      caption = `${name} · another run is under way (${runName(st.run)})`;
    }
    status.update(st, caption);
    const hand = f?.totals?.handovers ?? 0;
    setText(status.epochNote, run ? `${hand} handover${hand === 1 ? "" : "s"} so far` : "goes up by 1 at each takeover");
    system.update(st);
    flight.update(st, run, mode);
    close.update(st, run);
    side.update(st, run, mode, info);
  }
  refresh = update;
  return update;
}
