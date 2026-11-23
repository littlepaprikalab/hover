"""The rig's UDP services (docs/03): the plant, the monitor, the fault client, the local relay.

Everything runs on one asyncio loop. Each service stamps what it receives with the rig's
monotonic clock and publishes it on the hub.
"""

from __future__ import annotations

import asyncio
import itertools
import json
from collections import Counter
from collections.abc import Callable
from typing import Any

from rig.config import RigConfig
from rig.obs import CommandObs, EventObs, HeartbeatObs, Hub, PlantObs, node_name
from rig.plant import Plant
from rig.protocol import Command, Heartbeat, ProtocolError, decode_as

Clock = Callable[[], int]
OnDatagram = Callable[[bytes, tuple[str, int]], None]
NO_REPLY = "no reply from faultd"  # FaultClient.wait: the node did not answer in time


class _Proto(asyncio.DatagramProtocol):
    def __init__(self, on_datagram: OnDatagram) -> None:
        self.on_datagram = on_datagram

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self.on_datagram(data, addr)

    def error_received(self, exc: Exception) -> None:
        # ICMP "port unreachable" while a node is down or restarting: expected, ignore.
        pass


async def open_udp(ip: str, port: int, on_datagram: OnDatagram) -> asyncio.DatagramTransport:
    loop = asyncio.get_running_loop()
    transport, _ = await loop.create_datagram_endpoint(
        lambda: _Proto(on_datagram), local_addr=(ip, port)
    )
    return transport


class PlantService:
    """Sends a SENSOR packet to both nodes every cycle and arbitrates their COMMANDs."""

    def __init__(self, hub: Hub, rig: RigConfig, plant: Plant, clock: Clock) -> None:
        self.hub, self.rig, self.plant, self.clock = hub, rig, plant, clock
        self.bad_packets: Counter[str] = Counter()
        self.held = False
        self._transport: asyncio.DatagramTransport | None = None
        self._task: asyncio.Task[None] | None = None
        self._was_crashed = False

    async def start(self) -> None:
        self._transport = await open_udp(self.rig.rig_addr, self.rig.port_command, self._on_cmd)
        self._task = asyncio.create_task(self._loop())

    def close(self) -> None:
        if self._task:
            self._task.cancel()
        if self._transport:
            self._transport.close()

    def hold(self) -> None:
        """Reset the plant and go quiet: no sensor packets, commands ignored (suite reset)."""
        self.held = True
        now = self.clock()
        self.plant.reset(now)
        self._was_crashed = False
        self.hub.rig_event(now, "plant_reset")

    def release(self) -> None:
        self.held = False

    def _on_cmd(self, data: bytes, addr: tuple[str, int]) -> None:
        now = self.clock()
        try:
            cmd = decode_as(data, Command)
        except ProtocolError as e:
            self.bad_packets[e.reason] += 1
            return
        if self.held or self._transport is None:
            return
        result = self.plant.on_command(cmd, now)
        self._transport.sendto(result.pack(), (addr[0], self.rig.port_plant_in))
        self.hub.publish(
            CommandObs(
                now,
                node_name(cmd.sender),
                cmd.seq,
                cmd.epoch,
                result.result,
                node_name(result.owner),
                result.current_epoch,
            )
        )

    async def _loop(self) -> None:
        period = self.plant.timing.cycle_ms * 1_000_000
        next_ns = self.clock()
        while True:
            now = self.clock()
            if not self.held and self._transport is not None:
                sensor = self.plant.sensor(now)
                data = sensor.pack()
                for ip in self.rig.nodes.values():
                    self._transport.sendto(data, (ip, self.rig.port_plant_in))
                p = self.plant
                self.hub.publish(
                    PlantObs(
                        now,
                        sensor.plant_cycle,
                        p.altitude_m,
                        p.vspeed_m_s,
                        p.thrust_at(now),
                        node_name(p.owner),
                        p.current_epoch,
                        sensor.last_accept_age_ms,
                        p.crashed,
                        p.armed,
                    )
                )
                if p.crashed and not self._was_crashed:
                    self.hub.rig_event(now, "plant_crashed", altitude_m=0.0)
                self._was_crashed = p.crashed
            next_ns += period
            delay = next_ns - self.clock()
            if delay < -period:  # fell far behind (host stalled): do not burst to catch up
                next_ns = self.clock()
                delay = 0
            await asyncio.sleep(max(delay, 0) / 1e9)


