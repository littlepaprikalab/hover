"""Smoke test of the real node processes on Linux (node/posix glue).

Builds the nodes, runs Node A and Node B as process groups against a minimal UDP harness
around the plant, then freezes the primary and resumes it. Skipped if the build fails.
The full rig (monitor, runner, scenarios) replaces this harness in later steps.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

import pytest

from rig.plant import Plant
from rig.protocol import Command, Heartbeat, ProtocolError, Role, decode

ROOT = Path(__file__).resolve().parents[2]
BIN = ROOT / "node" / "build" / "linux" / "bin"
NODES = {"A": "127.0.0.11", "B": "127.0.0.12"}


@pytest.fixture(scope="module")
def built() -> None:
    result = subprocess.run(
        ["make", "-s", "-C", str(ROOT / "node"), "HOST=linux"], capture_output=True, text=True
    )
    if result.returncode != 0 or not (BIN / "health").exists():
        pytest.skip(f"node build failed: {result.stderr[-500:]}")


class Harness:
    """Plant over UDP, plus collection of heartbeats and events."""

    def __init__(self) -> None:
        self.plant = Plant()
        self.lock = threading.Lock()
        self.heartbeats: dict[str, Heartbeat] = {}
        self.events: list[dict] = []
        self.stop = threading.Event()
        self.cmd = self._udp(47003)
        self.mon = self._udp(47005)
        self.evt = self._udp(47006)
        self.threads = [
            threading.Thread(target=self._sensor_loop, daemon=True),
            threading.Thread(target=self._command_loop, daemon=True),
            threading.Thread(target=self._monitor_loop, daemon=True),
            threading.Thread(target=self._event_loop, daemon=True),
        ]
        for t in self.threads:
            t.start()

    @staticmethod
    def _udp(port: int) -> socket.socket:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", port))
        s.settimeout(0.1)
        return s

    def _sensor_loop(self) -> None:
        next_t = time.monotonic()
        while not self.stop.is_set():
            with self.lock:
                data = self.plant.sensor(time.monotonic_ns()).pack()
            for ip in NODES.values():
                self.cmd.sendto(data, (ip, 47002))
            next_t += 0.02
            time.sleep(max(0.0, next_t - time.monotonic()))

    def _command_loop(self) -> None:
        while not self.stop.is_set():
            try:
                data, addr = self.cmd.recvfrom(256)
                packet = decode(data)
            except (TimeoutError, ProtocolError):
                continue
            if isinstance(packet, Command):
                with self.lock:
                    result = self.plant.on_command(packet, time.monotonic_ns())
                self.cmd.sendto(result.pack(), (addr[0], 47002))

    def _monitor_loop(self) -> None:
        while not self.stop.is_set():
            try:
                packet = decode(self.mon.recvfrom(256)[0])
            except (TimeoutError, ProtocolError):
                continue
            if isinstance(packet, Heartbeat):
                with self.lock:
                    self.heartbeats[packet.sender.name[-1]] = packet

    def _event_loop(self) -> None:
        while not self.stop.is_set():
            try:
                event = json.loads(self.evt.recvfrom(1024)[0])
            except (TimeoutError, ValueError):
                continue
            with self.lock:
                self.events.append(event)

    def role(self, node: str) -> tuple[Role | None, int]:
        with self.lock:
            hb = self.heartbeats.get(node)
        return (hb.role, hb.epoch) if hb else (None, 0)

    def wait_for(self, check, timeout: float = 3.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if check():
                return True
            time.sleep(0.02)
        return False

    def find(self, node: str, kind: str) -> list[dict]:
        with self.lock:
            return [e for e in self.events if e["node"] == node and e["type"] == kind]

    def close(self) -> None:
        self.stop.set()
        for t in self.threads:
            t.join(timeout=1)
        for s in (self.cmd, self.mon, self.evt):
            s.close()


def start_node(node: str) -> subprocess.Popen[bytes]:
    conf = ROOT / "target" / f"node-{node.lower()}.local.conf"
    return subprocess.Popen(
        [str(BIN / "health"), str(conf)],
        stderr=subprocess.DEVNULL,
        start_new_session=True,  # its own process group, so it can be frozen as a whole
    )


def test_boot_takeover_and_stale_primary(built: None) -> None:
    harness = Harness()
    nodes = {n: start_node(n) for n in NODES}
    try:
        # Boot: A primary at epoch 1, B standby; the drone holds altitude.
        assert harness.wait_for(
            lambda: harness.role("A") == (Role.PRIMARY, 1) and harness.role("B")[0] == Role.STANDBY
        ), (harness.role("A"), harness.role("B"))
        time.sleep(1.0)
        assert harness.plant.armed
        assert abs(harness.plant.altitude_m - 10.0) < 0.1

        # Freeze A: B takes over at epoch 2 (detected).
        os.killpg(nodes["A"].pid, signal.SIGSTOP)
        t0 = time.monotonic()
        assert harness.wait_for(lambda: harness.role("B") == (Role.PRIMARY, 2))
        takeover_s = time.monotonic() - t0
        takeovers = harness.find("B", "takeover")
        assert takeovers and takeovers[0]["kind"] == "detected"
        assert takeover_s < 0.5
        time.sleep(0.5)
        assert not harness.plant.crashed
        assert abs(harness.plant.altitude_m - 10.0) < 0.3

        # Resume A: it wakes up as a stale primary and stands down.
        os.killpg(nodes["A"].pid, signal.SIGCONT)
        assert harness.wait_for(lambda: harness.role("A")[0] == Role.STANDBY)
        assert harness.find("A", "stand_down")
        assert harness.plant.current_epoch == 2
        assert harness.role("B") == (Role.PRIMARY, 2)
    finally:
        for p in nodes.values():
            try:
                os.killpg(p.pid, signal.SIGCONT)
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            p.wait(timeout=5)
        harness.close()
