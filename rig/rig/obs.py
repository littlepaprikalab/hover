"""What the rig observes, stamped with its own receive time, and the hub that fans it out.

CLAUDE.md rule 6: the rig is the single timekeeper. Every observation carries ``rx_ns`` (host
``time.monotonic_ns()`` on arrival); node timestamps are kept only as data.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from rig.protocol import CommandResultCode, Heartbeat, Sender

NODE_NAMES = {Sender.RIG: "rig", Sender.NODE_A: "A", Sender.NODE_B: "B"}


def node_name(sender: Sender) -> str:
    return NODE_NAMES[sender]


@dataclass(frozen=True, slots=True)
class EventObs:
    """A node event (docs/03) or a rig event (``node == "rig"``)."""

    rx_ns: int
    node: str
    type: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class HeartbeatObs:
    rx_ns: int
    node: str
    hb: Heartbeat


@dataclass(frozen=True, slots=True)
class CommandObs:
    """A command the plant arbitrated, and the result."""

    rx_ns: int
    node: str
    seq: int
    epoch: int
    result: CommandResultCode
    owner: str  # the plant's owner after this command
    current_epoch: int  # the plant's epoch after this command

    @property
    def accepted(self) -> bool:
        return self.result == CommandResultCode.ACCEPTED


@dataclass(frozen=True, slots=True)
class PlantObs:
    """The plant's state when it sent a sensor packet (once per cycle)."""

    rx_ns: int
    plant_cycle: int
    altitude_m: float
    vspeed_m_s: float
    thrust_n: float
    owner: str
    epoch: int
    last_accept_age_ms: int
    crashed: bool
    armed: bool


Obs = EventObs | HeartbeatObs | CommandObs | PlantObs
Subscriber = Callable[[Obs], None]


class Hub:
    """Synchronous fan-out: every subscriber sees every observation, in arrival order."""

    def __init__(self) -> None:
        self._subs: list[Subscriber] = []

    def subscribe(self, cb: Subscriber) -> Callable[[], None]:
        self._subs.append(cb)
        return lambda: self._subs.remove(cb) if cb in self._subs else None

    def publish(self, obs: Obs) -> None:
        for cb in list(self._subs):
            cb(obs)

    def rig_event(self, rx_ns: int, type_: str, **fields: Any) -> EventObs:
        obs = EventObs(rx_ns, "rig", type_, {"node": "rig", "type": type_, **fields})
        self.publish(obs)
        return obs
