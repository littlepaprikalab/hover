"""Expectation checks (docs/04, "Expectation vocabulary" and "Metrics").

A check is pending until it passes or fails. A check that can no longer pass fails at once.
Checks only see what the rig received, timed by ``rx_ns``. They are pure: the runner feeds
them observations and the current time, so they are tested without any nodes.

Phases: ``main`` checks decide the step; ``settle`` checks (epoch, altitude deviation) are
judged at the end of the step, after settle; a settle check may still fail early.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

from rig.obs import CommandObs, EventObs, Obs, PlantObs
from rig.protocol import Role
from rig.scenario import (
    CheckSpec,
    EpochSpec,
    EventSpec,
    FinalStateSpec,
    Limits,
    NoEventSpec,
    RoleSpec,
)
from rig.view import NODES, View

NS_PER_MS = 1_000_000
GAP_WINDOW_MS = 2000  # docs/04: command_gap_ms is measured over [t0, t0 + 2 s]

PENDING, PASSED, FAILED = "pending", "passed", "failed"


@dataclass
class StepContext:
    """What a step's checks need to know about the moment of injection."""

    t0: int
    targets: dict[str, str]  # primary/standby -> node, resolved at t0
    inject_node: str | None
    epoch_at_t0: int
    last_accept_ns: int | None  # last accepted command before t0
    limits: Limits = field(default_factory=Limits)

    def nodes(self, spec: str) -> frozenset[str]:
        if spec == "any":
            return frozenset(NODES)
        if spec in ("A", "B", "rig"):
            return frozenset({spec})
        node = self.targets.get(spec)
        return frozenset({node}) if node else frozenset()

    def ms(self, rx_ns: int) -> float:
        return (rx_ns - self.t0) / NS_PER_MS


class Check:
    phase = "main"

    def __init__(self, ctx: StepContext) -> None:
        self.ctx = ctx
        self.state = PENDING
        self.measured: Any = None
        self.limit: Any = None
        self.message = ""
        self.text = ""

    @property
    def done(self) -> bool:
        return self.state != PENDING

    def passed(self, measured: Any = None, message: str = "") -> None:
        if not self.done:
            self.state, self.measured, self.message = PASSED, measured, message

    def failed(self, message: str, measured: Any = None) -> None:
        if not self.done:
            self.state, self.message = FAILED, message
            if measured is not None:
                self.measured = measured

    def on_obs(self, obs: Obs) -> None:
        pass

    def update(self, now_ns: int, view: View) -> None:
        pass

    def finish(self, now_ns: int, view: View) -> None:
        """The check's phase has ended: a pending check fails."""
        self.failed("timed out")

    def to_dict(self) -> dict[str, Any]:
        m = self.measured
        return {
            "text": self.text,
            "state": self.state,
            "measured": round(m, 3) if isinstance(m, float) else m,
            "limit": self.limit,
            "message": self.message,
        }


def _who(ctx: StepContext, spec: str) -> str:
    nodes = sorted(ctx.nodes(spec))
    return "/".join(nodes) if nodes else f"{spec} (none)"


class EventCheck(Check):
    def __init__(self, ctx: StepContext, spec: EventSpec) -> None:
        super().__init__(ctx)
        self.spec, self.nodes = spec, ctx.nodes(spec.node)
        where = "".join(f", {k}={json.dumps(v)}" for k, v in spec.where.items())
        self.text = f"{spec.type} on {_who(ctx, spec.node)}{where} within {spec.within_ms:g} ms"
        self.limit = spec.within_ms

    def on_obs(self, obs: Obs) -> None:
        if (
            isinstance(obs, EventObs)
            and obs.rx_ns >= self.ctx.t0
            and obs.type == self.spec.type
            and obs.node in self.nodes
            and all(obs.data.get(k) == v for k, v in self.spec.where.items())
        ):
            ms = self.ctx.ms(obs.rx_ns)
            if ms <= self.spec.within_ms:
                self.passed(ms)
            else:
                self.failed(f"arrived after {ms:.0f} ms", ms)

    def update(self, now_ns: int, view: View) -> None:
        if self.ctx.ms(now_ns) > self.spec.within_ms:
            self.failed(f"not seen within {self.spec.within_ms:g} ms")