class Monitor:
    """Receives the heartbeat copies (47005) and node events (47006)."""

    def __init__(self, hub: Hub, rig: RigConfig, clock: Clock) -> None:
        self.hub, self.rig, self.clock = hub, rig, clock
        self.bad_packets: Counter[str] = Counter()
        self._transports: list[asyncio.DatagramTransport] = []

    async def start(self) -> None:
        ip = self.rig.rig_addr
        self._transports = [
            await open_udp(ip, self.rig.port_monitor, self._on_heartbeat),
            await open_udp(ip, self.rig.port_events, self._on_event),
        ]

    def close(self) -> None:
        for t in self._transports:
            t.close()

    def _on_heartbeat(self, data: bytes, addr: tuple[str, int]) -> None:
        now = self.clock()
        try:
            hb = decode_as(data, Heartbeat)
        except ProtocolError as e:
            self.bad_packets[e.reason] += 1
            return
        self.hub.publish(HeartbeatObs(now, node_name(hb.sender), hb))

    def _on_event(self, data: bytes, addr: tuple[str, int]) -> None:
        now = self.clock()
        try:
            event = json.loads(data)
        except ValueError:
            self.bad_packets["json"] += 1
            return
        if (
            not isinstance(event, dict)
            or event.get("node") not in ("A", "B")
            or not isinstance(event.get("type"), str)
        ):
            self.bad_packets["event"] += 1
            return
        self.hub.publish(EventObs(now, event["node"], event["type"], event))


class FaultClient:
    """Sends fault commands to a node's faultd (47004) and waits for the reply."""

    def __init__(self, rig: RigConfig) -> None:
        self.rig = rig
        self._ids = itertools.count(1)
        self._pending: dict[str, asyncio.Future[dict[str, Any]]] = {}
        self._transport: asyncio.DatagramTransport | None = None

    async def start(self) -> None:
        self._transport = await open_udp(self.rig.rig_addr, 0, self._on_reply)

    def close(self) -> None:
        if self._transport:
            self._transport.close()

    def _on_reply(self, data: bytes, addr: tuple[str, int]) -> None:
        try:
            reply = json.loads(data)
            fut = self._pending.pop(reply["id"])
        except (ValueError, KeyError, TypeError):
            return
        if not fut.done():
            fut.set_result(reply)

    def send(self, node: str, op: str, **fields: Any) -> asyncio.Future[dict[str, Any]]:
        """Send now (so the caller's t0 is right) and return a future for the reply."""
        assert self._transport is not None, "FaultClient.start() not called"
        fid = f"f-{next(self._ids):04d}"
        fut: asyncio.Future[dict[str, Any]] = asyncio.get_running_loop().create_future()
        self._pending[fid] = fut
        msg = json.dumps({"id": fid, "op": op, **fields}).encode()
        self._transport.sendto(msg, (self.rig.nodes[node], self.rig.port_fault))
        return fut

    async def wait(self, fut: asyncio.Future[dict[str, Any]]) -> str | None:
        """None if the node applied the fault, else the reason it did not (``NO_REPLY`` if
        faultd did not answer in time)."""
        try:
            reply = await asyncio.wait_for(fut, self.rig.fault_reply_timeout_ms / 1000)
        except TimeoutError:
            # Forget it: a reply that never comes would otherwise be waited for forever.
            for fid, pending in list(self._pending.items()):
                if pending is fut:
                    del self._pending[fid]
            return NO_REPLY
        return None if reply.get("ok") else str(reply.get("error") or "rejected")


class HeartbeatRelay:
    """Local mode only: carries heartbeats between the nodes, so a link cut can drop them.

    Each node's config sends heartbeats to the relay address of its peer (target/*.local.conf);
    the relay forwards them to the peer's real address unless the link is cut.
    """

    def __init__(self, rig: RigConfig) -> None:
        self.rig = rig
        self.cut = False
        self.forwarded = 0
        self.dropped = 0
        self._transports: dict[str, asyncio.DatagramTransport] = {}

    async def start(self) -> None:
        for node, ip in self.rig.relays.items():
            self._transports[node] = await open_udp(
                ip, self.rig.port_heartbeat, lambda d, a, n=node: self._forward(n, d)
            )

    def close(self) -> None:
        for t in self._transports.values():
            t.close()

    def _forward(self, node: str, data: bytes) -> None:
        if self.cut:
            self.dropped += 1
            return
        self.forwarded += 1
        self._transports[node].sendto(data, (self.rig.nodes[node], self.rig.port_heartbeat))
