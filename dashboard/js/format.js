// Formatting only: numbers with units, relative times, and how each event reads in a log.
// Nothing here decides pass or fail; every number is one the rig measured.

export const NS_PER_MS = 1e6;

export function ms(v) {
  return v === null || v === undefined ? "—" : `${Math.round(v)} ms`;
}

/** A duration in ms, as "64 ms", "4.2 s" or "1:05". */
export function dur(msValue) {
  if (msValue === null || msValue === undefined || Number.isNaN(msValue)) return "—";
  const a = Math.abs(msValue);
  if (a < 1000) return `${Math.round(msValue)} ms`;
  if (a < 60000) return `${(msValue / 1000).toFixed(1)} s`;
  const t = Math.round(a / 1000);
  return `${msValue < 0 ? "−" : ""}${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

/** Time since t0, signed: "+62 ms", "0 ms", "−1.2 s". */
export function rel(tNs, t0Ns) {
  const d = (tNs - t0Ns) / NS_PER_MS;
  if (Math.round(d) === 0) return "0 ms";
  const text = dur(Math.abs(d));
  return `${d < 0 ? "−" : "+"}${text}`;
}

/** Minutes and seconds into a flight: "0:41". */
export function clock(msValue) {
  const t = Math.max(0, Math.floor(msValue / 1000));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

export function metres(v, digits = 3) {
  return v === null || v === undefined ? "—" : `${v.toFixed(digits)} m`;
}

export const ROLE_WORDS = {
  PRIMARY: "primary",
  STANDBY: "standby",
  YIELDING: "handing over",
  HALTED: "halted",
  BOOT: "booting",
};

export const PROC_NAMES = { control: "Control", health: "Health", redundancy: "Redundancy", iogw: "I/O gateway" };

/** How a checked value reads in a checklist chip, from the check's unit (rig/explain.py). */
export function measured(check, unit) {
  if (!check) return { text: "not run", tone: "" };
  if (check.state === "pending") return { text: "waiting", tone: "" };
  if (check.state === "failed") {
    const m = check.measured;
    if (m !== null && m !== undefined && unit !== "none" && unit !== "epoch") {
      return { text: unit === "m" ? metres(m) : unit === "at_ms" ? `+${Math.round(m)} ms` : ms(m), tone: "alert" };
    }
    if (unit === "epoch" && m !== null && m !== undefined) return { text: `epoch ${m}`, tone: "alert" };
    // Failed on time, before anything could be measured: say it was over the limit.
    if ((unit === "ms" || unit === "at_ms") && check.limit !== null && check.limit !== undefined) {
      return { text: `> ${Math.round(check.limit)} ms`, tone: "alert" };
    }
    return { text: "failed", tone: "alert" };
  }
  const m = check.measured;
  switch (unit) {
    case "at_ms":
      return { text: m === null || m === undefined ? "passed" : `+${Math.round(m)} ms`, tone: "ok" };
    case "ms":
      return { text: ms(m), tone: "ok" };
    case "m":
      return { text: metres(m), tone: "ok" };
    case "epoch":
      return { text: `epoch ${m}`, tone: "ok" };
    default:
      return { text: "none", tone: "ok" };
  }
}

const OPS = {
  delay_cycle: (e) => `Node ${e.target}'s control cycle delayed by ${e.ms} ms`,
  hang: (e) => `Node ${e.target}'s ${e.process} task hung`,
  crash_loop: (e) => `Node ${e.target}'s ${e.process} task set to crash on every start`,
  freeze_node: (e) => `Node ${e.target} frozen`,
  resume_node: (e) => `Node ${e.target} resumed`,
  cut_link: () => "Link between the nodes cut",
  restore_link: () => "Link between the nodes restored",
  recover: (e) => `Recover sent to Node ${e.target}`,
  soft_reset: (e) => `Node ${e.target} restarted (soft reset)`,
  clear: (e) => `Faults cleared on Node ${e.target}`,
};

