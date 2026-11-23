"""The scenario runner against a fake system: no nodes, no sockets.

``FakeSystem`` plays two nodes in a few lines: it publishes heartbeats, plant samples and
accepted commands every cycle, and reacts to a handful of faults the way the real nodes do
(freeze the primary: the standby takes over one epoch up). That is enough to test the
runner's lifecycle: reset, preconditions, injection, checks, settle, stop and continue.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest

from rig.config import PlantConfig, RigConfig
from rig.obs import CommandObs, EventObs, HeartbeatObs, Hub, PlantObs
from rig.protocol import CommandResultCode, Health, Heartbeat, HeartbeatFlag, Role, Sender
from rig.runner import Runner
from rig.scenario import parse
from rig.view import View

SENDER = {"A": Sender.NODE_A, "B": Sender.NODE_B}


class FakePlant:
    def __init__(self) -> None:
        self.held = False

    def hold(self) -> None:
        self.held = True

    def release(self) -> None:
        self.held = False


class FakeSystem:
    def __init__(self, fail_ops: dict[str, str] | None = None) -> None:
        self.rig = RigConfig(poll_ms=2, reset_timeout_s=2.0)
        self.plant_config = PlantConfig()
        self.clock = time.monotonic_ns
        self.hub = Hub()
        self.view = View(self.rig, self.plant_config)
        self.hub.subscribe(self.view.on_obs)
        self.plant = FakePlant()
        self.fail_ops = fail_ops or {}
        self.injected: list[tuple[str, str | None]] = []
        self.nodes = {
            "A": {"role": Role.PRIMARY, "epoch": 1, "alive": True},
            "B": {"role": Role.STANDBY, "epoch": 0, "alive": True},
        }
        self.epoch = 1
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.get_running_loop().create_task(self._loop())

    def close(self) -> None:
        if self._task:
            self._task.cancel()

    def event(self, node: str, type_: str, **fields: Any) -> None:
        self.hub.publish(
            EventObs(self.clock(), node, type_, {"node": node, "type": type_, **fields})
        )

    def primary(self) -> str | None:
        """The live primary with the highest epoch (a frozen one still thinks it is primary)."""
        live = [n for n, s in self.nodes.items() if s["role"] == Role.PRIMARY and s["alive"]]
        return max(live, key=lambda n: self.nodes[n]["epoch"], default=None)

    async def _loop(self) -> None:
        seq = 0
        while True:
            now = self.clock()
            for n, s in self.nodes.items():
                if s["alive"] and s["role"] != Role.BOOT:
                    other = "B" if n == "A" else "A"
                    flags = HeartbeatFlag.NONE
                    if s["role"] == Role.PRIMARY and not self.nodes[other]["alive"]:
                        flags |= HeartbeatFlag.NO_STANDBY
                    hb = Heartbeat(
                        SENDER[n], seq, s["epoch"], now, s["role"], Health.OK, flags, seq, 0, 0
                    )
                    self.hub.publish(HeartbeatObs(now, n, hb))
            p = self.primary()
            if not self.plant.held:
                if p:
                    self.hub.publish(
                        CommandObs(
                            now,
                            p,
                            seq,
                            self.nodes[p]["epoch"],
                            CommandResultCode.ACCEPTED,
                            p,
                            self.epoch,
                        )
                    )
                self.hub.publish(
                    PlantObs(now, seq, 10.0, 0.0, 14.7, p or "rig", self.epoch, 5, False, True)
                )
            seq += 1
            await asyncio.sleep(0.02)

    async def _later(self, ms: float, fn: Any) -> None:
        await asyncio.sleep(ms / 1000)
        fn()

    def _soon(self, ms: float, fn: Any) -> None:
        asyncio.get_running_loop().create_task(self._later(ms, fn))

    async def inject(self, op: str, node: str | None = None, **args: Any) -> str | None:
        self.injected.append((op, node))
        if op in self.fail_ops:
            return self.fail_ops[op]
        if op == "soft_reset":
            s = self.nodes[node]
            s.update(role=Role.BOOT, alive=True, epoch=0)
            self._soon(2, lambda: self.event(node, "boot"))

            def booted() -> None:
                self.epoch = 1
                s.update(
                    role=Role.PRIMARY if node == "A" else Role.STANDBY,
                    epoch=1 if node == "A" else 0,
                )

            self._soon(30, booted)
        elif op == "freeze_node":
            was_primary = self.nodes[node]["role"] == Role.PRIMARY
            self.nodes[node]["alive"] = False
            other = "B" if node == "A" else "A"
            if was_primary:

                def take() -> None:
                    self.epoch += 1
                    self.nodes[other].update(role=Role.PRIMARY, epoch=self.epoch)
                    self.event(other, "takeover", kind="detected", epoch=self.epoch)
                    self.event(other, "role_change", to="PRIMARY")

                self._soon(60, take)
        elif op == "resume_node":
            self.nodes[node]["alive"] = True
        elif op == "delay_cycle":
            self._soon(20, lambda: self.event(node, "deadline_missed"))
        return None


SCRIPT = {
    "name": "mini",
    "mode": "gauntlet",
    "settle_s": 0.1,
    "precondition_timeout_s": 0.5,
    "step_timeout_s": 1.0,
    "steps": [
        {
            "id": 1,
            "name": "One missed deadline",
            "requires": {"primary": "A", "standby": "B"},
            "inject": {"op": "delay_cycle", "target": "primary", "ms": 30},
            "expect": [
                {"event": "deadline_missed", "node": "primary", "within_ms": 100},
                {"no_event": "role_change", "node": "any", "for_ms": 100},
                {"metric": "altitude_dev_m", "max": 0.1},
            ],
        },
        {
            "id": 2,
            "name": "Primary goes silent",
            "requires": {"primary": "A", "standby": "B"},
            "inject": {"op": "freeze_node", "target": "primary"},
            "expect": [
                {
                    "event": "takeover",
                    "node": "standby",
                    "where": {"kind": "detected"},
                    "within_ms": 300,
                },
                {"metric": "takeover_ms", "max": 200},
                {"role": {"B": "PRIMARY", "A": "SILENT"}, "by_ms": 500},
                {"epoch": "+1"},
            ],
        },
    ],
}


def run(script: dict, tmp_path: Path | None = None, **fake: Any) -> tuple[dict, FakeSystem]:
    async def go() -> tuple[dict, FakeSystem]:
        system = FakeSystem(**fake)
        system.start()
        try:
            runner = Runner(system, parse(script), "fake", tmp_path)  # type: ignore[arg-type]
            return await runner.run(), system
        finally:
            system.close()

    return asyncio.run(go())


def ops(system: FakeSystem, op: str) -> int:
    return sum(o == op for o, _ in system.injected)


def test_gauntlet_passes_and_writes_records(tmp_path: Path) -> None:
    results, system = run(SCRIPT, tmp_path)
    steps = results["scenarios"][0]["steps"]
    assert results["state"] == "passed", steps
    assert [s["state"] for s in steps] == ["passed", "passed"]
    assert steps[1]["targets"] == {"primary": "A", "standby": "B"}
    takeover = next(c for c in steps[1]["checks"] if c["text"].startswith("takeover_ms"))
    assert 55 <= takeover["measured"] <= 200
    # One reset before step 1, and none at the end.
    assert ops(system, "soft_reset") == 2 and ops(system, "cut_link") == 1
    for name in (
        "events.jsonl",
        "heartbeats.csv",
        "plant.csv",
        "commands.csv",
        "results.json",
        "summary.md",
    ):
        assert (tmp_path / name).exists(), name
    assert json.loads((tmp_path / "results.json").read_text())["state"] == "passed"
    summary = (tmp_path / "summary.md").read_text()
    assert summary.startswith("# mini: PASSED (2/2 steps passed)")
    assert "| 2 | Primary goes silent | passed |" in summary
    rig_events = [
        json.loads(line)["type"]
        for line in (tmp_path / "events.jsonl").open()
        if '"node": "rig"' in line
    ]
    assert rig_events[0] == "run_started" and rig_events[-1] == "run_finished"
    assert "reset_done" in rig_events and rig_events.count("step_passed") == 2


def test_gauntlet_stops_at_the_first_failure() -> None:
    script = json.loads(json.dumps(SCRIPT))
    script["steps"][0]["expect"].append({"event": "never_happens", "node": "A", "within_ms": 50})
    results, system = run(script)
    steps = results["scenarios"][0]["steps"]
    assert results["state"] == "failed"
    assert steps[0]["state"] == "failed" and "never_happens" in steps[0]["message"]
    assert steps[1]["state"] == "pending"
    assert ops(system, "freeze_node") == 0  # nothing more injected
    assert ops(system, "soft_reset") == 2  # and no reset after the failure


def test_suite_resets_before_each_scenario_and_carries_on() -> None:
    steps = SCRIPT["steps"]
    bad = json.loads(json.dumps(steps[0]))
    bad["expect"] = [{"event": "never_happens", "node": "A", "within_ms": 50}]
    script = {
        **{k: v for k, v in SCRIPT.items() if k != "steps"},
        "mode": "suite",
        "scenarios": [
            {"id": "broken", "steps": [bad]},
            {"id": "primary_silent", "steps": [steps[1]]},
        ],
    }
    results, system = run(script)
    assert [sc["state"] for sc in results["scenarios"]] == ["failed", "passed"]
    assert results["state"] == "failed"
    assert ops(system, "soft_reset") == 4


def test_precondition_failure_says_what_it_found() -> None:
    script = json.loads(json.dumps(SCRIPT))
    script["steps"][0]["requires"] = {"primary": "B"}
    results, system = run(script)
    step = results["scenarios"][0]["steps"][0]
    assert step["state"] == "failed"
    assert step["message"].startswith("precondition: expected B PRIMARY (healthy); found A PRIMARY")
    assert ops(system, "delay_cycle") == 0


def test_a_fault_the_node_rejects_fails_the_step() -> None:
    results, _ = run(SCRIPT, fail_ops={"delay_cycle": "control unreachable"})
    step = results["scenarios"][0]["steps"][0]
    assert step["state"] == "failed"
    assert step["message"] == "inject delay_cycle: control unreachable"


def test_a_failed_reset_fails_the_scenario() -> None:
    results, system = run(SCRIPT, fail_ops={"soft_reset": "no reply from faultd"})
    sc = results["scenarios"][0]
    assert sc["state"] == "failed" and sc["message"].startswith("reset failed: soft_reset")
    assert ops(system, "delay_cycle") == 0


@pytest.mark.parametrize("limit, state", [(200, "passed"), (10, "failed")])
def test_forcing_a_failure_with_a_tight_limit(limit: int, state: str) -> None:
    """docs/07, M3: the stopped-on-failure state is shown by setting takeover_ms to 10."""
    script = json.loads(json.dumps(SCRIPT))
    script["steps"] = script["steps"][1:]
    script["limits"] = {"takeover_ms": limit}
    script["steps"][0]["expect"][1] = {"metric": "takeover_ms"}
    results, _ = run(script)
    assert results["state"] == state
