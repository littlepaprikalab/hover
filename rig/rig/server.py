"""The dashboard server (docs/05; docs/03 "JSON: dashboard WebSocket").

One port (8080) serves the static dashboard and the WebSocket at ``/ws``. The server watches
everything on the hub, sends a snapshot and the latest altitude samples 10 times a second,
forwards every event as it arrives, and runs scripts for the browser through the same
``Runner`` the command line uses. When a step ends it writes the step's sentence and, for a
handover, its cycle record (rig/story.py). The browser only displays; it decides nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import email.utils
import io
import json
import logging
import mimetypes
import re
import urllib.parse
import zipfile
from collections import deque
from collections.abc import Awaitable
from dataclasses import replace
from http import HTTPStatus
from pathlib import Path
from typing import Any

from websockets.asyncio.server import ServerConnection, broadcast, serve
from websockets.datastructures import Headers
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.http11 import Request, Response

from rig.explain import LADDER, script_info
from rig.hosts import ROOT
from rig.obs import CommandObs, EventObs, HeartbeatObs, Obs, PlantObs
from rig.protocol import HeartbeatFlag, Role
from rig.records import new_run_dir
from rig.runner import Runner
from rig.scenario import ScenarioError, Script, apply_limits, load
from rig.story import History, StepWindow, tell
from rig.system import System
from rig.view import NODES

NS_PER_MS = 1_000_000
CHILD_PROCS = ("control", "redundancy", "iogw")  # health's children, reported by events
SCRIPTS = ("gauntlet", "suite", "demo_baseline")  # what the browser may run, by name
FLAGS = {
    "no_standby": HeartbeatFlag.NO_STANDBY,
    "peer_link_lost": HeartbeatFlag.PEER_LINK_LOST,
    "output_enabled": HeartbeatFlag.OUTPUT_ENABLED,
}
TYPES = {".js": "text/javascript", ".css": "text/css", ".svg": "image/svg+xml"}
RUN_NAME = re.compile(r"^[A-Za-z0-9._-]+$")
log = logging.getLogger("rig.server")


class _QuietReplies(logging.Filter):
    """websockets logs every plain HTTP reply (each page, file or deliberate 403) as a failed
    opening handshake, with a traceback. Those replies are the server's own; real handshake
    errors still get through."""

    def filter(self, record: logging.LogRecord) -> bool:
        exc = record.exc_info[1] if record.exc_info else None
        return not (
            record.getMessage() == "opening handshake failed" and isinstance(exc, InvalidStatus)
        )


ws_log = logging.getLogger("rig.server.ws")
ws_log.addFilter(_QuietReplies())


def normalize_origin(origin: str) -> str:
    """ "https://Host:443/" -> "https://host:443": how a browser sends an Origin header."""
    parts = urllib.parse.urlsplit(origin.strip())
    return f"{parts.scheme.lower()}://{parts.netloc.lower()}"


NEXT_THING = {"step_started", "reset_started", "run_paused"}  # where a step's story ends
FINAL = {"passed", "failed", "stopped"}  # a run's verdict


def _ms(ns: int) -> int:
    return round(ns / NS_PER_MS)


class NodeTracker:
    """One node as the dashboard shows it: heartbeat, per-process state, its commands."""

    def __init__(self, node: str) -> None:
        self.node = node
        self.last_hb: HeartbeatObs | None = None
        self.role_since_ns: int | None = None
        self.last_cmd: CommandObs | None = None
        self.frozen = False  # the rig froze it (freeze_node) and has not resumed it
        self.procs = {p: {"state": "unknown", "missed": 0, "restarts": 0} for p in CHILD_PROCS}

    def on_obs(self, obs: Obs) -> None:
        if isinstance(obs, HeartbeatObs) and obs.node == self.node:
            if self.last_hb is None or self.last_hb.hb.role != obs.hb.role:
                self.role_since_ns = obs.rx_ns
            self.last_hb = obs
        elif isinstance(obs, CommandObs) and obs.node == self.node:
            self.last_cmd = obs
        elif isinstance(obs, EventObs) and obs.node == self.node:
            d, proc = obs.data, self.procs.get(str(obs.data.get("process")))
            if obs.type == "fault_applied" and d.get("op") in ("soft_reset", "recover"):
                for p in self.procs.values():  # counters run from the last reset
                    p.update(state="starting", missed=0, restarts=0)
            elif proc is None:
                return
            elif obs.type == "process_restart":
                proc["state"] = "restarting"
                proc["restarts"] += 1
            elif obs.type == "process_started":
                proc["state"] = "running"
            elif obs.type == "deadline_missed":
                proc["missed"] += 1
            elif obs.type == "yield_requested":
                proc["state"] = "given_up"
            elif obs.type == "spawn_failed":
                proc["state"] = "spawn_failed"

    def snapshot(self, now: int, fresh_ms: int) -> dict[str, Any]:
        hb = self.last_hb
        age = _ms(now - hb.rx_ns) if hb else None
        alive = age is not None and age <= fresh_ms
        h = hb.hb if hb else None
        cmd = self.last_cmd
        return {
            "alive": alive,
            "frozen": self.frozen,
            "role": h.role.name if h and alive else None,
            "last_role": h.role.name if h else None,
            "epoch": h.epoch if h else 0,
            "health": h.health.name.lower() if h and alive else None,
            "last_hb_age_ms": age,
            "role_since_ns": self.role_since_ns,
            "last_hb_rx_ns": hb.rx_ns if hb else None,
            "flags": [n for n, f in FLAGS.items() if h and alive and h.flags & f],
            "procs": {
                "health": {
                    "state": "running" if alive else "silent",
                    "level": h.health.name.lower() if h and alive else None,
                },
                **{p: dict(v) for p, v in self.procs.items()},
            },
            "commands": {
                "last": cmd.result.name.lower() if cmd else None,
                "age_ms": _ms(now - cmd.rx_ns) if cmd else None,
                "epoch": cmd.epoch if cmd else None,
            },
        }


class Flight:
    """One run's flight for the gauntlet timeline: who held command, the standby, the totals."""

    def __init__(self, start_ns: int, target_m: float, last_accept_ns: int | None = None) -> None:
        self.start_ns = start_ns
        self.end_ns: int | None = None
        self.target_m = target_m
        self.owner: list[list[Any]] = []  # [t_ns, node or None, epoch] at every change
        self.standby: list[list[Any]] = []  # [t_ns, node or None] at every change
        self.handovers: list[dict[str, Any]] = []
        self.step: Any = None  # the step under way (gaps and dips count only during steps)
        # The last accepted command before the flight started: a fault injected right after
        # the reset still measures its gap from the command before it.
        self.last_accept_ns = last_accept_ns
        self.gap: tuple[int, Any] = (0, None)  # (ms, step)
        self.dip: tuple[float, Any] = (0.0, None)  # (m, step)

    def on_obs(self, obs: Obs, label: Any) -> None:
        if self.end_ns is not None or obs.rx_ns < self.start_ns:
            return
        if isinstance(obs, EventObs) and obs.node == "rig":
            if obs.type == "step_started":
                self.step = label
            elif obs.type in ("step_passed", "step_failed"):
                self.step = None
        elif isinstance(obs, EventObs) and obs.type == "takeover":
            self.handovers.append(
                {
                    "t_ns": obs.rx_ns,
                    "step": label,
                    "kind": obs.data.get("kind"),
                    "to": obs.node,
                    "epoch": obs.data.get("epoch"),
                }
            )
        elif isinstance(obs, PlantObs):
            owner = obs.owner if obs.owner in NODES else None
            if not self.owner or self.owner[-1][1:] != [owner, obs.epoch]:
                self.owner.append([obs.rx_ns, owner, obs.epoch])
            if self.step is not None and obs.armed:
                dev = abs(obs.altitude_m - self.target_m)
                if dev > self.dip[0]:
                    self.dip = (round(dev, 3), self.step)
        elif isinstance(obs, CommandObs) and obs.accepted:
            if self.step is not None and self.last_accept_ns is not None:
                self._gap(obs.rx_ns)
            self.last_accept_ns = obs.rx_ns

    def _gap(self, now: int) -> None:
        if self.last_accept_ns is not None:
            ms = _ms(now - self.last_accept_ns)
            if ms > self.gap[0]:
                self.gap = (ms, self.step)

    def tick(self, now: int, standby: str | None) -> None:
        if self.end_ns is not None:
            return
        if not self.standby or self.standby[-1][1] != standby:
            self.standby.append([now, standby])
        if self.step is not None:
            self._gap(now)  # a gap still open counts too (the baseline demo never closes it)

    def to_dict(self, limit_m: float) -> dict[str, Any]:
        return {
            "start_ns": self.start_ns,
            "end_ns": self.end_ns,
            "owner": self.owner,
            "standby": self.standby,
            "handovers": self.handovers,
            "totals": {
                "handovers": len(self.handovers),
                "longest_gap_ms": self.gap[0],
                "longest_gap_step": self.gap[1],
                "biggest_dip_m": self.dip[0],
                "biggest_dip_step": self.dip[1],
                "dip_limit_m": limit_m,
            },
        }


