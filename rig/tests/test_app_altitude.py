"""Altitude app payloads (docs/03): sizes, round trips, limits."""

from __future__ import annotations

import pytest

from rig import app_altitude


def test_input_round_trip_in_millimetres() -> None:
    data = app_altitude.encode_input(10.0, -0.025)
    assert len(data) == app_altitude.INPUT_SIZE == 8
    assert app_altitude.decode_input(data) == (10.0, -0.025)


def test_input_rounds_to_the_nearest_millimetre() -> None:
    altitude, vspeed = app_altitude.decode_input(app_altitude.encode_input(9.99949, 0.0006))
    assert altitude == pytest.approx(9.999)
    assert vspeed == pytest.approx(0.001)


def test_output_round_trip_in_millinewtons() -> None:
    data = app_altitude.encode_output(14.715)
    assert len(data) == app_altitude.OUTPUT_SIZE == 4
    assert app_altitude.decode_output(data) == pytest.approx(14.715)


def test_negative_thrust_encodes_as_zero() -> None:
    assert app_altitude.decode_output(app_altitude.encode_output(-3.0)) == 0.0


@pytest.mark.parametrize("payload", [b"", b"\x00" * 3, b"\x00" * 9])
def test_wrong_sizes_are_rejected(payload: bytes) -> None:
    with pytest.raises(ValueError):
        app_altitude.decode_input(payload)
    with pytest.raises(ValueError):
        app_altitude.decode_output(payload)
