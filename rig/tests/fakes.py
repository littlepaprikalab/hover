"""A fake two-node system for tests that need the runner or the server but no real nodes.

``FakeSystem`` plays two nodes in a few lines: it publishes heartbeats, plant samples and
accepted commands every cycle, and reacts to a handful of faults the way the real nodes do
(freeze the primary: the standby takes over one epoch up).
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from rig.config import PlantConfig, RigConfig, TimingConfig
from rig.obs import CommandObs, EventObs, HeartbeatObs, Hub, PlantObs
from rig.protocol import CommandResultCode, Health, Heartbeat, HeartbeatFlag, Role, Sender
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
    def __init__(
        self, fail_ops: dict[str, str] | None = None, no_reply: dict[str, int] | None = None
    ) -> None:
        self.rig = RigConfig(poll_ms=2, reset_timeout_s=2.0, record_after_failure_s=0.3)
        self.plant_config = PlantConfig()
        self.timing = TimingConfig()
        self.clock = time.monotonic_ns
        self.hub = Hub()
        self.view = View(self.rig, self.plant_config)
        self.hub.subscribe(self.view.on_obs)
        self.plant = FakePlant()
        self.fail_ops = fail_ops or {}
        # node -> how many more soft_resets its faultd leaves unanswered (and does not apply)
        self.no_reply = dict(no_reply or {})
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
        if op == "soft_reset" and self.no_reply.get(node or "", 0) > 0:
            self.no_reply[node or ""] -= 1
            await asyncio.sleep(0.05)  # the fault reply timeout, shortened
            return "no reply from faultd"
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
                    self.event(other, "takeover", kind="detected", epoch=self.epoch, peer_misses=3)
                    self.event(other, "role_change", to="PRIMARY")

                self._soon(60, take)
        elif op == "resume_node":
            self.nodes[node]["alive"] = True
        elif op == "delay_cycle":
            self._soon(20, lambda: self.event(node, "deadline_missed", late_ms=15))
        return None
