// The cycle grid (docs/05, "The cycle grid"), drawn from one cycle_record (docs/03).
// Eleven 20 ms columns around the fault; four rows that depend on the kind of handover.
// The rig decided every value; this only chooses a square for it.

import { h } from "./dom.js";

const KS = [-3, -2, -1, 0, 1, 2, 3, 4, 5, 6, 7];

function label(k, cycleMs) {
  const v = k * cycleMs;
  return v > 0 ? `+${v}` : v < 0 ? `−${-v}` : "0";
}

function sq(kind, text, aria) {
  return { kind, text: text || "", aria };
}

/** The rows for a record: [{label, dot, cells: [{kind, text, aria}]}]. */
export function rows(rec) {
  const s = rec.summary;
  const F = s.failed;
  const S = s.survivor;
  const bins = rec.bins;
  const owner = (b) => {
    if (!b.owner) return sq("dot", "", "nobody holds command");
    if (b.owner === S) return sq("on", S, `Node ${S} holds command`);
    if (b.k >= 0) return sq("failing", F, `Node ${F} holds command but is failing`);
    return sq("outline", F, `Node ${F} holds command`);
  };
  const command = (b) =>
    b.cmd_from ? sq("on", "", `command from Node ${b.cmd_from}`) : sq("gap", "", "no command");

  if (s.kind === "planned") {
    return [
      {
        label: `Node ${F} control task`,
        dot: "alert",
        cells: bins.map((b) => {
          const m = new Set(b.marks);
          if (m.has("crash") && m.has("restart")) return sq("restart", "×R", "crashed and restarted");
          if (m.has("restart")) return sq("restart", "R", "restarted");
          if (m.has("yield")) return sq("hot", "×", "crashed again; health gave up on it");
          return sq("dot", "", "nothing");
        }),
      },
      {
        label: `Node ${F} heartbeat`,
        dot: "ok",
        cells: bins.map((b, i) => {
          const yielding = b.role[F] === "YIELDING";
          const before = i > 0 && bins[i - 1].role[F] === "YIELDING";
          if (yielding && !before) return sq("hot", "Y", "heartbeat says: giving up command");
          return b.hb[F] ? sq("on", "", "heartbeat arrived") : sq("off", "", "nothing arrived");
        }),
      },
      { label: "Who holds command", dot: "ink", cells: bins.map(owner) },
      { label: "Drone gets a command", dot: "ok", cells: bins.map(command) },
    ];
  }
  return [
    {
      label: `Node ${F} heartbeat`,
      dot: "ok",
      cells: bins.map((b) => (b.hb[F] ? sq("on", "", "heartbeat arrived") : sq("off", "", "nothing arrived"))),
    },
    {
      label: `Node ${S} counts misses`,
      dot: "alert",
      cells: bins.map((b) =>
        b.peer_miss ? sq("hot", String(b.peer_miss), `miss ${b.peer_miss} counted`) : sq("dot", "", "nothing"),
      ),
    },
    { label: "Who holds command", dot: "ink", cells: bins.map(owner) },
    { label: "Drone gets a command", dot: "ok", cells: bins.map(command) },
  ];
}

/** The column where the survivor's first command lands (null if it is off the grid). */
export function takeoverColumn(rec) {
  const b = rec.bins.find((x) => x.k >= 0 && x.cmd_from === rec.summary.survivor);
  return b ? b.k : null;
}

function legend(rec) {
  const items = [
    h("span", {}, h("i", { class: "on", "aria-hidden": "true" }), "arrived"),
    h("span", {}, h("i", { "aria-hidden": "true" }), "nothing arrived"),
    h("span", {}, h("i", { class: "gap", "aria-hidden": "true" }), "drone without a command"),
  ];
  if (!rec) {
    items.push(h("span", {}, h("i", { class: "hot", "aria-hidden": "true" }), "misses counted, or a crash"));
    items.push(h("span", {}, "A, B: who holds command"));
    return items;
  }
  if (rec.summary.kind === "planned") {
    items.push(h("span", {}, h("i", { class: "hot", "aria-hidden": "true" }), "×R crashed and restarted · × gave up on it · Y gave up command"));
  } else {
    items.push(h("span", {}, h("i", { class: "hot", "aria-hidden": "true" }), `misses counted by Node ${rec.summary.survivor}`));
  }
  items.push(h("span", {}, h("i", { class: "failing", "aria-hidden": "true" }), "A, B: who holds command; dashed while that node is failing"));
  return items;
}

/**
 * The grid for a record, or an empty grid with its legend (rec = null). `play` animates the
 * squares filling in, one cycle after another.
 */
export function grid(rec, { cycleMs = 20, play = false, caption = "Cycle by cycle record" } = {}) {
  const take = rec ? takeoverColumn(rec) : null;
  const colClass = (k) => (k === 0 ? "col-fault" : k === take ? "col-take" : "");
  const table = h("div", {
    class: `cgrid${rec ? "" : " empty"}${play ? " play" : ""}`,
    role: "table",
    "aria-label": caption,
  });
  table.append(
    h(
      "div",
      { class: "cgrid-row", role: "row" },
      h("span", { role: "columnheader" }, h("span", { class: "visually-hidden", text: "Row" })),
      KS.map((k) =>
        h(
          "div",
          { class: `cgrid-head ${colClass(k)}`, role: "columnheader", style: { "--k": String(k + 3) } },
          h("span", { class: "cgrid-label", text: label(k, cycleMs) }),
          h("span", { class: "visually-hidden", text: " ms" }),
        ),
      ),
    ),
  );
  const rs = rec
    ? rows(rec)
    : ["Failed node", "Other node", "Who holds command", "Drone gets a command"].map((l) => ({
        label: l,
        dot: "ink",
        cells: KS.map(() => sq("off", "", "not run")),
      }));
  for (const r of rs) {
    table.append(
      h(
        "div",
        { class: "cgrid-row", role: "row" },
        h("div", { class: "cgrid-rowhead", role: "rowheader" }, h("span", {}, h("i", { class: r.dot, "aria-hidden": "true" }), r.label)),
        r.cells.map((c, i) => {
          const k = KS[i];
          const aria = `cycle ${label(k, cycleMs)} ms: ${c.aria}`;
          const inner =
            c.kind === "dot"
              ? h("span", { class: "dot", "aria-hidden": "true", style: { "--k": String(k + 3) } })
              : h("span", { class: `sq ${c.kind}`, "aria-hidden": "true", style: { "--k": String(k + 3) }, text: c.text });
          return h("div", { class: `cgrid-cell ${colClass(k)}`, role: "cell", "aria-label": aria }, inner);
        }),
      ),
    );
  }
  return {
    table: h("div", { class: "grid-scroll" }, table),
    legend: h("div", { class: "legend" }, legend(rec)),
  };
}
