"""The scenario runner (docs/04): suite and gauntlet modes, one engine.

Per step: check preconditions, inject, check expectations as data arrives, settle. A gauntlet
stops at the first failed step: it injects nothing more, does not reset, and leaves the drone
flying. A suite resets the system before every scenario and carries on after a failure.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from rig import checks as ck
from rig.obs import EventObs, Obs, PlantObs
from rig.protocol import HeartbeatFlag, Role
from rig.records import Recorder, repo_path, write_results
from rig.scenario import Scenario, Script, Step
from rig.services import NO_REPLY
from rig.system import System
from rig.view import NODES

NS_PER_S = 1_000_000_000
START = {"primary": "A", "standby": "B"}

UpdateFn = Callable[[dict[str, Any]], None]


class Runner:
    def __init__(
        self,
        system: System,
        script: Script,
        target: str = "local",
        run_dir: Path | None = None,
        on_update: UpdateFn | None = None,
    ) -> None:
        self.system, self.script, self.run_dir = system, script, run_dir
        self.view = system.view
        self.on_update = on_update
        self.stop_requested = False
        self.pause_requested = False
        self._resume = asyncio.Event()
        self.results: dict[str, Any] = {
            "script": script.name,
            "mode": script.mode,
            "path": repo_path(script.path),
            "target": target,
            "started_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "state": "pending",
            "paused": False,
            "limits": vars(script.limits),
            "scenarios": [
                {
                    "id": sc.id,
                    "name": sc.name,
                    "state": "pending",
                    "message": "",
                    "steps": [
                        {
                            "id": st.id,
                            "name": st.name,
                            "state": "pending",
                            "message": "",
                            "targets": {},
                            "t0_rx_ns": None,
                            "checks": [],
                        }
                        for st in sc.steps
                    ],
                }
                for sc in script.scenarios
            ],
        }

    # ----- helpers ------------------------------------------------------------------------

    def now(self) -> int:
        return self.system.clock()

    def _update(self) -> None:
        if self.on_update:
            self.on_update(self.results)

    # ----- control from outside (the dashboard) -------------------------------------------

    def pause(self) -> None:
        """Hold before the next step starts; the flight carries on meanwhile."""
        self.pause_requested = True
        self._resume.clear()

    def resume(self) -> None:
        self.pause_requested = False
        self._resume.set()

    def stop(self) -> None:
        """Start no further step. The caller cancels the run task to stop the current one."""
        self.stop_requested = True
        self._resume.set()

    async def _pause_point(self) -> None:
        if not self.pause_requested or self.stop_requested:
            return
        self.results["paused"] = True
        self.system.hub.rig_event(self.now(), "run_paused")
        self._update()
        await self._resume.wait()
        self.results["paused"] = False
        self.system.hub.rig_event(self.now(), "run_resumed")
        self._update()

    def _sleep(self) -> Any:
        return asyncio.sleep(self.system.rig.poll_ms / 1000)

    async def _wait(self, pred: Callable[[int], bool], timeout_s: float) -> bool:
        deadline = self.now() + int(timeout_s * NS_PER_S)
        while True:
            now = self.now()
            if pred(now):
                return True
            if now > deadline:
                return False
            await self._sleep()

    def requires_hold(self, requires: dict[str, str], now: int, since: int = 0) -> bool:
        return all(
            self.view.role(node, now, since) == Role[role.upper()]
            and self.view.healthy(node, now, since)
            for role, node in requires.items()
        )

    async def _settle(self, t_from: int, timeout_s: float, watch: list[ck.Check]) -> str | None:
        """Wait for settle_s of steady flight: no role change, altitude within the band."""
        settle_ns = int(self.script.settle_s * NS_PER_S)
        if settle_ns == 0:
            return None
        band = self.script.limits.altitude_dev_m
        target = self.system.plant_config.target_altitude_m
        dev = self.view.altitude_dev_m()
        last_bad = [
            max(
                t_from,
                self.view.last_role_change_ns or 0,
                self.now() if dev is not None and dev > band else 0,
            )
        ]

        def track(obs: Obs) -> None:
            if isinstance(obs, PlantObs) and abs(obs.altitude_m - target) > band:
                last_bad[0] = obs.rx_ns
            elif isinstance(obs, EventObs) and obs.type == "role_change":
                last_bad[0] = obs.rx_ns

        unsub = self.system.hub.subscribe(track)
        try:
            deadline = self.now() + int(timeout_s * NS_PER_S)
            while True:
                now = self.now()
                if any(c.state == ck.FAILED for c in watch):
                    return None
                if now - last_bad[0] >= settle_ns:
                    return None
                if now > deadline:
                    return f"did not settle: {self.view.describe(now)}"
                await self._sleep()
        finally:
            unsub()

    # ----- reset (docs/04, "Suite reset between scenarios") -------------------------------

    async def reset(self) -> str | None:
        """Back to A primary at epoch 1, B standby, altitude settled. None, or what failed.

        The link stays cut while the nodes reboot, so neither hears the other's old
        processes; the plant is reset and held quiet until both nodes have rebooted, so
        Node A finds it unowned at epoch 0 when its boot listen ends. A reset that fails
        still restores the link, so it never leaves the nodes cut off from each other.
        """
        err = await self._reset()
        if err and (link_err := await self.system.inject("restore_link")):
            err += f"; restore_link: {link_err}"
        return err

    async def _reset(self) -> str | None:
        sys, view = self.system, self.view
        timeout = sys.rig.reset_timeout_s
        sys.hub.rig_event(self.now(), "reset_started")
        for op, node in (("cut_link", None), ("resume_node", "A"), ("resume_node", "B")):
            if err := await sys.inject(op, node):
                return f"{op} {node or ''}: {err}".replace("  ", " ")

        # A node that was just started needs a moment: wait for both nodes' heartbeats. A node
        # that stays silent gets the soft_reset all the same (_soft_reset): its redundancy
        # process may be gone, given up after a crash loop, and only the reset brings it back.
        await self._wait(
            lambda now: all(view.fresh(n, now) for n in NODES), sys.rig.reset_silent_wait_s
        )
        sys.plant.hold()
        t = self.now()
        booted: set[str] = set()

        def on_boot(obs: Obs) -> None:
            if isinstance(obs, EventObs) and obs.type == "boot" and obs.rx_ns >= t:
                booted.add(obs.node)

        unsub = sys.hub.subscribe(on_boot)
        try:
            deadline = t + int(timeout * NS_PER_S)
            errs = await asyncio.gather(*(self._soft_reset(n, deadline) for n in NODES))
            if any(errs):
                return f"soft_reset ({view.describe(self.now())}): " + "; ".join(
                    f"{n}: {e}" for n, e in zip(NODES, errs, strict=True) if e
                )
            if not await self._wait(lambda now: booted >= set(NODES), timeout):
                return f"nodes did not reboot after soft_reset (boot seen from {sorted(booted)})"
        finally:
            unsub()
            sys.plant.release()

        # Only heartbeats from the new processes count: the old ones stay fresh for a moment.
        # Likewise the plant: it sent nothing while held, so its last report shows the drone
        # flying under the old processes.
        def rebooted(now: int) -> bool:
            return self.requires_hold(START, now, since=t) and view.flying_under("A", since=t)

        if not await self._wait(rebooted, timeout):
            found = view.describe(self.now())
            return f"after soft_reset, expected A PRIMARY and flying, B STANDBY; found {found}"
        if err := await sys.inject("restore_link"):
            return f"restore_link: {err}"

        def joined(now: int) -> bool:
            return (
                rebooted(now)
                and not view.flag("A", HeartbeatFlag.NO_STANDBY, now)
                and not view.flag("B", HeartbeatFlag.PEER_LINK_LOST, now)
            )

        if not await self._wait(joined, timeout):
            return f"after restore_link: {view.describe(self.now())}"
        if err := await self._settle(self.now(), timeout, []):
            return err
        sys.hub.rig_event(self.now(), "reset_done", epoch=view.plant_epoch)
        return None

    async def _soft_reset(self, node: str, deadline: int) -> str | None:
        """soft_reset one node, sent again while its faultd does not answer, until ``deadline``.

        The reply, not a heartbeat, shows that a node can take the reset: one whose redundancy
        process is gone sends no heartbeats, and one that was just started may not have faultd
        listening yet. Sending it twice is harmless: faultd applies a reset before it replies,
        so every copy is applied while the plant is still held.
        """
        while True:
            err = await self.system.inject("soft_reset", node)
            if err != NO_REPLY or self.now() > deadline:
                return err
            await self._sleep()

    # ----- one step -----------------------------------------------------------------------

    def _resolve_targets(self, step: Step, now: int) -> dict[str, str]:
        targets = dict(step.requires)
        for name, role in (("primary", Role.PRIMARY), ("standby", Role.STANDBY)):
            if name not in targets:
                found = self.view.with_role(role, now)
                if len(found) == 1:
                    targets[name] = found[0]
        return targets

    async def run_step(self, step: Step, sr: dict[str, Any]) -> bool:
        s, view, hub = self.script, self.view, self.system.hub
        sr["state"] = "running"
        self._update()

        def fail(message: str) -> bool:
            sr["state"], sr["message"] = "failed", message
            hub.rig_event(self.now(), "step_failed", step=step.id, message=message)
            self._update()
            return False

        # 1. Preconditions.
        if not await self._wait(
            lambda now: self.requires_hold(step.requires, now), s.precondition_timeout_s
        ):
            want = ", ".join(f"{n} {r.upper()}" for r, n in step.requires.items())
            return fail(
                f"precondition: expected {want} (healthy); found {view.describe(self.now())}"
            )

        # 2. Resolve roles to nodes, build the checks, inject.
        targets = self._resolve_targets(step, self.now())
        node = None
        if step.inject and step.inject.target:
            node = targets.get(step.inject.target, step.inject.target)
            if node not in NODES:
                return fail(f"no node is {step.inject.target} right now")
        t0 = self.now()
        ctx = ck.StepContext(
            t0,
            targets,
            node,
            view.plant_epoch,
            view.last_accept.rx_ns if view.last_accept else None,
            s.limits,
        )
        target_m = self.system.plant_config.target_altitude_m
        checks = [ck.build(spec, ctx, target_m) for spec in step.expect]

        def feed(obs: Obs) -> None:
            for c in checks:
                if not c.done:
                    c.on_obs(obs)

        def sync() -> None:
            sr["checks"] = [c.to_dict() for c in checks]

        unsub = hub.subscribe(feed)
        sr.update(targets=targets, t0_rx_ns=t0)
        hub.rig_event(t0, "step_started", step=step.id, name=step.name, targets=targets)
        sync()
        self._update()
        try:
            if step.inject:
                if err := await self.system.inject(step.inject.op, node, **step.inject.args):
                    return fail(f"inject {step.inject.op}: {err}")

            # 3. Expectations, as data arrives.
            main = [c for c in checks if c.phase == "main"]
            deadline = t0 + int(s.step_timeout_s * NS_PER_S)
            states = [c.state for c in checks]
            while True:
                now = self.now()
                for c in main:
                    if not c.done:
                        c.update(now, view)
                if [c.state for c in checks] != states:
                    states = [c.state for c in checks]
                    sync()
                    self._update()
                if any(c.state == ck.FAILED for c in checks) or all(c.done for c in main):
                    break
                if now > deadline:
                    for c in main:
                        if not c.done:
                            c.finish(now, view)
                    break
                await self._sleep()

            # 4. Settle, then judge the checks that run to the end of settle.
            if not any(c.state == ck.FAILED for c in checks):
                settle = [c for c in checks if c.phase == "settle"]
                timeout = s.settle_s + s.step_timeout_s
                if err := await self._settle(t0, timeout, settle):
                    sync()
                    return fail(err)
                for c in settle:
                    c.finish(self.now(), view)
            sync()
            failed = [c for c in checks if c.state == ck.FAILED]
            if failed:
                return fail(f"{failed[0].text}: {failed[0].message}")
            sr["state"] = "passed"
            hub.rig_event(self.now(), "step_passed", step=step.id)
            self._update()
            return True
        finally:
            unsub()
            sync()

    # ----- whole runs ---------------------------------------------------------------------

    async def _run_scenario(self, sc: Scenario, scr: dict[str, Any], reset: bool) -> bool:
        scr["state"] = "running"
        self._update()
        if reset:
            if err := await self.reset():
                scr["state"], scr["message"] = "failed", f"reset failed: {err}"
                self._update()
                return False
        for step, sr in zip(sc.steps, scr["steps"], strict=True):
            await self._pause_point()
            if self.stop_requested:
                scr["state"], scr["message"] = "failed", "stopped by request"
                return False
            if not await self.run_step(step, sr):
                scr["state"] = "failed"
                scr["message"] = f"stopped at step {step.id}: {sr['message']}"
                self._update()
                return False
        scr["state"] = "passed"
        self._update()
        return True

    async def run(self) -> dict[str, Any]:
        recorder = Recorder(self.run_dir, self.system.hub) if self.run_dir else None
        hub = self.system.hub
        self.results["state"] = "running"
        hub.rig_event(self.now(), "run_started", script=self.script.name, mode=self.script.mode)
        try:
            ok = True
            for i, (sc, scr) in enumerate(
                zip(self.script.scenarios, self.results["scenarios"], strict=True)
            ):
                if self.stop_requested:
                    break
                reset = self.script.mode == "suite" or (i == 0 and self.script.reset_first)
                passed = await self._run_scenario(sc, scr, reset)
                ok = ok and passed
                if not passed and self.script.stop_on_failure:
                    break
            final_reset = self.script.reset_after and not (
                self.script.mode == "gauntlet" and not ok
            )
            if final_reset:
                if err := await self.reset():
                    self.results["message"] = f"final reset failed: {err}"
            # Stopped on a failure, with nothing reset: the drone keeps flying (docs/04).
            stopped_on_failure = (
                not ok
                and self.script.stop_on_failure
                and not self.stop_requested
                and not final_reset
            )
            ok = ok and all(sc["state"] == "passed" for sc in self.results["scenarios"])
            self.results["state"] = "passed" if ok else "failed"
            if self.stop_requested:
                self.results["state"] = "stopped"
            hub.rig_event(self.now(), "run_finished", state=self.results["state"])
            if stopped_on_failure and recorder and self.system.rig.record_after_failure_s > 0:
                # The verdict is out; keep recording what the nodes do next, then write it all.
                self._update()
                await asyncio.sleep(self.system.rig.record_after_failure_s)
        except asyncio.CancelledError:
            if self.results["state"] == "running":  # cancelled before the verdict
                for sc in self.results["scenarios"]:
                    for st in [sc, *sc["steps"]]:
                        if st["state"] == "running":
                            st["state"], st["message"] = "failed", "stopped by request"
                self.results["state"] = "stopped"
                hub.rig_event(self.now(), "run_finished", state="stopped")
            raise
        finally:
            if self.results["state"] == "running":
                self.results["state"] = "failed"
            self._update()
            if recorder:
                recorder.close()
            if self.run_dir:
                write_results(self.run_dir, self.results)
        return self.results
