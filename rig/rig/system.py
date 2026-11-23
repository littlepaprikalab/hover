"""Everything the runner and the dashboard drive, behind one object.

``System`` owns the plant, the monitor, the fault client and a host backend. ``inject`` applies
any fault from docs/03 by name; the runner does not care whether it goes to faultd or the host.
"""

from __future__ import annotations

import time
from typing import Any

from rig.config import PlantConfig, RigConfig, TimingConfig
from rig.hosts import Host, LocalHost, LocalNodes, QemuHost
from rig.obs import Hub
from rig.plant import Plant
from rig.services import Clock, FaultClient, HeartbeatRelay, Monitor, PlantService
from rig.view import View

FAULTD_OPS = {"delay_cycle", "hang", "crash_loop", "clear", "recover", "soft_reset", "skew_clock"}
HOST_OPS = {"freeze_node", "resume_node", "cut_link", "restore_link"}
NODE_OPS = (FAULTD_OPS | HOST_OPS) - {"cut_link", "restore_link"}
ALL_OPS = FAULTD_OPS | HOST_OPS


class System:
    def __init__(
        self,
        rig: RigConfig,
        host: Host,
        timing: TimingConfig | None = None,
        plant: PlantConfig | None = None,
        clock: Clock = time.monotonic_ns,
    ) -> None:
        self.rig = rig
        self.timing = timing or TimingConfig()
        self.plant_config = plant or PlantConfig()
        self.clock = clock
        self.host = host
        self.hub = Hub()
        self.view = View(rig, self.plant_config)
        self.hub.subscribe(self.view.on_obs)
        self.plant = PlantService(
            self.hub, rig, Plant(self.plant_config, self.timing, clock()), clock
        )
        self.monitor = Monitor(self.hub, rig, clock)
        self.faults = FaultClient(rig)
        self.extra: list[Any] = []  # services owned by a backend (the local relay)

    async def start(self) -> None:
        for svc in (self.monitor, self.faults, self.plant, *self.extra):
            await svc.start()

    def close(self) -> None:
        for svc in (self.plant, self.monitor, self.faults, *self.extra):
            svc.close()

    async def inject(self, op: str, node: str | None = None, **args: Any) -> str | None:
        """Apply a fault now. Returns None, or why it could not be applied."""
        now = self.clock()
        self.hub.rig_event(now, "inject", op=op, target=node, **args)
        if op in FAULTD_OPS:
            if node not in self.rig.nodes:
                return f"{op} needs a target node, got {node!r}"
            return await self.faults.wait(self.faults.send(node, op, **args))
        if op == "freeze_node" and node:
            return await self.host.freeze(node)
        if op == "resume_node" and node:
            return await self.host.resume(node)
        if op == "cut_link":
            return await self.host.cut_link()
        if op == "restore_link":
            return await self.host.restore_link()
        return f"unknown op {op!r} (or missing target)"


def local_system(nodes: LocalNodes | None = None, **kwargs: Any) -> tuple[System, LocalNodes]:
    """Plant, monitor and relay on loopback; the caller starts the node processes."""
    rig = RigConfig.local()
    nodes = nodes or LocalNodes()
    relay = HeartbeatRelay(rig)
    system = System(rig, LocalHost(nodes, relay), **kwargs)
    system.extra.append(relay)
    return system, nodes


def qemu_system(**kwargs: Any) -> System:
    return System(RigConfig(), QemuHost(), **kwargs)
