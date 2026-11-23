"""Plant simulator: hover, command hold and failsafe, crash, arbitration, sensor packets."""

from __future__ import annotations

import pytest

from rig import app_altitude
from rig.config import PlantConfig, TimingConfig
from rig.plant import Plant
from rig.protocol import NO_ACCEPT_YET, Command, CommandResultCode, Sender

MS = 1_000_000
A, B = Sender.NODE_A, Sender.NODE_B
QUIET = PlantConfig(gust_max_n=0.0, sensor_noise_m=0.0, sensor_noise_m_s=0.0)
HOVER_N = QUIET.hover_thrust_n


def command(sender: Sender, epoch: int, thrust_n: float = HOVER_N, seq: int = 0) -> Command:
    return Command(
        sender=sender,
        seq=seq,
        epoch=epoch,
        t_mono_ns=0,
        cycle=seq,
        for_plant_cycle=0,
        app=app_altitude.encode_output(thrust_n),
    )


def fly(plant: Plant, start_ms: int, end_ms: int, sender: Sender = A, epoch: int = 1) -> None:
    """Send the hover command every cycle from start_ms up to (not including) end_ms."""
    cycle = plant.timing.cycle_ms
    for t in range(start_ms, end_ms, cycle):
        plant.on_command(command(sender, epoch, seq=t // cycle), t * MS)


def test_holds_position_until_the_first_command() -> None:
    plant = Plant(QUIET)
    plant.advance(2000 * MS)
    assert not plant.armed
    assert plant.altitude_m == 10.0
    assert plant.vspeed_m_s == 0.0


def test_hover_thrust_every_cycle_holds_altitude_for_a_minute() -> None:
    plant = Plant(QUIET)
    fly(plant, 0, 60_000)
    plant.advance(60_000 * MS)
    assert plant.armed
    assert plant.altitude_m == pytest.approx(10.0, abs=0.001)


def test_command_is_held_for_plant_hold_ms_then_thrust_drops_to_zero() -> None:
    plant = Plant(QUIET)
    plant.on_command(command(A, 1), 0)
    hold = TimingConfig().plant_hold_ms
    assert plant.thrust_at(hold * MS) == pytest.approx(HOVER_N)
    assert plant.thrust_at((hold + 1) * MS) == 0.0


def test_a_command_gap_costs_altitude() -> None:
    plant = Plant(QUIET)
    plant.on_command(command(A, 1), 0)
    plant.advance(25 * MS)
    assert plant.altitude_m == pytest.approx(10.0, abs=1e-6)
    plant.advance(100 * MS)
    # About 75 ms of free fall: 0.5 * 9.81 * 0.075^2 = 0.0276 m, a little less with drag.
    assert 10.0 - plant.altitude_m == pytest.approx(0.0276, abs=0.002)


def test_without_commands_the_drone_falls_and_crashes() -> None:
    plant = Plant(QUIET)
    plant.on_command(command(A, 1), 0)
    crash_ms = None
    for t in range(0, 3000, 10):
        plant.advance(t * MS)
        if plant.crashed:
            crash_ms = t
            break
    # 25 ms of hold, then the fall from 10 m: 1.43 s in a vacuum, about 1.55 s with drag.
    assert crash_ms is not None and 1450 <= crash_ms <= 1700
    assert plant.altitude_m == 0.0
    result = plant.on_command(command(A, 1), (crash_ms + 10) * MS)
    assert result.result == CommandResultCode.REJECTED_CRASHED
    plant.advance((crash_ms + 500) * MS)
    assert plant.altitude_m == 0.0


def test_stale_primary_is_rejected_and_does_not_move_the_drone() -> None:
    plant = Plant(QUIET)
    plant.on_command(command(A, 1, seq=1), 0)
    plant.on_command(command(B, 2, seq=1), 20 * MS)
    result = plant.on_command(command(A, 1, thrust_n=30.0, seq=2), 30 * MS)
    assert result.result == CommandResultCode.REJECTED_STALE_EPOCH
    assert (result.current_epoch, result.owner, result.cmd_seq) == (2, B, 2)
    assert plant.thrust_at(30 * MS) == pytest.approx(HOVER_N)


def test_command_result_reports_the_arbiter_state() -> None:
    plant = Plant(QUIET)
    first = plant.on_command(command(A, 1, seq=5), 0)
    second = plant.on_command(command(B, 1, seq=6), 1 * MS)
    assert first.result == CommandResultCode.ACCEPTED
    assert (first.owner, first.current_epoch, first.cmd_seq, first.epoch) == (A, 1, 5, 1)
    assert second.result == CommandResultCode.REJECTED_NOT_OWNER
    assert second.seq == first.seq + 1


def test_thrust_is_clamped_to_the_motor_limit() -> None:
    plant = Plant(QUIET)
    plant.on_command(command(A, 1, thrust_n=50.0), 0)
    assert plant.thrust_at(0) == QUIET.thrust_max_n


def test_malformed_app_payload_is_counted_and_not_applied() -> None:
    plant = Plant(QUIET)
    bad = Command(sender=A, seq=0, epoch=1, t_mono_ns=0, cycle=0, for_plant_cycle=0, app=b"")
    result = plant.on_command(bad, 0)
    assert result.result == CommandResultCode.ACCEPTED
    assert plant.bad_app_payloads == 1
    assert not plant.armed


def test_sensor_before_any_command() -> None:
    sensor = Plant(QUIET).sensor(0)
    assert sensor.last_accept_age_ms == NO_ACCEPT_YET
    assert (sensor.owner, sensor.epoch, sensor.crashed) == (Sender.RIG, 0, False)
    assert app_altitude.decode_input(sensor.app) == (10.0, 0.0)


def test_sensor_carries_owner_epoch_and_last_accept_age() -> None:
    plant = Plant(QUIET)
    plant.sensor(0)
    plant.on_command(command(A, 1), 3 * MS)
    sensor = plant.sensor(20 * MS)
    assert (sensor.owner, sensor.epoch) == (A, 1)
    assert sensor.last_accept_age_ms == 17
    assert (sensor.seq, sensor.plant_cycle) == (1, 1)


def test_sensor_noise_stays_within_its_bound() -> None:
    plant = Plant(PlantConfig(gust_max_n=0.0))
    for t in range(0, 2000, 20):
        altitude, _ = app_altitude.decode_input(plant.sensor(t * MS).app)
        assert abs(altitude - 10.0) <= PlantConfig().sensor_noise_m + 0.0005


def test_same_seed_same_flight_different_seed_different_flight() -> None:
    def flight(seed: int) -> float:
        plant = Plant(PlantConfig(seed=seed))
        fly(plant, 0, 5000)
        plant.advance(5000 * MS)
        return plant.altitude_m

    assert flight(7) == flight(7)
    assert flight(7) != flight(8)


def test_reset_restores_the_start_state() -> None:
    plant = Plant(QUIET)
    plant.on_command(command(A, 1), 0)
    plant.advance(3000 * MS)
    assert plant.crashed
    plant.reset(3000 * MS)
    assert (plant.altitude_m, plant.crashed, plant.armed) == (10.0, False, False)
    assert (plant.current_epoch, plant.owner) == (0, Sender.RIG)
    assert plant.sensor(3000 * MS).seq == 0


def test_time_never_goes_backwards() -> None:
    plant = Plant(QUIET)
    plant.on_command(command(A, 1), 0)
    plant.advance(100 * MS)
    altitude = plant.altitude_m
    plant.advance(50 * MS)
    assert plant.altitude_m == altitude
