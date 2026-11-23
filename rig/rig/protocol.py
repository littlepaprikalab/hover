"""hover wire protocol: the binary packets exchanged between nodes and the rig.

Byte-for-byte spec: docs/03-interfaces.md. C twin: node/common/protocol.h.
Every packet is little-endian and fixed size. ``pack()`` builds the bytes; ``decode()``
validates and parses them, raising ``ProtocolError`` with the same reasons, in the same
order, as the C decoders: short, magic, version, type, size, field, app_len.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from enum import IntEnum, IntFlag
from typing import ClassVar, TypeVar

MAGIC = b"FO"
VERSION = 1
APP_MAX = 64
NO_ACCEPT_YET = 0xFFFF_FFFF
"""Value of ``last_accept_age_ms`` before the plant has accepted any command."""

# Default ports (docs/03); real values come from config.
PORT_HEARTBEAT = 47001
PORT_PLANT_IN = 47002
PORT_COMMAND = 47003
PORT_FAULT = 47004
PORT_MONITOR = 47005
PORT_EVENTS = 47006

HEADER_FORMAT = "<2sBBBBHIIQ"
HEADER_SIZE = struct.calcsize(HEADER_FORMAT)


class PacketType(IntEnum):
    HEARTBEAT = 1
    SENSOR = 2
    COMMAND = 3
    COMMAND_RESULT = 4


class Sender(IntEnum):
    """Who sent a packet. Also used for the plant's ``owner`` field, where RIG means none."""

    RIG = 0
    NODE_A = 1
    NODE_B = 2


class Role(IntEnum):
    BOOT = 0
    STANDBY = 1
    PRIMARY = 2
    YIELDING = 3
    HALTED = 4


class Health(IntEnum):
    OK = 0
    DEGRADED = 1
    # 2 is reserved and unused
    YIELD = 3


class HeartbeatFlag(IntFlag):
    NONE = 0
    NO_STANDBY = 1 << 0
    PEER_LINK_LOST = 1 << 1
    OUTPUT_ENABLED = 1 << 2


class CommandResultCode(IntEnum):
    ACCEPTED = 0
    REJECTED_STALE_EPOCH = 1
    REJECTED_NOT_OWNER = 2
    REJECTED_CRASHED = 3


class ProtocolError(ValueError):
    """A received buffer is not a valid packet. ``reason`` matches the C ``fo_check_name``."""

    def __init__(self, reason: str, detail: str = "") -> None:
        self.reason = reason
        super().__init__(f"{reason}: {detail}" if detail else reason)


E = TypeVar("E", bound=IntEnum)


def _enum(kind: type[E], value: int, name: str) -> E:
    try:
        return kind(value)
    except ValueError:
        raise ProtocolError("field", f"{name}={value}") from None


def _pack_header(kind: PacketType, sender: Sender, seq: int, epoch: int, t_mono_ns: int) -> bytes:
    return struct.pack(HEADER_FORMAT, MAGIC, VERSION, kind, sender, 0, 0, seq, epoch, t_mono_ns)


def _app_bytes(app: bytes) -> bytes:
    if len(app) > APP_MAX:
        raise ValueError(f"app payload is {len(app)} bytes; the maximum is {APP_MAX}")
    return app.ljust(APP_MAX, b"\0")


@dataclass(frozen=True)
class Heartbeat:
    """Sent by a node every cycle to its peer and to the rig."""

    TYPE: ClassVar[PacketType] = PacketType.HEARTBEAT
    PAYLOAD_FORMAT: ClassVar[str] = "<BBBBIIHHQQ"

    sender: Sender
    seq: int
    epoch: int
    t_mono_ns: int
    role: Role
    health: Health
    flags: HeartbeatFlag
    cycle: int
    missed_deadlines: int
    restarts: int
    echo_t_ns: int = 0
    echo_rx_ns: int = 0

    def pack(self) -> bytes:
        payload = struct.pack(
            self.PAYLOAD_FORMAT,
            self.role,
            self.health,
            self.flags,
            0,
            self.cycle,
            self.missed_deadlines,
            self.restarts,
            0,
            self.echo_t_ns,
            self.echo_rx_ns,
        )
        return _pack_header(self.TYPE, self.sender, self.seq, self.epoch, self.t_mono_ns) + payload

    @classmethod
    def _unpack(cls, sender: Sender, seq: int, epoch: int, t: int, payload: bytes) -> Heartbeat:
        role, health, flags, _r0, cycle, missed, restarts, _r1, echo_t, echo_rx = struct.unpack(
            cls.PAYLOAD_FORMAT, payload
        )
        return cls(
            sender=sender,
            seq=seq,
            epoch=epoch,
            t_mono_ns=t,
            role=_enum(Role, role, "role"),
            health=_enum(Health, health, "health"),
            flags=HeartbeatFlag(flags),
            cycle=cycle,
            missed_deadlines=missed,
            restarts=restarts,
            echo_t_ns=echo_t,
            echo_rx_ns=echo_rx,
        )


