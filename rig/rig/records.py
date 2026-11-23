"""Run records (docs/04, "Run records"): ``runs/<UTC timestamp>-<script>/``.

The recorder writes every observation as it arrives; the runner writes ``results.json`` and
``summary.md`` at the end. The UTC timestamp only names the directory: all times inside are
rig monotonic nanoseconds.
"""

from __future__ import annotations

import csv
import json
import time
from pathlib import Path
from typing import IO, Any

from rig.obs import CommandObs, EventObs, HeartbeatObs, Hub, Obs, PlantObs

ROOT = Path(__file__).resolve().parents[2]


def repo_path(path: Path | str | None) -> str | None:
    """A script's path relative to the repository, as run records show it (not the host's)."""
    if path is None:
        return None
    p = Path(path).resolve()
    return str(p.relative_to(ROOT)) if p.is_relative_to(ROOT) else str(path)


def new_run_dir(script_name: str, base: Path | None = None) -> Path:
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    path = (base or ROOT / "runs") / f"{stamp}-{script_name}"
    n = 1
    while path.exists():
        n += 1
        path = path.with_name(f"{stamp}-{script_name}-{n}")
    path.mkdir(parents=True)
    return path


class Recorder:
    HEARTBEAT_COLS = ["rx_ns", "node", "seq", "epoch", "role", "health", "flags", "cycle", "t_ns"]
    PLANT_COLS = [
        "rx_ns",
        "plant_cycle",
        "altitude_m",
        "vspeed_m_s",
        "thrust_n",
        "owner",
        "epoch",
        "last_accept_age_ms",
        "crashed",
        "armed",
    ]
    COMMAND_COLS = ["rx_ns", "node", "seq", "epoch", "result", "owner"]

    def __init__(self, run_dir: Path, hub: Hub) -> None:
        self.dir = run_dir
        self._files: list[IO[str]] = []
        self._events = self._open("events.jsonl")
        self._hb = self._csv("heartbeats.csv", self.HEARTBEAT_COLS)
        self._plant = self._csv("plant.csv", self.PLANT_COLS)
        self._cmd = self._csv("commands.csv", self.COMMAND_COLS)
        self._unsub = hub.subscribe(self.write)

    def _open(self, name: str) -> IO[str]:
        f = (self.dir / name).open("w", newline="")
        self._files.append(f)
        return f

    def _csv(self, name: str, cols: list[str]) -> Any:
        w = csv.writer(self._open(name))
        w.writerow(cols)
        return w

    def write(self, obs: Obs) -> None:
        if isinstance(obs, EventObs):
            self._events.write(json.dumps({**obs.data, "rx_ns": obs.rx_ns}) + "\n")
        elif isinstance(obs, HeartbeatObs):
            h = obs.hb
            self._hb.writerow(
                [
                    obs.rx_ns,
                    obs.node,
                    h.seq,
                    h.epoch,
                    h.role.name,
                    h.health.name,
                    int(h.flags),
                    h.cycle,
                    h.t_mono_ns,
                ]
            )
        elif isinstance(obs, PlantObs):
            self._plant.writerow(
                [
                    obs.rx_ns,
                    obs.plant_cycle,
                    f"{obs.altitude_m:.4f}",
                    f"{obs.vspeed_m_s:.4f}",
                    f"{obs.thrust_n:.3f}",
                    obs.owner,
                    obs.epoch,
                    obs.last_accept_age_ms,
                    int(obs.crashed),
                    int(obs.armed),
                ]
            )
        elif isinstance(obs, CommandObs):
            self._cmd.writerow(
                [obs.rx_ns, obs.node, obs.seq, obs.epoch, obs.result.name, obs.owner]
            )

    def close(self) -> None:
        self._unsub()
        for f in self._files:
            f.close()


def _fmt(check: dict[str, Any], step_failed: bool = False) -> str:
    text, m, state = check["text"], check["measured"], check["state"]
    if state == "failed":
        return f"✗ {text}: {check['message']}"
    if state != "passed":
        return f"· {text} (not checked)" if step_failed else f"· {text}"
    if isinstance(m, int | float) and not isinstance(m, bool):
        metric = text.split()[0]
        if metric == "altitude_dev_m":
            text += f" (measured {m:.3f} m)"
        elif metric in ("takeover_ms", "command_gap_ms", "restart_ms"):
            text += f" (measured {m:.0f} ms)"
        elif " within " in text or " by " in text:
            text += f" (at {m:.0f} ms)"
    return f"✓ {text}"


def summary_markdown(results: dict[str, Any]) -> str:
    steps = [s for sc in results["scenarios"] for s in sc["steps"]]
    passed = sum(s["state"] == "passed" for s in steps)
    lines = [
        f"# {results['script']}: {results['state'].upper()} ({passed}/{len(steps)} steps passed)",
        "",
        f"Run {results['started_utc']}, {results['target']} nodes, script `{results['path']}`.",
        "",
    ]
    for sc in results["scenarios"]:
        if results["mode"] == "suite":
            lines += [f"## {sc['id']}: {sc['name']} ({sc['state']})", ""]
            if sc.get("message"):
                lines += [sc["message"], ""]
        lines += ["| Step | Name | Result | Checks |", "|---|---|---|---|"]
        for s in sc["steps"]:
            failed = s["state"] == "failed"
            checks = "<br>".join(_fmt(c, failed) for c in s["checks"]) or s.get("message", "")
            # The step's message, unless a failed check above already says the same.
            said = {f"{c['text']}: {c['message']}" for c in s["checks"] if c["state"] == "failed"}
            if s.get("message") and s["checks"] and s["message"] not in said:
                checks += f"<br>{s['message']}"
            lines.append(f"| {s['id']} | {s['name']} | {s['state']} | {checks} |")
        lines.append("")
    return "\n".join(lines)


def write_results(run_dir: Path, results: dict[str, Any]) -> None:
    (run_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    (run_dir / "summary.md").write_text(summary_markdown(results))
