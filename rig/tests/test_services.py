"""The rig's UDP services on loopback, without nodes."""

from __future__ import annotations

import asyncio
import socket

from rig.config import RigConfig
from rig.services import NO_REPLY, FaultClient


def _unused_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_a_fault_nobody_answers_times_out_and_is_forgotten() -> None:
    rig = RigConfig(
        rig_addr="127.0.0.1",
        node_addrs=(("A", "127.0.0.1"),),
        port_fault=_unused_udp_port(),
        fault_reply_timeout_ms=30,
    )

    async def go() -> tuple[str | None, int]:
        client = FaultClient(rig)
        await client.start()
        try:
            err = await client.wait(client.send("A", "clear"))
            return err, len(client._pending)
        finally:
            client.close()

    err, pending = asyncio.run(go())
    assert err == NO_REPLY
    assert pending == 0  # a reply that never comes is not waited for forever
