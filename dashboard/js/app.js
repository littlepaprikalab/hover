// Entry point: connect to the rig, route between screens, keep the header and banners current.

import { mountConsole } from "./console.js";
import { mountScenarios } from "./scenarios.js";
import { h, list, setAttr, setClass, setText } from "./dom.js";
import { connect, store, subscribe } from "./store.js";

const SKINS = [
  { id: "chart", name: "Chart" },
  { id: "logbook", name: "Logbook" },
  { id: "placard", name: "Placard" },
];
const SKIN_KEY = "hover.skin";

const screens = {};
const updaters = {};

function stored(key) {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

function keep(key, value) {
  try {
    localStorage.setItem(key, value);
  } catch {
    /* private window: the choice lasts for this page only */
  }
}

// ----- skins ------------------------------------------------------------------------------

function setSkin(id) {
  if (!SKINS.some((s) => s.id === id)) id = SKINS[0].id;
  document.documentElement.dataset.skin = id;
  keep(SKIN_KEY, id);
  renderSkins();
}

function renderSkins() {
  const current = document.documentElement.dataset.skin;
  list(
    document.getElementById("skins"),
    SKINS,
    (s) => s.id,
    (s) => h("button", { type: "button", onclick: () => setSkin(s.id), text: s.name }),
    (btn, s) => setAttr(btn, "aria-pressed", String(s.id === current)),
  );
}

// ----- routing ----------------------------------------------------------------------------

function route() {
  const name = (location.hash.replace(/^#\/?/, "").split("/")[0] || "console").toLowerCase();
  const target = screens[name] ? name : "console";
  for (const [id, el] of Object.entries(screens)) el.hidden = id !== target;
  for (const a of document.querySelectorAll(".nav-btn")) {
    setAttr(a, "aria-current", a.dataset.screen === target ? "page" : null);
  }
  updaters[target]?.(store);
}

function current() {
  for (const [id, el] of Object.entries(screens)) if (!el.hidden) return id;
  return "console";
}

// ----- connection banner and notices ------------------------------------------------------

function renderConn(st) {
  const el = document.getElementById("conn");
  document.body.classList.toggle("stale", st.conn === "lost");
  if (st.conn === "open") {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  setClass(el, "conn-banner", { lost: st.conn === "lost" });
  el.replaceChildren(
    st.conn === "lost"
      ? "Lost connection to the rig. Showing the last data received; retrying every 2 s at "
      : "Connecting to the rig at ",
    h("span", { class: "mono", text: st.url || location.host }),
    "…",
  );
}

function renderNotices(st) {
  list(
    document.getElementById("notices"),
    st.notices,
    (n) => n.id,
    (n) => h("div", { class: `notice ${n.level}`, role: n.level === "error" ? "alert" : "status" }),
    (div, n) => setText(div, n.text),
  );
}

// ----- stub screens -----------------------------------------------------------------------

function mountStub(root, title, ...body) {
  root.append(
    h(
      "section",
      { class: "card panel stub" },
      h("div", { class: "panel-head" }, h("h2", { class: "panel-title", text: title })),
      ...body,
    ),
  );
}

function mountSettings(root) {
  const facts = h("dl", { class: "kv" });
  mountStub(
    root,
    "Settings",
    h("p", { text: "Read only for now. Limits and timing come from the scenario scripts and the node configuration files." }),
    facts,
  );
  return (st) => {
    const sc = st.scripts;
    const lim = sc?.scripts?.gauntlet?.limits || {};
    const rows = [
      ["Rig", st.url || location.host],
      ["Nodes", sc ? (sc.target === "qemu" ? "QNX 8.0 in QEMU" : "Linux local mode (for testing logic)") : "—"],
      ["Cycle", sc ? `${sc.cycle_ms} ms` : "—"],
      ["Target altitude", sc ? `${sc.target_m} m` : "—"],
      ["Takeover limit", lim.takeover_ms !== undefined ? `${lim.takeover_ms} ms` : "—"],
      ["Restart limit", lim.restart_ms !== undefined ? `${lim.restart_ms} ms` : "—"],
      ["Altitude band", lim.altitude_dev_m !== undefined ? `${lim.altitude_dev_m} m` : "—"],
      ["Limit overrides", sc && Object.keys(sc.limit_overrides || {}).length ? JSON.stringify(sc.limit_overrides) : "none"],
    ];
    list(
      facts,
      rows.flatMap(([k, v]) => [
        { key: `k:${k}`, tag: "dt", text: k },
        { key: `v:${k}`, tag: "dd", text: v },
      ]),
      (r) => r.key,
      (r) => h(r.tag),
      (el, r) => setText(el, r.text),
    );
  };
}

// ----- boot -------------------------------------------------------------------------------

function boot() {
  for (const el of document.querySelectorAll(".screen")) screens[el.dataset.screen] = el;
  setSkin(stored(SKIN_KEY) || SKINS[0].id);
  updaters.console = mountConsole(screens.console);
  updaters.scenarios = mountScenarios(screens.scenarios);
  mountStub(screens.timeline, "Timeline", h("p", { text: "Not built yet. The gauntlet view's flight timeline covers a whole run." }));
  updaters.settings = mountSettings(screens.settings);
  subscribe((st) => {
    renderConn(st);
    renderNotices(st);
    updaters[current()]?.(st);
  });
  window.addEventListener("hashchange", route);
  route();
  renderConn(store);
  connect();
}

boot();
