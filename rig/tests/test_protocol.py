"""Wire protocol tests. The golden bytes are shared with the C tests in node/tests/."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from rig.protocol import (
    APP_MAX,
    HEADER_SIZE,
    NO_ACCEPT_YET,
    PACKET_SIZES,
    Command,
    CommandResult,
    CommandResultCode,
    Health,
    Heartbeat,
    HeartbeatFlag,
    PacketType,
    ProtocolError,
    Role,
    Sender,
    Sensor,
    check,
    decode,
    decode_as,
)

VECTORS = Path(__file__).resolve().parents[2] / "node" / "tests" / "protocol_vectors.txt"


def load_vectors() -> dict[str, bytes]:
    vectors: dict[str, bytes] = {}
    for line in VECTORS.read_text().splitlines():
        if line and not line.startswith("#"):
            name, hex_bytes = line.split()
            vectors[name] = bytes.fromhex(hex_bytes)
    return vectors


GOLDEN = load_vectors()

# The same values the C tests encode (see the comments in protocol_vectors.txt).
EXPECTED = {
    "heartbeat": Heartbeat(
        sender=Sender.NODE_A,
        seq=7,
        epoch=3,
        t_mono_ns=0x0102030405060708,
        role=Role.PRIMARY,
        health=Health.OK,
        flags=HeartbeatFlag.OUTPUT_ENABLED,
        cycle=1234,
        missed_deadlines=5,
        restarts=2,
        echo_t_ns=0x1111111111111111,
        echo_rx_ns=0x2222222222222222,
    ),
    "sensor": Sensor(
        sender=Sender.RIG,
        seq=42,
        epoch=3,
        t_mono_ns=1000,
        plant_cycle=99,
        owner=Sender.NODE_A,
        crashed=False,
        last_accept_age_ms=17,
        app=struct.pack("<ii", 10000, -25),
    ),
    "command": Command(
        sender=Sender.NODE_B,
        seq=8,
        epoch=4,
        t_mono_ns=2000,
        cycle=500,
        for_plant_cycle=98,
        app=struct.pack("<I", 14715),
    ),
    "command_result": CommandResult(
        sender=Sender.RIG,
        seq=9,
        epoch=4,
        t_mono_ns=3000,
        result=CommandResultCode.REJECTED_STALE_EPOCH,
        owner=Sender.NODE_B,
        current_epoch=4,
        cmd_seq=77,
    ),
}


def test_sizes_match_the_spec() -> None:
    assert HEADER_SIZE == 24
    assert PACKET_SIZES == {
        PacketType.HEARTBEAT: 56,
        PacketType.SENSOR: 100,
        PacketType.COMMAND: 100,
        PacketType.COMMAND_RESULT: 36,
    }


def test_golden_file_has_every_packet_type() -> None:
    assert set(GOLDEN) == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_pack_matches_golden_bytes(name: str) -> None:
    assert EXPECTED[name].pack() == GOLDEN[name]


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_decode_golden_bytes(name: str) -> None:
    assert decode(GOLDEN[name]) == EXPECTED[name]


@pytest.mark.parametrize(
    "packet",
    [
        Heartbeat(
            sender=Sender.NODE_B,
            seq=2**32 - 1,
            epoch=0,
            t_mono_ns=2**64 - 1,
            role=Role.HALTED,
            health=Health.YIELD,
            flags=HeartbeatFlag.NO_STANDBY | HeartbeatFlag.PEER_LINK_LOST,
            cycle=0,
            missed_deadlines=2**32 - 1,
            restarts=2**16 - 1,
        ),
        Sensor(
            sender=Sender.RIG,
            seq=1,
            epoch=0,
            t_mono_ns=5,
            plant_cycle=0,
            owner=Sender.RIG,
            crashed=True,
            last_accept_age_ms=NO_ACCEPT_YET,
        ),
        Sensor(
            sender=Sender.RIG,
            seq=1,
            epoch=9,
            t_mono_ns=5,
            plant_cycle=7,
            owner=Sender.NODE_B,
            crashed=False,
            last_accept_age_ms=0,
            app=bytes(range(APP_MAX)),
        ),
        Command(sender=Sender.NODE_A, seq=3, epoch=1, t_mono_ns=9, cycle=1, for_plant_cycle=0),
        CommandResult(
            sender=Sender.RIG,
            seq=4,
            epoch=1,
            t_mono_ns=9,
            result=CommandResultCode.ACCEPTED,
            owner=Sender.NODE_A,
            current_epoch=1,
            cmd_seq=3,
        ),
    ],
)
def test_round_trip(packet: Heartbeat | Sensor | Command | CommandResult) -> None:
    data = packet.pack()
    assert len(data) == PACKET_SIZES[packet.TYPE]
    assert decode(data) == packet
    assert decode_as(data, type(packet)) == packet


def reason(data: bytes) -> str:
    with pytest.raises(ProtocolError) as info:
        decode(data)
    return info.value.reason


def patched(data: bytes, offset: int, value: int) -> bytes:
    b = bytearray(data)
    b[offset] = value
    return bytes(b)


def test_rejections_in_the_same_order_as_c() -> None:
    hb = GOLDEN["heartbeat"]
    assert check(hb) == PacketType.HEARTBEAT
    assert reason(hb[:10]) == "short"
    assert reason(hb[:-1]) == "size"
    assert reason(patched(hb, 0, ord("X"))) == "magic"
    assert reason(patched(hb, 2, 2)) == "version"
    assert reason(patched(hb, 3, 9)) == "type"


def test_typed_decode_rejects_another_type() -> None:
    with pytest.raises(ProtocolError) as info:
        decode_as(GOLDEN["command"], Sensor)
    assert info.value.reason == "type"


def test_unknown_field_values_are_rejected() -> None:
    assert reason(patched(GOLDEN["command"], 4, 3)) == "field"  # sender
    assert reason(patched(GOLDEN["heartbeat"], 24, 5)) == "field"  # role
    assert reason(patched(GOLDEN["heartbeat"], 25, 2)) == "field"  # health 2 is reserved
    assert reason(patched(GOLDEN["sensor"], 28, 3)) == "field"  # owner
    assert reason(patched(GOLDEN["sensor"], 29, 2)) == "field"  # crashed
    assert reason(patched(GOLDEN["command_result"], 24, 4)) == "field"  # result


def test_app_len_over_the_maximum_is_rejected() -> None:
    assert reason(patched(GOLDEN["command"], 32, APP_MAX + 1)) == "app_len"
    assert reason(patched(GOLDEN["sensor"], 30, APP_MAX + 1)) == "app_len"


def test_packing_an_oversized_app_payload_fails() -> None:
    with pytest.raises(ValueError):
        Command(
            sender=Sender.NODE_A,
            seq=0,
            epoch=1,
            t_mono_ns=0,
            cycle=0,
            for_plant_cycle=0,
            app=bytes(APP_MAX + 1),
        ).pack()