@dataclass(frozen=True)
class Sensor:
    """Sent by the plant every cycle to both nodes. ``epoch`` is the plant's current epoch."""

    TYPE: ClassVar[PacketType] = PacketType.SENSOR
    PAYLOAD_FORMAT: ClassVar[str] = "<IBBHI64s"

    sender: Sender
    seq: int
    epoch: int
    t_mono_ns: int
    plant_cycle: int
    owner: Sender
    crashed: bool
    last_accept_age_ms: int
    app: bytes = b""

    def pack(self) -> bytes:
        payload = struct.pack(
            self.PAYLOAD_FORMAT,
            self.plant_cycle,
            self.owner,
            int(self.crashed),
            len(self.app),
            self.last_accept_age_ms,
            _app_bytes(self.app),
        )
        return _pack_header(self.TYPE, self.sender, self.seq, self.epoch, self.t_mono_ns) + payload

    @classmethod
    def _unpack(cls, sender: Sender, seq: int, epoch: int, t: int, payload: bytes) -> Sensor:
        plant_cycle, owner, crashed, app_len, age, app = struct.unpack(cls.PAYLOAD_FORMAT, payload)
        owner_e = _enum(Sender, owner, "owner")
        if crashed > 1:
            raise ProtocolError("field", f"crashed={crashed}")
        if app_len > APP_MAX:
            raise ProtocolError("app_len", str(app_len))
        return cls(
            sender=sender,
            seq=seq,
            epoch=epoch,
            t_mono_ns=t,
            plant_cycle=plant_cycle,
            owner=owner_e,
            crashed=bool(crashed),
            last_accept_age_ms=age,
            app=app[:app_len],
        )


@dataclass(frozen=True)
class Command:
    """Sent by a node's I/O gateway to the plant while its output is enabled."""

    TYPE: ClassVar[PacketType] = PacketType.COMMAND
    PAYLOAD_FORMAT: ClassVar[str] = "<IIHH64s"

    sender: Sender
    seq: int
    epoch: int
    t_mono_ns: int
    cycle: int
    for_plant_cycle: int
    app: bytes = b""

    def pack(self) -> bytes:
        payload = struct.pack(
            self.PAYLOAD_FORMAT,
            self.cycle,
            self.for_plant_cycle,
            len(self.app),
            0,
            _app_bytes(self.app),
        )
        return _pack_header(self.TYPE, self.sender, self.seq, self.epoch, self.t_mono_ns) + payload

    @classmethod
    def _unpack(cls, sender: Sender, seq: int, epoch: int, t: int, payload: bytes) -> Command:
        cycle, for_plant_cycle, app_len, _r, app = struct.unpack(cls.PAYLOAD_FORMAT, payload)
        if app_len > APP_MAX:
            raise ProtocolError("app_len", str(app_len))
        return cls(
            sender=sender,
            seq=seq,
            epoch=epoch,
            t_mono_ns=t,
            cycle=cycle,
            for_plant_cycle=for_plant_cycle,
            app=app[:app_len],
        )


@dataclass(frozen=True)
class CommandResult:
    """Sent by the plant to the sender of every command. ``epoch`` is the plant's epoch."""

    TYPE: ClassVar[PacketType] = PacketType.COMMAND_RESULT
    PAYLOAD_FORMAT: ClassVar[str] = "<BBHII"

    sender: Sender
    seq: int
    epoch: int
    t_mono_ns: int
    result: CommandResultCode
    owner: Sender
    current_epoch: int
    cmd_seq: int

    def pack(self) -> bytes:
        payload = struct.pack(
            self.PAYLOAD_FORMAT, self.result, self.owner, 0, self.current_epoch, self.cmd_seq
        )
        return _pack_header(self.TYPE, self.sender, self.seq, self.epoch, self.t_mono_ns) + payload

    @classmethod
    def _unpack(cls, sender: Sender, seq: int, epoch: int, t: int, payload: bytes) -> CommandResult:
        result, owner, _r, current_epoch, cmd_seq = struct.unpack(cls.PAYLOAD_FORMAT, payload)
        return cls(
            sender=sender,
            seq=seq,
            epoch=epoch,
            t_mono_ns=t,
            result=_enum(CommandResultCode, result, "result"),
            owner=_enum(Sender, owner, "owner"),
            current_epoch=current_epoch,
            cmd_seq=cmd_seq,
        )


Packet = Heartbeat | Sensor | Command | CommandResult
P = TypeVar("P", Heartbeat, Sensor, Command, CommandResult)

_CLASSES: dict[int, type[Heartbeat] | type[Sensor] | type[Command] | type[CommandResult]] = {
    cls.TYPE: cls for cls in (Heartbeat, Sensor, Command, CommandResult)
}
PACKET_SIZES: dict[PacketType, int] = {
    PacketType(t): HEADER_SIZE + struct.calcsize(cls.PAYLOAD_FORMAT) for t, cls in _CLASSES.items()
}


def check(data: bytes) -> PacketType:
    """Validate header and length; return the packet type. Mirrors ``fo_check_packet``."""
    if len(data) < HEADER_SIZE:
        raise ProtocolError("short", f"{len(data)} bytes")
    magic, version, kind = struct.unpack_from("<2sBB", data)
    if magic != MAGIC:
        raise ProtocolError("magic", repr(magic))
    if version != VERSION:
        raise ProtocolError("version", str(version))
    if kind not in _CLASSES:
        raise ProtocolError("type", str(kind))
    packet_type = PacketType(kind)
    if len(data) != PACKET_SIZES[packet_type]:
        raise ProtocolError("size", f"{len(data)} bytes for {packet_type.name}")
    return packet_type


def decode(data: bytes) -> Packet:
    """Validate and parse any packet."""
    packet_type = check(data)
    _m, _v, _k, sender, _f, _r, seq, epoch, t = struct.unpack_from(HEADER_FORMAT, data)
    sender_e = _enum(Sender, sender, "sender")
    return _CLASSES[packet_type]._unpack(sender_e, seq, epoch, t, data[HEADER_SIZE:])


def decode_as(data: bytes, cls: type[P]) -> P:
    """Validate and parse a packet that must be of type ``cls``."""
    packet_type = check(data)
    if packet_type != cls.TYPE:
        raise ProtocolError("type", f"expected {cls.TYPE.name}, got {packet_type.name}")
    packet = decode(data)
    assert isinstance(packet, cls)
    return packet