const NODE_EVENTS = {
  boot: (e) => (e.initial_primary ? "Booted; may take command first" : "Booted"),
  role_change: (e) => `${ROLE_WORDS[e.from] || e.from} → ${ROLE_WORDS[e.to] || e.to}, epoch ${e.epoch}`,
  health_change: (e) => `Health ${e.from} → ${e.to}`,
  deadline_missed: (e) => `${e.process} missed its deadline by ${e.late_ms} ms`,
  process_restart: (e) =>
    `Health restarts ${e.process} (${e.reason === "exit" ? "it crashed" : e.reason === "hang" ? "it hung" : e.reason}, attempt ${e.attempt})`,
  process_started: (e) => `${e.process} checked in ${e.ms_to_checkin} ms after starting`,
  yield_requested: (e) => `Health gives up on ${e.process} and asks to hand over`,
  takeover: (e) =>
    e.kind === "planned"
      ? `Takes command as planned. Epoch becomes ${e.epoch}`
      : `Takes command after ${e.peer_misses} misses. Epoch becomes ${e.epoch}`,
  stand_down: (e) => `Sees epoch ${e.epoch_seen} and stands down`,
  peer_miss: (e) => `No heartbeat from the other node (miss ${e.count})`,
  no_standby: (e) => (e.on ? "Warns: no standby" : "Standby back"),
  peer_link_lost: (e) =>
    e.on ? "Lost the peer's heartbeats, but the drone shows it still commanding" : "Hears its peer again",
  fault_applied: (e) => `faultd applied ${e.op}`,
  fault_cleared: () => "faultd cleared all faults",
  spawn_failed: (e) => `Could not start ${e.process}`,
  events_dropped: (e) => `${e.count} events dropped`,
  clock_offset: (e) => `Clock offset ${e.offset_us} µs, drift ${e.drift_ppm} ppm`,
};

const RIG_EVENTS = {
  inject: (e) => `Fault injected: ${(OPS[e.op] || ((x) => x.op))(e)}`,
  run_started: (e) => `Run started: ${e.script}`,
  run_finished: (e) => `Run ${e.state}`,
  run_paused: () => "Paused after the step",
  run_resumed: () => "Resumed",
  reset_started: () => "Resetting both nodes",
  reset_done: (e) => `Reset done: A primary, B standby, epoch ${e.epoch}`,
  step_started: (e) => `Step ${e.step}: ${e.name}`,
  step_passed: (e) => `Step ${e.step} passed`,
  step_failed: (e) => `Step ${e.step} failed: ${e.message}`,
  plant_reset: () => "Drone back on its stand at 10 m",
  plant_crashed: () => "The drone hit the ground",
};

const ALERT = new Set([
  "inject", "deadline_missed", "process_restart", "yield_requested", "plant_crashed", "step_failed",
  "spawn_failed", "stand_down",
]);
const OK = new Set(["takeover", "process_started", "step_passed", "reset_done"]);

/** {tag, text, tone} for the event log. `inReset`: the rig made this inject as part of a reset. */
export function eventLine(e, inReset = false) {
  const isRig = e.node === "rig";
  if (isRig && e.type === "inject" && inReset) {
    return { tag: "Rig", text: `Reset: ${(OPS[e.op] || ((x) => x.op))(e).replace(/^./, (c) => c.toLowerCase())}`, tone: "plain" };
  }
  const fmt = (isRig ? RIG_EVENTS : NODE_EVENTS)[e.type];
  let text;
  try {
    text = fmt ? fmt(e) : e.type.replaceAll("_", " ");
  } catch {
    text = e.type;
  }
  let tag = isRig ? "Rig" : `Node ${e.node}`;
  if (e.type === "inject") tag = "Dashboard";
  if (e.type === "plant_crashed" || e.type === "plant_reset") tag = "Drone";
  let tone = ALERT.has(e.type) ? "alert" : OK.has(e.type) ? "ok" : "plain";
  if (e.type === "no_standby" || e.type === "peer_link_lost") tone = e.on ? "alert" : "ok";
  if (e.type === "peer_miss" && e.count >= 3) tone = "alert";
  return { tag, text, tone };
}

/** Events the console's log leaves out: repeats of what another line already says. */
export const QUIET = new Set(["fault_applied", "fault_cleared"]);

/** The rx_ns of every inject the rig made during a reset (reset_started to reset_done). */
export function resetInjects(events) {
  const out = new Set();
  let inReset = false;
  for (const e of events) {
    if (e.node !== "rig") continue;
    if (e.type === "reset_started") inReset = true;
    else if (e.type === "reset_done" || e.type === "run_finished") inReset = false;
    else if (e.type === "inject" && inReset) out.add(e.rx_ns);
  }
  return out;
}
