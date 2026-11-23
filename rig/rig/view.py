"""The rig's current picture of the system, built only from what it has received."""

from __future__ import annotations

from rig.config import PlantConfig, RigConfig
from rig.obs import CommandObs, EventObs, HeartbeatObs, Obs, PlantObs
from rig.protocol import Health, HeartbeatFlag, Role

_NS_PER_MS = 1_000_000
NODES = ("A", "B")


class View:
    def __init__(self, rig: RigConfig | None = None, plant: PlantConfig | None = None) -> None:
        self.rig = rig or RigConfig()
        self.target_m = (plant or PlantConfig()).target_altitude_m
        self.heartbeats: dict[str, HeartbeatObs] = {}
        self.plant: PlantObs | None = None
        self.last_accept: CommandObs | None = None
        self.last_role_change_ns: int | None = None
        self._epoch = 0

    def on_obs(self, obs: Obs) -> None:
        if isinstance(obs, HeartbeatObs):
            self.heartbeats[obs.node] = obs
        elif isinstance(obs, PlantObs):
            self.plant = obs
            self._epoch = obs.epoch
        elif isinstance(obs, CommandObs):
            self._epoch = obs.current_epoch
            if obs.accepted:
                self.last_accept = obs
        elif isinstance(obs, EventObs) and obs.type == "role_change":
            self.last_role_change_ns = obs.rx_ns

    def fresh(self, node: str, now_ns: int, since: int = 0) -> HeartbeatObs | None:
        """The node's last heartbeat if it is fresh (and arrived at or after ``since``)."""
        hb = self.heartbeats.get(node)
        if hb is None or hb.rx_ns < since or now_ns - hb.rx_ns > self.rig.hb_fresh_ms * _NS_PER_MS:
            return None
        return hb

    def role(self, node: str, now_ns: int, since: int = 0) -> Role | None:
        """The node's role from a fresh heartbeat; None while it is silent."""
        hb = self.fresh(node, now_ns, since)
        return hb.hb.role if hb else None

    def healthy(self, node: str, now_ns: int, since: int = 0) -> bool:
        hb = self.fresh(node, now_ns, since)
        return hb is not None and hb.hb.health == Health.OK

    def flag(self, node: str, flag: HeartbeatFlag, now_ns: int, since: int = 0) -> bool:
        hb = self.fresh(node, now_ns, since)
        return hb is not None and bool(hb.hb.flags & flag)

    def flying_under(self, node: str, since: int = 0) -> bool:
        """The drone is armed and the plant's owner is this node, by a plant report received
        at or after `since` (a held plant sends none, so the last one can predate a reset)."""
        p = self.plant
        return p is not None and p.rx_ns >= since and p.armed and p.owner == node

    def with_role(self, role: Role, now_ns: int) -> list[str]:
        return [n for n in NODES if self.role(n, now_ns) == role]

    @property
    def plant_epoch(self) -> int:
        """The plant's epoch, from whichever arrived last: a sensor packet or a command result."""
        return self._epoch

    def altitude_dev_m(self) -> float | None:
        return abs(self.plant.altitude_m - self.target_m) if self.plant else None

    def describe(self, now_ns: int) -> str:
        parts = []
        for n in NODES:
            hb = self.fresh(n, now_ns)
            if hb is None:
                parts.append(f"{n} silent")
            else:
                parts.append(f"{n} {hb.hb.role.name} {hb.hb.health.name.lower()} e{hb.hb.epoch}")
        parts.append(f"plant epoch {self.plant_epoch}")
        return ", ".join(parts)
