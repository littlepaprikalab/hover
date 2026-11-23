"""Expectation checks (docs/04), fed synthetic observations: no nodes, no network, no sleeping."""

from __future__ import annotations

from rig import checks as ck
from rig.config import RigConfig
from rig.obs import CommandObs, EventObs, HeartbeatObs, PlantObs
from rig.protocol import CommandResultCode, Health, Heartbeat, HeartbeatFlag, Role, Sender
from rig.scenario import (
    EpochSpec,
    EventSpec,
    FinalStateSpec,
    Limits,
    MetricSpec,
    NoEventSpec,
    RoleSpec,
)
from rig.view import View

MS = 1_000_000
T0 = 10_000 * MS


def ctx(**kw) -> ck.StepContext:
    base = dict(
        t0=T0,
        targets={"primary": "A", "standby": "B"},
        inject_node="A",
        epoch_at_t0=1,
        last_accept_ns=T0 - 10 * MS,
        limits=Limits(),
    )
    base.update(kw)
    return ck.StepContext(**base)


def ev(ms: float, node: str, type_: str, **fields) -> EventObs:
    return EventObs(T0 + int(ms * MS), node, type_, {"node": node, "type": type_, **fields})


def hb(
    ms: float, node: str, role: Role, epoch: int = 1, health: Health = Health.OK
) -> HeartbeatObs:
    sender = Sender.NODE_A if node == "A" else Sender.NODE_B
    packet = Heartbeat(sender, 0, epoch, 0, role, health, HeartbeatFlag.NONE, 0, 0, 0)
    return HeartbeatObs(T0 + int(ms * MS), node, packet)


def cmd(ms: float, node: str, epoch: int, accepted: bool = True) -> CommandObs:
    result = CommandResultCode.ACCEPTED if accepted else CommandResultCode.REJECTED_STALE_EPOCH
    return CommandObs(T0 + int(ms * MS), node, 0, epoch, result, node, epoch)


def plant(ms: float, altitude: float, epoch: int = 1) -> PlantObs:
    return PlantObs(T0 + int(ms * MS), 0, altitude, 0.0, 14.7, "A", epoch, 5, False, True)


def view_with(*obs) -> View:
    v = View(RigConfig())
    for o in obs:
        v.on_obs(o)
    return v


def at(ms: float) -> int:
    return T0 + int(ms * MS)


# ----- events ---------------------------------------------------------------------------


def test_event_passes_within_and_resolves_roles() -> None:
    c = ck.build(EventSpec("deadline_missed", "primary", {}, 100), ctx(), 10.0)
    assert c.text == "deadline_missed on A within 100 ms"
    c.on_obs(ev(20, "B", "deadline_missed"))  # wrong node
    c.on_obs(ev(-5, "A", "deadline_missed"))  # before t0
    assert c.state == ck.PENDING
    c.on_obs(ev(42, "A", "deadline_missed"))
    assert c.state == ck.PASSED and c.measured == 42


def test_event_where_must_match_and_late_fails() -> None:
    c = ck.build(EventSpec("no_standby", "B", {"on": False}, 100), ctx(), 10.0)
    assert c.text == "no_standby on B, on=false within 100 ms"
    c.on_obs(ev(10, "B", "no_standby", on=True))
    assert c.state == ck.PENDING
    c.update(at(101), View())
    assert c.state == ck.FAILED and "not seen" in c.message


def test_event_from_the_rig() -> None:
    c = ck.build(EventSpec("plant_crashed", "rig", {}, 3000), ctx(), 10.0)
    c.on_obs(ev(1580, "rig", "plant_crashed"))
    assert c.state == ck.PASSED


def test_no_event_fails_at_once_and_passes_after_the_window() -> None:
    c = ck.build(NoEventSpec("role_change", "any", 1000), ctx(), 10.0)
    c.update(at(500), View())
    assert c.state == ck.PENDING
    c.on_obs(ev(600, "B", "role_change"))
    assert c.state == ck.FAILED and "from B at 600 ms" in c.message

    c = ck.build(NoEventSpec("role_change", "any", 1000), ctx(), 10.0)
    c.on_obs(ev(1200, "B", "role_change"))  # after the window: irrelevant
    c.update(at(1000), View())
    assert c.state == ck.PASSED


# ----- roles and state ------------------------------------------------------------------


def test_role_check_uses_fresh_heartbeats_only() -> None:
    c = ck.build(RoleSpec({"A": "PRIMARY", "B": "SILENT"}, 300), ctx(), 10.0)
    v = view_with(hb(10, "A", Role.PRIMARY), hb(10, "B", Role.STANDBY))
    c.update(at(20), v)
    assert c.state == ck.PENDING  # B still fresh
    v.on_obs(hb(130, "A", Role.PRIMARY))
    c.update(at(140), v)  # B's last heartbeat is 130 ms old: silent
    assert c.state == ck.PASSED


