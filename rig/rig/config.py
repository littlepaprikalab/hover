"""Configuration values for the rig.

Defaults come from docs/02-architecture.md ("Timing parameters" and "Plant and arbiter").
Every timing number is a config value, never a literal elsewhere in the code.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TimingConfig:
    """The timing parameters table from docs/02. Shared with the nodes' config files."""

    cycle_ms: int = 20
    control_deadline_ms: int = 15
    hang_cycles: int = 3
    restart_budget_ms: int = 150
    max_restarts: int = 2
    restart_window_ms: int = 2000
    health_fresh_ms: int = 40
    takeover_misses: int = 3
    witness_quiet_ms: int = 40
    boot_listen_ms: int = 200
    plant_hold_ms: int = 25
    takeover_limit_ms: int = 100
    altitude_band_m: float = 0.5


@dataclass(frozen=True)
class PlantConfig:
    """The simulated drone: one vertical axis (docs/02, "Plant and arbiter")."""

    mass_kg: float = 1.5
    gravity_m_s2: float = 9.81
    drag_n_s_per_m: float = 0.5
    thrust_max_n: float = 30.0
    step_ms: float = 1.0
    target_altitude_m: float = 10.0
    start_altitude_m: float = 10.0
    gust_max_n: float = 0.3
    gust_period_ms: float = 200.0
    sensor_noise_m: float = 0.005
    sensor_noise_m_s: float = 0.005
    seed: int = 1

    @property
    def hover_thrust_n(self) -> float:
        return self.mass_kg * self.gravity_m_s2
