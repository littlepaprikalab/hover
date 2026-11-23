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


@dataclass(frozen=True)
class RigConfig:
    """Addresses and rig-side settings. QEMU defaults from docs/03; ``local()`` for Linux mode."""

    rig_addr: str = "10.10.0.1"
    node_addrs: tuple[tuple[str, str], ...] = (("A", "10.10.0.11"), ("B", "10.10.0.12"))
    port_heartbeat: int = 47001
    port_plant_in: int = 47002
    port_command: int = 47003
    port_fault: int = 47004
    port_monitor: int = 47005
    port_events: int = 47006
    # A node counts as alive while its last heartbeat copy is younger than this.
    hb_fresh_ms: int = 100
    fault_reply_timeout_ms: int = 500
    # How often the runner re-evaluates time-based checks.
    poll_ms: int = 5
    # Suite reset: how long the nodes may take to come back, and to boot after soft_reset.
    reset_timeout_s: float = 10.0
    # Suite reset: how long to wait for a silent node's heartbeats before resetting it anyway
    # (a node whose redundancy process was given up sends none; docs/04).
    reset_silent_wait_s: float = 2.0
    # A run that stops on a failure leaves the drone flying (docs/04): keep recording this long
    # after the verdict, so the run record shows what the nodes did next.
    record_after_failure_s: float = 5.0
    # Local mode only: heartbeat relay addresses (docs/06), one per destination node.
    relay_addrs: tuple[tuple[str, str], ...] = ()
    # Dashboard server (docs/05). Loopback by default: reach it through an SSH tunnel, or pass
    # --bind 0.0.0.0. The dashboard can inject faults, so do not expose it to the internet.
    http_bind: str = "127.0.0.1"
    http_port: int = 8080
    # How often the server sends snapshot and altitude messages (docs/03: 10 times a second).
    snapshot_ms: int = 100
    # How much the server remembers, to build cycle records and sentences when a step ends.
    history_s: float = 40.0
    # A step's sentence and cycle record are written at least this long after its t0, so a
    # step that failed early (a tight limit) still shows the handover that came after.
    story_after_ms: int = 1000
    # Events sent to a browser that connects mid-run, so its event log is not empty.
    replay_events: int = 200

    @classmethod
    def local(cls) -> RigConfig:
        return cls(
            rig_addr="127.0.0.1",
            node_addrs=(("A", "127.0.0.11"), ("B", "127.0.0.12")),
            relay_addrs=(("A", "127.0.0.111"), ("B", "127.0.0.112")),
        )

    @property
    def nodes(self) -> dict[str, str]:
        return dict(self.node_addrs)

    @property
    def relays(self) -> dict[str, str]:
        return dict(self.relay_addrs)