class NoEventCheck(Check):
    def __init__(self, ctx: StepContext, spec: NoEventSpec) -> None:
        super().__init__(ctx)
        self.spec, self.nodes = spec, ctx.nodes(spec.node)
        self.text = f"no {spec.type} on {_who(ctx, spec.node)} for {spec.for_ms:g} ms"
        self.limit = spec.for_ms

    def on_obs(self, obs: Obs) -> None:
        if (
            isinstance(obs, EventObs)
            and obs.rx_ns >= self.ctx.t0
            and obs.type == self.spec.type
            and obs.node in self.nodes
            and self.ctx.ms(obs.rx_ns) < self.spec.for_ms
        ):
            ms = self.ctx.ms(obs.rx_ns)
            self.failed(f"{obs.type} from {obs.node} at {ms:.0f} ms", ms)

    def update(self, now_ns: int, view: View) -> None:
        if self.ctx.ms(now_ns) >= self.spec.for_ms:
            self.passed()


def _role_ok(view: View, node: str, want: str, now_ns: int) -> bool:
    role = view.role(node, now_ns)
    return role is None if want == "SILENT" else role == Role[want]


class RoleCheck(Check):
    def __init__(self, ctx: StepContext, spec: RoleSpec) -> None:
        super().__init__(ctx)
        self.spec = spec
        roles = ", ".join(f"{n} {r}" for n, r in spec.roles.items())
        self.text = f"{roles} by {spec.by_ms:g} ms"
        self.limit = spec.by_ms

    def update(self, now_ns: int, view: View) -> None:
        if all(_role_ok(view, n, r, now_ns) for n, r in self.spec.roles.items()):
            self.passed(self.ctx.ms(now_ns))
        elif self.ctx.ms(now_ns) > self.spec.by_ms:
            self.failed(f"found {view.describe(now_ns)}")


class FinalStateCheck(Check):
    def __init__(self, ctx: StepContext, spec: FinalStateSpec) -> None:
        super().__init__(ctx)
        self.spec = spec
        parts = []
        if spec.primary:
            parts.append(f"{spec.primary} primary")
        if spec.standby:
            parts.append(f"{spec.standby} standby")
        if spec.epoch is not None:
            parts.append(f"epoch {spec.epoch}")
        if spec.all_healthy:
            parts.append("all healthy")
        self.text = f"final state: {', '.join(parts)} by {spec.by_ms:g} ms"
        self.limit = spec.by_ms

    def update(self, now_ns: int, view: View) -> None:
        s = self.spec
        ok = (
            (s.primary is None or view.role(s.primary, now_ns) == Role.PRIMARY)
            and (s.standby is None or view.role(s.standby, now_ns) == Role.STANDBY)
            and (s.epoch is None or view.plant_epoch == s.epoch)
            and (not s.all_healthy or all(view.healthy(n, now_ns) for n in NODES))
        )
        if ok:
            self.passed(self.ctx.ms(now_ns))
        elif self.ctx.ms(now_ns) > s.by_ms:
            self.failed(f"found {view.describe(now_ns)}")


class EpochCheck(Check):
    phase = "settle"

    def __init__(self, ctx: StepContext, spec: EpochSpec) -> None:
        super().__init__(ctx)
        self.want = ctx.epoch_at_t0 + spec.value if spec.relative else spec.value
        self.text = f"plant epoch {self.want}" + (f" (+{spec.value})" if spec.relative else "")
        self.limit = self.want

    def finish(self, now_ns: int, view: View) -> None:
        if view.plant_epoch == self.want:
            self.passed(view.plant_epoch)
        else:
            self.failed(f"plant epoch is {view.plant_epoch}", view.plant_epoch)


class TakeoverCheck(Check):
    """First command accepted by the plant under a new epoch, minus t0."""

    def __init__(self, ctx: StepContext, limit: float) -> None:
        super().__init__(ctx)
        self.limit = limit
        self.text = f"takeover_ms ≤ {limit:g}"

    def on_obs(self, obs: Obs) -> None:
        if (
            isinstance(obs, CommandObs)
            and obs.accepted
            and obs.rx_ns >= self.ctx.t0
            and obs.epoch > self.ctx.epoch_at_t0
        ):
            ms = self.ctx.ms(obs.rx_ns)
            if ms <= self.limit:
                self.passed(ms, f"epoch {obs.epoch} from {obs.node}")
            else:
                self.failed(f"{ms:.0f} ms", ms)

    def update(self, now_ns: int, view: View) -> None:
        if self.ctx.ms(now_ns) > self.limit:
            self.failed(f"no command under a new epoch within {self.limit:g} ms")


