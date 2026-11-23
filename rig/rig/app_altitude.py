"""Application payloads of the reference drone app (altitude hold).

The kit carries these as opaque bytes (docs/02, "Application interface"); only the drone's
control app on the nodes and this rig interpret them. Layout from docs/03:

- input (plant to node, 8 bytes): altitude_mm i32, vspeed_mm_s i32
- output (node to plant, 4 bytes): thrust_mN u32, 0 to 30000
"""

from __future__ import annotations

import struct

INPUT_FORMAT = "<ii"
OUTPUT_FORMAT = "<I"
INPUT_SIZE = struct.calcsize(INPUT_FORMAT)
OUTPUT_SIZE = struct.calcsize(OUTPUT_FORMAT)

_I32_MIN, _I32_MAX = -(2**31), 2**31 - 1


def _clamp_i32(value: int) -> int:
    return max(_I32_MIN, min(_I32_MAX, value))


def encode_input(altitude_m: float, vspeed_m_s: float) -> bytes:
    return struct.pack(
        INPUT_FORMAT,
        _clamp_i32(round(altitude_m * 1000)),
        _clamp_i32(round(vspeed_m_s * 1000)),
    )


def decode_input(app: bytes) -> tuple[float, float]:
    """Returns (altitude_m, vspeed_m_s)."""
    if len(app) != INPUT_SIZE:
        raise ValueError(f"altitude input must be {INPUT_SIZE} bytes, got {len(app)}")
    altitude_mm, vspeed_mm_s = struct.unpack(INPUT_FORMAT, app)
    return altitude_mm / 1000, vspeed_mm_s / 1000


def encode_output(thrust_n: float) -> bytes:
    return struct.pack(OUTPUT_FORMAT, max(0, min(2**32 - 1, round(thrust_n * 1000))))


def decode_output(app: bytes) -> float:
    """Returns thrust in newtons (not clamped; the plant clamps to its limits)."""
    if len(app) != OUTPUT_SIZE:
        raise ValueError(f"altitude output must be {OUTPUT_SIZE} bytes, got {len(app)}")
    (thrust_mn,) = struct.unpack(OUTPUT_FORMAT, app)
    return thrust_mn / 1000
