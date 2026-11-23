"""Host-side faults (docs/03): freeze and resume a node, cut and restore the link between them.

Two backends behind one interface. ``LocalHost`` runs both nodes as Linux process groups and
cuts the link in the heartbeat relay. ``QemuHost`` signals the QEMU processes and cuts the link
on the host bridge. The runner never needs to know which one it has.
"""

from __future__ import annotations

import asyncio
import os
import signal
import subprocess
from pathlib import Path
from typing import Protocol

from rig.services import HeartbeatRelay

ROOT = Path(__file__).resolve().parents[2]
# The root-owned copy of scripts/fo-link.sh that sudoers allows (scripts/install_fo_link.sh).
INSTALLED_LINK_SCRIPT = Path("/usr/local/sbin/fo-link")


class Host(Protocol):
    async def freeze(self, node: str) -> str | None: ...
    async def resume(self, node: str) -> str | None: ...
    async def cut_link(self) -> str | None: ...
    async def restore_link(self) -> str | None: ...


def build_local_nodes() -> str | None:
    """Build the node processes with the Linux glue. Returns an error message on failure."""
    result = subprocess.run(
        ["make", "-s", "-C", str(ROOT / "node"), "HOST=linux"], capture_output=True, text=True
    )
    if result.returncode != 0:
        return result.stderr[-2000:] or "make failed"
    return None


class LocalNodes:
    """Node A and Node B as local process groups: ``health`` and everything it spawns."""

    def __init__(self, bin_dir: Path | None = None, conf_dir: Path | None = None) -> None:
        self.bin_dir = bin_dir or ROOT / "node" / "build" / "linux" / "bin"
        self.conf_dir = conf_dir or ROOT / "target"
        self.procs: dict[str, subprocess.Popen[bytes]] = {}
        self.log_dir: Path | None = None

    def start(self, node: str) -> None:
        conf = self.conf_dir / f"node-{node.lower()}.local.conf"
        log = (self.log_dir / f"node-{node}.stderr.log").open("ab") if self.log_dir else None
        self.procs[node] = subprocess.Popen(
            [str(self.bin_dir / "health"), str(conf)],
            stdout=subprocess.DEVNULL,
            stderr=log or subprocess.DEVNULL,
            start_new_session=True,  # its own process group, so the node freezes as a whole
        )
        if log:
            log.close()

    def signal(self, node: str, sig: int) -> str | None:
        proc = self.procs.get(node)
        if proc is None or proc.poll() is not None:
            return f"node {node} is not running"
        try:
            os.killpg(proc.pid, sig)
        except ProcessLookupError:
            return f"node {node} is not running"
        return None

    def stop_all(self) -> None:
        for proc in self.procs.values():
            for sig in (signal.SIGCONT, signal.SIGKILL):
                try:
                    os.killpg(proc.pid, sig)
                except ProcessLookupError:
                    pass
            proc.wait(timeout=5)
        self.procs.clear()


class LocalHost:
    def __init__(self, nodes: LocalNodes, relay: HeartbeatRelay) -> None:
        self.nodes, self.relay = nodes, relay

    async def freeze(self, node: str) -> str | None:
        return self.nodes.signal(node, signal.SIGSTOP)

    async def resume(self, node: str) -> str | None:
        return self.nodes.signal(node, signal.SIGCONT)

    async def cut_link(self) -> str | None:
        self.relay.cut = True
        return None

    async def restore_link(self) -> str | None:
        self.relay.cut = False
        return None


class QemuHost:
    """Nodes on QEMU (docs/06). The start script writes each QEMU PID to ``~/nodes/<a|b>/qemu.pid``;
    the link is cut by ``fo-link`` through a narrow sudoers rule: the root-owned copy in
    ``/usr/local/sbin`` when it is installed, otherwise ``scripts/fo-link.sh`` (which then needs
    wider sudo rights).
    """

    def __init__(self, nodes_dir: Path | None = None, link_script: Path | None = None) -> None:
        self.nodes_dir = nodes_dir or Path.home() / "nodes"
        if link_script is None:
            installed = INSTALLED_LINK_SCRIPT
            link_script = installed if installed.exists() else ROOT / "scripts" / "fo-link.sh"
        self.link_script = link_script

    def _pid(self, node: str) -> int | str:
        path = self.nodes_dir / node.lower() / "qemu.pid"
        try:
            return int(path.read_text().split()[0])
        except (OSError, ValueError, IndexError):
            return f"cannot read {path}"

    def _signal(self, node: str, sig: int) -> str | None:
        pid = self._pid(node)
        if isinstance(pid, str):
            return pid
        try:
            os.kill(pid, sig)
        except ProcessLookupError:
            return f"QEMU for node {node} (pid {pid}) is not running"
        return None

    async def freeze(self, node: str) -> str | None:
        return self._signal(node, signal.SIGSTOP)

    async def resume(self, node: str) -> str | None:
        return self._signal(node, signal.SIGCONT)

    async def _link(self, action: str) -> str | None:
        proc = await asyncio.create_subprocess_exec(
            "sudo",
            "-n",
            str(self.link_script),
            action,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        _, err = await proc.communicate()
        if proc.returncode == 0:
            return None
        return f"{self.link_script} {action}: {err.decode().strip()}"

    async def cut_link(self) -> str | None:
        return await self._link("cut")

    async def restore_link(self) -> str | None:
        return await self._link("restore")
