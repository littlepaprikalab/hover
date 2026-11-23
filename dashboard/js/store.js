// The connection to the rig and everything it has sent (docs/03, "dashboard WebSocket").
// The store only keeps messages; screens read it and render. Commands go back with send().

const MAX_EVENTS = 400;
const MAX_ALT = 6000;
const RETRY_MS = 2000;

export const store = {
  conn: "connecting", // connecting (never connected yet), open, lost
  url: "",
  scripts: null, // the scripts message
  snap: null, // the latest snapshot
  run: null, // the latest run_update
  records: [], // cycle_record messages of the current run
  events: [], // node and rig events, oldest first
  alt: [], // [rx_ns, altitude_m]
  notices: [], // {id, level, text}
  lastEventSeq: 0, // increases with every event received, for "new" highlighting
};

const listeners = new Set();
let ws = null;
let pending = false;
let noticeId = 0;

export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

// Screens redraw on each snapshot (10 times a second) and at once for discrete news (a run
// update, a cycle record, a notice, the connection). Events and altitude samples wait for
// the next snapshot: redrawing on every message would cost the host CPU the nodes need.
function changed(urgent = true) {
  if (!urgent || pending) return;
  pending = true;
  requestAnimationFrame(() => {
    pending = false;
    for (const fn of listeners) fn(store);
  });
}

export function notify(text, level = "info") {
  const id = ++noticeId;
  store.notices.push({ id, level, text });
  changed();
  setTimeout(() => {
    store.notices = store.notices.filter((n) => n.id !== id);
    changed();
  }, level === "error" ? 8000 : 5000);
}

function onMessage(m) {
  switch (m.type) {
    case "scripts":
      store.scripts = m;
      break;
    case "snapshot":
      store.snap = m;
      break;
    case "run_update":
      if (!store.run || store.run.run_id !== m.run_id) store.records = []; // a new run
      store.run = m;
      break;
    case "cycle_record": {
      const same = (r) => r.step === m.step && r.scenario === m.scenario && r.t0_rx_ns === m.t0_rx_ns;
      if (!store.records.some(same)) store.records.push(m);
      break;
    }
    case "event":
      store.events.push(m.event);
      store.lastEventSeq += 1;
      if (store.events.length > MAX_EVENTS) store.events.splice(0, store.events.length - MAX_EVENTS);
      changed(false);
      return;
    case "altitude":
      if (m.replace) store.alt = m.samples.slice();
      else store.alt.push(...m.samples);
      if (store.alt.length > MAX_ALT) store.alt.splice(0, store.alt.length - MAX_ALT);
      changed(false);
      return;
    case "notice":
      notify(m.text, m.level);
      return;
    default:
      return;
  }
  changed();
}

export function connect() {
  const proto = location.protocol === "https:" ? "wss:" : "ws:";
  store.url = `${proto}//${location.host}/ws`;
  ws = new WebSocket(store.url);
  ws.addEventListener("open", () => {
    store.conn = "open";
    // A fresh connection sends everything again (docs/03), so start clean.
    store.events = [];
    store.records = [];
    store.run = null;
    changed();
  });
  ws.addEventListener("message", (ev) => {
    try {
      onMessage(JSON.parse(ev.data));
    } catch (err) {
      console.error("bad message from the rig", err);
    }
  });
  ws.addEventListener("close", () => {
    if (store.conn === "open") store.conn = "lost";
    ws = null;
    changed();
    setTimeout(connect, RETRY_MS);
  });
}

export function send(msg) {
  if (!ws || ws.readyState !== WebSocket.OPEN) {
    notify("Not connected to the rig.", "error");
    return false;
  }
  ws.send(JSON.stringify(msg));
  return true;
}

// ----- questions screens ask of the store ------------------------------------------------

/** The run's status from the latest snapshot: idle, resetting, running, paused, passed... */
export function runStatus() {
  return store.snap?.run?.status || "idle";
}

export function busy() {
  return ["running", "paused", "resetting"].includes(runStatus()) || Boolean(store.snap?.run?.finishing);
}

/** The most recent fault the rig injected, leaving out the injects a reset makes. */
export function lastInject() {
  let inReset = false;
  let found = null;
  for (const e of store.events) {
    if (e.node !== "rig") continue;
    if (e.type === "reset_started") inReset = true;
    else if (e.type === "reset_done" || e.type === "run_finished") inReset = false;
    else if (e.type === "inject" && !inReset) found = e;
  }
  return found;
}

/** When the latest fault was injected: the screens show times relative to it. */
export function faultTime() {
  const steps = (store.run?.scenarios || []).flatMap((sc) => sc.steps);
  const t0s = steps.map((st) => st.t0_rx_ns).filter((t) => t);
  const inject = lastInject()?.rx_ns;
  const all = [...t0s, ...(inject ? [inject] : [])];
  return all.length ? Math.max(...all) : null;
}

/** Scenario info from the scripts message, by id, across the suite and the baseline demo. */
export function catalogue() {
  const s = store.scripts?.scripts || {};
  return [...(s.suite?.scenarios || []), ...(s.demo_baseline?.scenarios || [])];
}