class Altitude:
    """Altitude in 100 ms buckets, keeping the sample furthest from target so dips survive."""

    def __init__(self, bucket_ms: int, keep: int, target_m: float) -> None:
        self.bucket_ns = bucket_ms * NS_PER_MS
        self.target_m = target_m
        self.samples: deque[list[Any]] = deque(maxlen=keep)
        self.pending: list[list[Any]] = []
        self._bucket: int | None = None
        self._best: list[Any] | None = None

    def add(self, obs: PlantObs) -> None:
        b = obs.rx_ns // self.bucket_ns
        if b != self._bucket and self._best is not None:
            self.samples.append(self._best)
            self.pending.append(self._best)
            self._best = None
        self._bucket = b
        s = [obs.rx_ns, round(obs.altitude_m, 4)]
        if self._best is None or abs(s[1] - self.target_m) > abs(self._best[1] - self.target_m):
            self._best = s

    def take(self) -> list[list[Any]]:
        out, self.pending = self.pending, []
        return out

    def since(self, t_ns: int) -> list[list[Any]]:
        return [s for s in self.samples if s[0] >= t_ns]


class DashboardServer:
    def __init__(
        self,
        system: System,
        *,
        target: str = "local",
        scripts_dir: Path | None = None,
        static_dir: Path | None = None,
        runs_dir: Path | None = None,
        limits: dict[str, float] | None = None,
        bind: str | None = None,
        port: int | None = None,
        allow_origins: list[str] | None = None,
    ) -> None:
        self.system = system
        rig = system.rig
        self.target = target
        self.scripts_dir = scripts_dir or ROOT / "rig" / "scenarios"
        self.static_dir = (static_dir or ROOT / "dashboard").resolve()
        self.runs_dir = (runs_dir or ROOT / "runs").resolve()
        self.limits = limits or {}
        self.bind = bind if bind is not None else rig.http_bind
        self.port = port if port is not None else rig.http_port
        self.target_m = system.plant_config.target_altitude_m
        # Pages from these origins may open the WebSocket even though the server was reached
        # under another name: a reverse proxy such as Cloud Shell's Web Preview.
        self.allow_origins = {normalize_origin(o) for o in allow_origins or []}

        self.history = History(int(rig.history_s * 1e9))
        self.nodes = {n: NodeTracker(n) for n in NODES}
        self.events: deque[dict[str, Any]] = deque(maxlen=rig.replay_events)
        self.altitude = Altitude(rig.snapshot_ms, 6000, self.target_m)
        self.link_cut = False
        self.clients: set[ServerConnection] = set()

        self.runner: Runner | None = None
        self.run_task: asyncio.Task[Any] | None = None
        self.reset_task: asyncio.Task[Any] | None = None
        self.script: Script | None = None
        self.results: dict[str, Any] | None = None
        self.run_dir: Path | None = None
        self.flight: Flight | None = None
        self.records: list[dict[str, Any]] = []
        self.stories: dict[str, Any] = {}
        self._step_label: Any = None

        self._server: Any = None
        self._ticker: asyncio.Task[None] | None = None
        self._unsub = system.hub.subscribe(self._on_obs)

    # ----- lifecycle ----------------------------------------------------------------------

    async def start(self) -> None:
        self._server = await serve(
            self._handler,
            self.bind,
            self.port,
            process_request=self._http,
            max_size=64 * 1024,
            logger=ws_log,
        )
        self.port = self._server.sockets[0].getsockname()[1]
        self._ticker = asyncio.create_task(self._tick_loop())

    @property
    def url(self) -> str:
        host = "localhost" if self.bind in ("127.0.0.1", "0.0.0.0", "") else self.bind
        return f"http://{host}:{self.port}/"

    async def close(self) -> None:
        self._unsub()
        for task in (self._ticker, self.run_task, self.reset_task):
            if task and not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    # ----- what the server watches --------------------------------------------------------

    def _on_obs(self, obs: Obs) -> None:
        self.history.add(obs)
        for t in self.nodes.values():
            t.on_obs(obs)
        if self.flight:
            self.flight.on_obs(obs, self._step_label)
        if isinstance(obs, PlantObs):
            self.altitude.add(obs)
        elif isinstance(obs, EventObs):
            if obs.node == "rig" and obs.type == "inject":
                self._on_inject(obs.data)
            elif obs.node == "rig" and obs.type == "reset_done" and self._starting_flight():
                self.flight = self._new_flight(obs.rx_ns)
            event = {**obs.data, "rx_ns": obs.rx_ns}
            self.events.append(event)
            self._send({"type": "event", "event": event})

    def _new_flight(self, start_ns: int) -> Flight:
        last = self.system.view.last_accept
        return Flight(start_ns, self.target_m, last.rx_ns if last else None)

    def _starting_flight(self) -> bool:
        """A reset that starts a flight: before a scenario, not the one after the run ends.

        The gauntlet is one flight; in a suite every scenario is a flight of its own.
        """
        r = self.runner.results if self.runner else None
        return bool(r) and any(sc["state"] == "running" for sc in r["scenarios"])

    def _on_inject(self, d: dict[str, Any]) -> None:
        op, node = d.get("op"), d.get("target")
        if op in ("cut_link", "restore_link"):
            self.link_cut = op == "cut_link"
        elif op in ("freeze_node", "resume_node") and node in self.nodes:
            self.nodes[node].frozen = op == "freeze_node"

    async def _tick_loop(self) -> None:
        period = self.system.rig.snapshot_ms / 1000
        while True:
            await asyncio.sleep(period)
            now = self.system.clock()
            if self.flight:
                self.flight.tick(now, self._standby(now))
            samples = self.altitude.take()
            if self.clients:
                self._send(self.snapshot(now))
                if samples:
                    self._send({"type": "altitude", "samples": samples, "replace": False})

    def _standby(self, now: int) -> str | None:
        view = self.system.view
        found = [n for n in NODES if view.role(n, now) == Role.STANDBY and view.healthy(n, now)]
        return found[0] if found else None

    # ----- messages to the browser --------------------------------------------------------

    def _send(self, msg: dict[str, Any], to: Any = None) -> None:
        to = to if to is not None else self.clients
        if to:
            broadcast(to, json.dumps(msg, separators=(",", ":")))

    def finishing(self) -> bool:
        """The run has its verdict but is still recording what followed (record_after_failure_s)."""
        return self.runner is not None and bool(self.results) and self.results["state"] in FINAL

    def record_url(self) -> str | None:
        """The run record's download, once its files are all written."""
        return f"/runs/{self.run_dir.name}.zip" if self.run_dir and self.runner is None else None

    def status(self) -> str:
        if self.reset_task and not self.reset_task.done():
            return "resetting"
        if self.results and self.results["state"] in FINAL:
            return str(self.results["state"])  # decided, even while the record is finishing
        if self.runner is not None:
            return "paused" if self.results and self.results.get("paused") else "running"
        if self.results:
            return str(self.results["state"])
        return "idle"

    def _run_info(self) -> dict[str, Any]:
        r = self.results
        info: dict[str, Any] = {"status": self.status(), "script": None, "mode": None}
        if not r:
            return info
        steps = [(sc, st) for sc in r["scenarios"] for st in sc["steps"]]
        current = next(((sc, st) for sc, st in steps if st["state"] == "running"), None)
        checks = [c for _, st in steps for c in st["checks"]]
        info.update(
            script=r["script"],
            mode=r["mode"],
            scenario=current[0]["id"] if current else None,
            step=current[1]["id"] if current else None,
            step_index=steps.index(current) + 1 if current else None,
            steps_total=len(steps),
            steps_passed=sum(st["state"] == "passed" for _, st in steps),
            steps_failed=sum(st["state"] == "failed" for _, st in steps),
            checks_passed=sum(c["state"] == "passed" for c in checks),
            checks_failed=sum(c["state"] == "failed" for c in checks),
            checks_total=sum(len(self._step_spec(sc["id"], st["id"]) or ()) for sc, st in steps),
            run_id=self.run_dir.name if self.run_dir else None,
            record_url=self.record_url(),
            finishing=self.finishing(),
            flight_start_ns=self.flight.start_ns if self.flight else None,
        )
        return info

    def snapshot(self, now: int) -> dict[str, Any]:
        view, rig = self.system.view, self.system.rig
        nodes = {n: t.snapshot(now, rig.hb_fresh_ms) for n, t in self.nodes.items()}
        both = all(nodes[n]["alive"] for n in NODES)
        lost = any("peer_link_lost" in nodes[n]["flags"] for n in NODES)
        link = "cut" if self.link_cut else ("ok" if both and not lost else "lost")
        p = view.plant
        last = view.last_accept
        plant = None
        if p is not None:
            plant = {
                "altitude_m": round(p.altitude_m, 4),
                "target_m": self.target_m,
                "vspeed_m_s": round(p.vspeed_m_s, 4),
                "thrust_n": round(p.thrust_n, 3),
                "owner": p.owner if p.owner in NODES else None,
                "epoch": view.plant_epoch,
                "last_accept_age_ms": _ms(now - last.rx_ns) if last else None,
                "crashed": p.crashed,
                "armed": p.armed,
                "held": self.system.plant.held,
                "age_ms": _ms(now - p.rx_ns),
            }
        limit = self.script.limits.altitude_dev_m if self.script else 0.5
        return {
            "type": "snapshot",
            "t_ns": now,
            "cycle_ms": self.system.timing.cycle_ms,
            "nodes": nodes,
            "link": {"state": link},
            "plant": plant,
            "run": self._run_info(),
            "flight": self.flight.to_dict(limit) if self.flight else None,
        }

    def _run_update(self) -> dict[str, Any]:
        r = self.results
        assert r is not None
        scenarios = [
            {
                **sc,
                "steps": [
                    {**st, "story": self.stories.get(f"{sc['id']}/{st['id']}")}
                    for st in sc["steps"]
                ],
            }
            for sc in r["scenarios"]
        ]
        keys = ("script", "mode", "state", "paused", "target", "started_utc", "limits", "message")
        return {
            "type": "run_update",
            **{k: r.get(k) for k in keys},
            "run_id": self.run_dir.name if self.run_dir else None,
            "record_url": self.record_url(),
            "finishing": self.finishing(),
            "scenarios": scenarios,
        }

    def _scripts(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        errors = {}
        for name in SCRIPTS:
            try:
                out[name] = script_info(self.load(name), name)
            except ScenarioError as e:
                errors[name] = str(e)
        return {
            "type": "scripts",
            "scripts": out,
            "errors": errors,
            "cycle_ms": self.system.timing.cycle_ms,
            "target_m": self.target_m,
            "target": self.target,
            "limit_overrides": self.limits,
            "ladder": LADDER,
        }

    async def _hello(self, ws: ServerConnection) -> None:
        now = self.system.clock()
        to = {ws}
        self._send(self._scripts(), to)
        if self.results:
            self._send(self._run_update(), to)
        for rec in self.records:
            self._send({"type": "cycle_record", **rec}, to)
        for event in self.events:
            self._send({"type": "event", "event": event}, to)
        since = self.flight.start_ns if self.flight else now - 60 * 10**9
        self._send({"type": "altitude", "samples": self.altitude.since(since), "replace": True}, to)
        self._send(self.snapshot(now), to)

    # ----- runs ---------------------------------------------------------------------------

    def load(self, name: str) -> Script:
        return apply_limits(load(self.scripts_dir / f"{name}.yaml"), self.limits)

    def busy(self) -> str | None:
        if self.finishing():
            return "The last run is still recording what followed its failure. Ready in a moment."
        if self.runner is not None:
            return "A run is in progress. Stop it first."
        if self.reset_task and not self.reset_task.done():
            return "The nodes are being reset."
        return None

    def start_run(self, script: Script) -> str | None:
        """Start a script in the background. None, or why it cannot start now."""
        if err := self.busy():
            return err
        self.script = script
        self.run_dir = new_run_dir(script.name, self.runs_dir)
        self.records, self.stories = [], {}
        self.flight = None
        self.runner = Runner(self.system, script, self.target, self.run_dir, self._on_update)
        self.results = self.runner.results  # shown from the start, before the first update
        if not (script.reset_first or script.mode == "suite"):
            self.flight = self._new_flight(self.system.clock())
        self.run_task = asyncio.create_task(self._run(self.runner))
        return None

    async def run_script(self, script: Script) -> dict[str, Any]:
        """Run a script to the end, with the dashboard watching (the command line uses this)."""
        if err := self.start_run(script):
            raise RuntimeError(err)
        assert self.run_task is not None
        return await self.run_task

    async def _run(self, runner: Runner) -> dict[str, Any]:
        try:
            return await runner.run()
        finally:
            # A failed gauntlet keeps flying: record what followed for a moment, as the story does.
            flight = self.flight
            if flight and runner.results["state"] == "stopped":
                flight.end_ns = self.system.clock()
            elif flight:
                asyncio.get_running_loop().call_later(
                    self.system.rig.story_after_ms / 1000, self._end_flight, flight
                )
            self._step_label = None
            self.runner = None
            self.results = runner.results
            self._send(self._run_update())

    def _end_flight(self, flight: Flight) -> None:
        if flight.end_ns is None:
            flight.end_ns = self.system.clock()

    def _scenario_script(self, scenario_id: str) -> Script | None:
        for name in ("suite", "demo_baseline"):
            try:
                script = self.load(name)
            except ScenarioError:
                continue  # a script that does not load is reported in the scripts message
            for sc in script.scenarios:
                if sc.id == scenario_id:
                    return replace(script, scenarios=(sc,))
        return None

    def _step_spec(self, sc_id: str, step_id: Any) -> Any:
        if not self.script:
            return None
        for sc in self.script.scenarios:
            if sc.id == sc_id:
                for st in sc.steps:
                    if st.id == step_id:
                        return st.expect
        return None

    def _on_update(self, results: dict[str, Any]) -> None:
        """Called by the runner on every step or check change."""
        self.results = results
        running = None
        for sc in results["scenarios"]:
            for st in sc["steps"]:
                key = f"{sc['id']}/{st['id']}"
                if st["state"] == "running":
                    running = st["id"] if results["mode"] == "gauntlet" else key
                if st["state"] in ("passed", "failed") and key not in self.stories:
                    self.stories[key] = None
                    if st["t0_rx_ns"] is not None:
                        self._tell_when_ready(sc["id"], st)
        self._step_label = running
        self._send(self._run_update())

    def _tell_when_ready(self, sc_id: str, st: dict[str, Any]) -> None:
        """Write the step's story now, or once ``story_after_ms`` has passed since its t0."""
        script = self.script
        finished = self.system.clock()
        ready = st["t0_rx_ns"] + self.system.rig.story_after_ms * NS_PER_MS
        delay = (ready - finished) / 1e9

        def go() -> None:
            if script is not self.script:
                return  # another run has started since
            rec = self._tell(script, sc_id, st, finished)
            if self.results is not None:
                self._send(self._run_update())
            if rec:
                self._send({"type": "cycle_record", **rec})

        if delay <= 0:
            go()
        else:
            asyncio.get_running_loop().call_later(delay, go)

    def _tell(
        self, script: Script, sc_id: str, st: dict[str, Any], finished: int
    ) -> dict[str, Any] | None:
        sc = next(sc for sc in script.scenarios if sc.id == sc_id)
        step = next(s for s in sc.steps if s.id == st["id"])
        # The story covers what followed the step, but not the next step or reset.
        end = self.system.clock()
        for o in self.history.between(finished, end):
            if isinstance(o, EventObs) and o.node == "rig" and o.type in NEXT_THING:
                end = o.rx_ns - 1
                break
        targets = st["targets"] or {}
        inject = step.inject
        node = targets.get(inject.target, inject.target) if inject and inject.target else None
        w = StepWindow(
            t0=st["t0_rx_ns"],
            end=end,
            op=inject.op if inject else None,
            node=node,
            targets=targets,
            cycle_ms=self.system.timing.cycle_ms,
            target_m=self.target_m,
            limit_m=script.limits.altitude_dev_m,
        )
        record, story = tell(st["id"], w, self.history)
        self.stories[f"{sc_id}/{st['id']}"] = story
        if record is not None:
            record["scenario"] = sc_id
            self.records.append(record)
        return record

    async def stop_and_reset(self) -> str | None:
        """Stop the run (if any), then reset both nodes as the suite does between scenarios."""
        if self.reset_task and not self.reset_task.done():
            return "The nodes are already being reset."
        if self.runner is not None and self.run_task is not None:
            self.runner.stop()
            self.run_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self.run_task
        script = self.script or self.load("suite")
        self.reset_task = asyncio.create_task(Runner(self.system, script, self.target).reset())
        err = await self.reset_task
        self._send(self.snapshot(self.system.clock()))
        return f"Reset failed: {err}" if err else None

    async def recover(self, node: str) -> str | None:
        if node not in NODES:
            return f"No node {node!r}."
        if err := self.busy():
            return err
        if self.nodes[node].frozen and (err := await self.system.inject("resume_node", node)):
            return f"resume_node {node}: {err}"
        if err := await self.system.inject("recover", node):
            return f"recover {node}: {err}"
        return None

    # ----- the WebSocket ------------------------------------------------------------------

    async def _handler(self, ws: ServerConnection) -> None:
        self.clients.add(ws)
        try:
            await self._hello(ws)
            async for text in ws:
                await self._on_message(ws, text)
        except ConnectionClosed:
            pass
        finally:
            self.clients.discard(ws)

    def _notice(self, text: str, level: str = "error", to: Any = None) -> None:
        self._send({"type": "notice", "level": level, "text": text}, to)

    async def _on_message(self, ws: ServerConnection, text: Any) -> None:
        try:
            msg = json.loads(text)
            kind = msg["type"]
        except (ValueError, TypeError, KeyError):
            self._notice("Messages must be JSON objects with a type.", to={ws})
            return
        err: str | None = None
        try:
            if kind == "run":
                name = msg.get("script")
                if name not in SCRIPTS:
                    err = f"Unknown script {name!r}."
                else:
                    err = self.start_run(self.load(name))
            elif kind == "run_scenario":
                script = self._scenario_script(str(msg.get("scenario")))
                err = self.start_run(script) if script else f"No scenario {msg.get('scenario')!r}."
            elif kind == "pause_after_step":
                if self.runner:
                    self.runner.pause()
                else:
                    err = "Nothing is running."
            elif kind == "resume":
                if self.runner:
                    self.runner.resume()
                else:
                    err = "Nothing is running."
            elif kind == "stop_and_reset":
                self._notice("Stopping and resetting both nodes…", "info")
                err = await self.stop_and_reset()
                if not err:
                    self._notice("Both nodes are reset: A primary, B standby.", "info")
            elif kind == "recover":
                err = await self.recover(str(msg.get("node")))
            else:
                err = f"Unknown message type {kind!r}."
        except ScenarioError as e:
            err = f"Script error: {e}"
        if err:
            self._notice(err, to={ws})
        self._send(self.snapshot(self.system.clock()))

    # ----- HTTP: static files and run records ---------------------------------------------

    def _http(
        self, conn: ServerConnection, request: Request
    ) -> Response | Awaitable[Response] | None:
        path = urllib.parse.unquote(request.path.split("?", 1)[0])
        if path == "/ws":
            origin = request.headers.get("Origin")
            host = request.headers.get("Host")
            if origin and not self.origin_allowed(origin, host):
                log.warning(
                    "refused a WebSocket from origin %s (the server was reached as %s); "
                    "if that page is yours, restart with --allow-origin %s",
                    origin,
                    host,
                    normalize_origin(origin),
                )
                return self._response(403, b"WebSocket from another origin refused\n")
            return None
        if path.startswith("/runs/") and path.endswith(".zip"):
            # Compressing a run record takes 10-15 ms: off the event loop the plant runs on.
            return asyncio.to_thread(self._run_zip, path[len("/runs/") : -len(".zip")])
        return self._static(path)

    def origin_allowed(self, origin: str, host: str | None) -> bool:
        """The page's own server, or an origin allowed by name. Anything else could be another
        site in the same browser trying to inject faults."""
        if urllib.parse.urlsplit(origin).netloc == host:
            return True
        return normalize_origin(origin) in self.allow_origins

    @staticmethod
    def _response(
        status: int,
        body: bytes,
        ctype: str = "text/plain; charset=utf-8",
        extra: tuple[tuple[str, str], ...] = (),
    ) -> Response:
        headers = Headers(
            [
                ("Date", email.utils.formatdate(usegmt=True)),
                ("Connection", "close"),
                ("Content-Length", str(len(body))),
                ("Content-Type", ctype),
                ("Cache-Control", "no-cache"),
                ("X-Content-Type-Options", "nosniff"),
                *extra,
            ]
        )
        return Response(status, HTTPStatus(status).phrase, headers, body)

    def _static(self, path: str) -> Response:
        parts = [p for p in path.split("/") if p]
        if any(p.startswith(".") for p in parts):
            return self._response(404, b"Not found\n")
        full = (self.static_dir.joinpath(*parts) if parts else self.static_dir).resolve()
        if full.is_dir():
            full = full / "index.html"
        if not full.is_relative_to(self.static_dir) or not full.is_file():
            return self._response(404, b"Not found\n")
        ctype = TYPES.get(full.suffix) or mimetypes.guess_type(full.name)[0]
        ctype = ctype or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "image/svg+xml":
            ctype += "; charset=utf-8"
        return self._response(200, full.read_bytes(), ctype)

    def _run_zip(self, name: str) -> Response:
        run = (self.runs_dir / name).resolve()
        if not RUN_NAME.match(name) or not run.is_relative_to(self.runs_dir) or not run.is_dir():
            return self._response(404, b"No such run record\n")
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted(run.rglob("*")):
                if f.is_file():
                    z.write(f, f"{name}/{f.relative_to(run)}")
        return self._response(
            200,
            buf.getvalue(),
            "application/zip",
            (("Content-Disposition", f'attachment; filename="{name}.zip"'),),
        )