class CommandGapCheck(Check):
    """Longest interval between consecutive accepted commands in [t0, t0 + 2 s]."""

    def __init__(self, ctx: StepContext, limit: float) -> None:
        super().__init__(ctx)
        self.limit = limit
        self.text = f"command_gap_ms ≤ {limit:g}"
        self.last = ctx.last_accept_ns if ctx.last_accept_ns is not None else ctx.t0
        self.worst = 0.0

    def on_obs(self, obs: Obs) -> None:
        end = self.ctx.t0 + GAP_WINDOW_MS * NS_PER_MS
        if isinstance(obs, CommandObs) and obs.accepted and self.ctx.t0 <= obs.rx_ns <= end:
            self.worst = max(self.worst, (obs.rx_ns - self.last) / NS_PER_MS)
            self.last = obs.rx_ns

    def update(self, now_ns: int, view: View) -> None:
        end = self.ctx.t0 + GAP_WINDOW_MS * NS_PER_MS
        ongoing = (min(now_ns, end) - self.last) / NS_PER_MS
        worst = max(self.worst, ongoing)
        if worst > self.limit:
            self.failed(f"gap of {worst:.0f} ms", worst)
        elif now_ns >= end:
            self.passed(self.worst)

    def finish(self, now_ns: int, view: View) -> None:
        self.update(now_ns, view)
        self.failed("timed out")


class RestartCheck(Check):
    """``ms_to_checkin`` from the first process_started event after t0."""

    def __init__(self, ctx: StepContext, limit: float) -> None:
        super().__init__(ctx)
        self.limit = limit
        self.nodes = ctx.nodes(ctx.inject_node) if ctx.inject_node else ctx.nodes("any")
        self.text = f"restart_ms ≤ {limit:g}"

    def on_obs(self, obs: Obs) -> None:
        if (
            isinstance(obs, EventObs)
            and obs.type == "process_started"
            and obs.node in self.nodes
            and obs.rx_ns >= self.ctx.t0
        ):
            ms = float(obs.data.get("ms_to_checkin", -1))
            if 0 <= ms <= self.limit:
                self.passed(ms, f"{obs.data.get('process')} on {obs.node}")
            else:
                self.failed(f"{ms:.0f} ms", ms)


class AltitudeCheck(Check):
    """Largest |altitude - target| from t0 to the end of settle."""

    phase = "settle"

    def __init__(self, ctx: StepContext, limit: float, target_m: float) -> None:
        super().__init__(ctx)
        self.limit = limit
        self.target_m = target_m
        self.text = f"altitude_dev_m ≤ {limit:g}"
        self.worst = 0.0

    def on_obs(self, obs: Obs) -> None:
        if isinstance(obs, PlantObs) and obs.rx_ns >= self.ctx.t0:
            self.worst = max(self.worst, abs(obs.altitude_m - self.target_m))
            if self.worst > self.limit:
                self.failed(f"{self.worst:.3f} m at {self.ctx.ms(obs.rx_ns):.0f} ms", self.worst)

    def finish(self, now_ns: int, view: View) -> None:
        self.passed(self.worst)


def build(spec: CheckSpec, ctx: StepContext, target_m: float) -> Check:
    if isinstance(spec, EventSpec):
        return EventCheck(ctx, spec)
    if isinstance(spec, NoEventSpec):
        return NoEventCheck(ctx, spec)
    if isinstance(spec, RoleSpec):
        return RoleCheck(ctx, spec)
    if isinstance(spec, FinalStateSpec):
        return FinalStateCheck(ctx, spec)
    if isinstance(spec, EpochSpec):
        return EpochCheck(ctx, spec)
    limit = spec.max if spec.max is not None else ctx.limits.for_metric(spec.metric)
    if spec.metric == "takeover_ms":
        return TakeoverCheck(ctx, limit)
    if spec.metric == "command_gap_ms":
        return CommandGapCheck(ctx, limit)
    if spec.metric == "restart_ms":
        return RestartCheck(ctx, limit)
    return AltitudeCheck(ctx, limit, target_m)
