"""The simulated drone (the "plant"): one vertical axis, plus the epoch arbiter.

Spec: docs/02-architecture.md, "Plant and arbiter". Pure logic: time comes in as monotonic
nanoseconds from the caller, so tests run instantly and exactly. Networking wraps this later.

- Physics integrates in fixed steps (1 ms by default): thrust, gravity, linear drag, gusts.
- An accepted command is applied for ``plant_hold_ms`` after it arrives; then thrust drops to
  0 (motors idle) until the next accepted command. Command gaps therefore cost altitude.
- After a reset the drone holds position until the first command is accepted, like a vehicle
  held on a stand, so the nodes' boot time does not cost altitude.
- Reaching the ground while moving down marks the drone crashed; it stays down until reset.
"""

from __future__ import annotations

import random

from rig import app_altitude
from rig.arbiter import Arbiter
from rig.config import PlantConfig, TimingConfig
from rig.protocol import NO_ACCEPT_YET, Command, CommandResult, CommandResultCode, Sender, Sensor

_NS_PER_MS = 1_000_000


class Plant:
    def __init__(
        self,
        config: PlantConfig | None = None,
        timing: TimingConfig | None = None,
        start_ns: int = 0,
    ) -> None:
        self.config = config or PlantConfig()
        self.timing = timing or TimingConfig()
        self.arbiter = Arbiter()
        self._step_ns = round(self.config.step_ms * _NS_PER_MS)
        self._hold_ns = self.timing.plant_hold_ms * _NS_PER_MS
        self._gust_period_ns = round(self.config.gust_period_ms * _NS_PER_MS)
        self.reset(start_ns)

    def reset(self, now_ns: int) -> None:
        """Back to the start: hovering at the start altitude, unarmed, epoch 0, no owner."""
        cfg = self.config
        self.altitude_m = cfg.start_altitude_m
        self.vspeed_m_s = 0.0
        self.crashed = False
        self.armed = False
        self.gust_n = 0.0
        self.bad_app_payloads = 0
        self.arbiter.reset()
        self._commanded_thrust_n = 0.0
        self._last_accept_ns: int | None = None
        self._t_ns = now_ns
        self._next_gust_ns = now_ns
        self._sensor_seq = 0
        self._result_seq = 0
        self._gust_rng = random.Random(cfg.seed)
        self._noise_rng = random.Random(cfg.seed + 1)

    # ----- physics -----------------------------------------------------------------------

    def thrust_at(self, t_ns: int) -> float:
        """Thrust actually applied at time t: the last accepted command while it is fresh."""
        if self.crashed or self._last_accept_ns is None:
            return 0.0
        if t_ns - self._last_accept_ns <= self._hold_ns:
            return self._commanded_thrust_n
        return 0.0

    def advance(self, now_ns: int) -> None:
        """Integrate whole steps up to now_ns. Time never goes backwards."""
        cfg = self.config
        dt = self._step_ns / 1e9
        while self._t_ns + self._step_ns <= now_ns:
            self._t_ns += self._step_ns
            if not self.armed or self.crashed:
                continue
            if self._t_ns >= self._next_gust_ns:
                self.gust_n = self._gust_rng.uniform(-cfg.gust_max_n, cfg.gust_max_n)
                self._next_gust_ns += self._gust_period_ns
            force = (
                self.thrust_at(self._t_ns)
                - cfg.mass_kg * cfg.gravity_m_s2
                - cfg.drag_n_s_per_m * self.vspeed_m_s
                + self.gust_n
            )
            self.vspeed_m_s += force / cfg.mass_kg * dt
            self.altitude_m += self.vspeed_m_s * dt
            if self.altitude_m <= 0.0:
                self.altitude_m = 0.0
                if self.vspeed_m_s < 0.0:
                    self.crashed = True
                self.vspeed_m_s = 0.0

    # ----- packets -----------------------------------------------------------------------

    @property
    def current_epoch(self) -> int:
        return self.arbiter.current_epoch

    @property
    def owner(self) -> Sender:
        return self.arbiter.owner

    def last_accept_age_ms(self, now_ns: int) -> int:
        if self._last_accept_ns is None:
            return NO_ACCEPT_YET
        return min((now_ns - self._last_accept_ns) // _NS_PER_MS, NO_ACCEPT_YET - 1)

    def on_command(self, command: Command, now_ns: int) -> CommandResult:
        """Arbitrate a command received at now_ns and apply it if accepted."""
        self.advance(now_ns)
        result = self.arbiter.decide(command.sender, command.epoch, self.crashed)
        if result == CommandResultCode.ACCEPTED:
            try:
                thrust_n = app_altitude.decode_output(command.app)
            except ValueError:
                # A malformed payload from a node is a bug there; count it, keep last thrust.
                self.bad_app_payloads += 1
            else:
                self._commanded_thrust_n = min(max(thrust_n, 0.0), self.config.thrust_max_n)
                self._last_accept_ns = now_ns
                self.armed = True
        packet = CommandResult(
            sender=Sender.RIG,
            seq=self._result_seq,
            epoch=self.current_epoch,
            t_mono_ns=now_ns,
            result=result,
            owner=self.owner,
            current_epoch=self.current_epoch,
            cmd_seq=command.seq,
        )
        self._result_seq += 1
        return packet

    def sensor(self, now_ns: int) -> Sensor:
        """The sensor packet for this cycle, with noise and the plant-witness fields."""
        self.advance(now_ns)
        cfg = self.config
        altitude = self.altitude_m + self._noise_rng.uniform(
            -cfg.sensor_noise_m, cfg.sensor_noise_m
        )
        vspeed = self.vspeed_m_s + self._noise_rng.uniform(
            -cfg.sensor_noise_m_s, cfg.sensor_noise_m_s
        )
        packet = Sensor(
            sender=Sender.RIG,
            seq=self._sensor_seq,
            epoch=self.current_epoch,
            t_mono_ns=now_ns,
            plant_cycle=self._sensor_seq,
            owner=self.owner,
            crashed=self.crashed,
            last_accept_age_ms=self.last_accept_age_ms(now_ns),
            app=app_altitude.encode_input(max(altitude, 0.0), vspeed),
        )
        self._sensor_seq += 1
        return packet