def test_role_check_fails_with_what_it_found() -> None:
    c = ck.build(RoleSpec({"A": "HALTED"}, 100), ctx(), 10.0)
    v = view_with(hb(50, "A", Role.YIELDING, health=Health.YIELD))
    c.update(at(101), v)
    assert c.state == ck.FAILED
    assert "A YIELDING yield" in c.message


def test_final_state() -> None:
    spec = FinalStateSpec("A", "B", 3, True, 1000)
    c = ck.build(spec, ctx(), 10.0)
    v = view_with(hb(10, "A", Role.PRIMARY, 3), hb(10, "B", Role.STANDBY, 2, Health.DEGRADED))
    v.on_obs(plant(10, 10.0, epoch=3))
    c.update(at(20), v)
    assert c.state == ck.PENDING  # B not healthy yet
    v.on_obs(hb(30, "B", Role.STANDBY, 2))
    c.update(at(40), v)
    assert c.state == ck.PASSED


def test_epoch_absolute_and_relative() -> None:
    v = view_with(cmd(80, "B", 2))
    absolute = ck.build(EpochSpec(2, False), ctx(), 10.0)
    relative = ck.build(EpochSpec(1, True), ctx(epoch_at_t0=1), 10.0)
    wrong = ck.build(EpochSpec(0, True), ctx(epoch_at_t0=1), 10.0)
    for c in (absolute, relative, wrong):
        assert c.phase == "settle"
        c.finish(at(100), v)
    assert absolute.state == relative.state == ck.PASSED
    assert relative.text == "plant epoch 2 (+1)"
    assert wrong.state == ck.FAILED and wrong.message == "plant epoch is 2"


# ----- metrics --------------------------------------------------------------------------


def test_takeover_ms_counts_the_first_command_under_a_new_epoch() -> None:
    c = ck.build(MetricSpec("takeover_ms", None), ctx(), 10.0)
    assert c.limit == 100
    c.on_obs(cmd(20, "A", 1))  # old epoch, still flowing
    c.on_obs(cmd(70, "B", 2, accepted=False))
    assert c.state == ck.PENDING
    c.on_obs(cmd(88, "B", 2))
    assert c.state == ck.PASSED and c.measured == 88


def test_takeover_ms_fails_once_the_limit_has_passed() -> None:
    c = ck.build(MetricSpec("takeover_ms", 10), ctx(), 10.0)
    c.update(at(11), View())
    assert c.state == ck.FAILED


def test_command_gap_includes_the_gap_across_t0() -> None:
    c = ck.build(MetricSpec("command_gap_ms", 30), ctx(last_accept_ns=T0 - 15 * MS), 10.0)
    for t in range(5, 2001, 20):
        c.on_obs(cmd(t, "A", 1))
        c.update(at(t), View())
    assert c.state == ck.PENDING
    c.update(at(2000), View())
    assert c.state == ck.PASSED
    assert 19.9 < c.measured < 20.1


def test_command_gap_fails_while_the_gap_is_still_open() -> None:
    c = ck.build(MetricSpec("command_gap_ms", 100), ctx(), 10.0)
    c.on_obs(cmd(5, "A", 1))
    c.update(at(100), View())
    assert c.state == ck.PENDING
    c.update(at(106), View())  # 101 ms since the last command, none since
    assert c.state == ck.FAILED and "gap of 101 ms" in c.message


def test_restart_ms_reads_the_node_report() -> None:
    c = ck.build(MetricSpec("restart_ms", None), ctx(), 10.0)
    c.on_obs(ev(5, "B", "process_started", process="control", ms_to_checkin=5))  # other node
    c.on_obs(ev(80, "A", "process_started", process="control", ms_to_checkin=22))
    assert c.state == ck.PASSED and c.measured == 22.0

    slow = ck.build(MetricSpec("restart_ms", 20), ctx(), 10.0)
    slow.on_obs(ev(80, "A", "process_started", process="control", ms_to_checkin=22))
    assert slow.state == ck.FAILED


def test_altitude_deviation_fails_early_and_otherwise_passes_at_the_end() -> None:
    c = ck.build(MetricSpec("altitude_dev_m", 0.1), ctx(), 10.0)
    assert c.phase == "settle"
    c.on_obs(plant(-10, 9.0))  # before t0
    c.on_obs(plant(20, 9.95))
    assert c.state == ck.PENDING
    c.finish(at(2000), View())
    assert c.state == ck.PASSED and abs(c.measured - 0.05) < 1e-9

    c = ck.build(MetricSpec("altitude_dev_m", 0.1), ctx(), 10.0)
    c.on_obs(plant(40, 9.85))
    assert c.state == ck.FAILED and c.measured > 0.14


def test_flying_under_counts_only_plant_reports_since() -> None:
    # A reset holds the plant quiet, so its last report predates the reset (runner._reset).
    v = view_with(plant(0, 10.0))
    assert v.flying_under("A") and v.flying_under("A", since=at(0))
    assert not v.flying_under("A", since=at(1))
    assert not v.flying_under("B")
