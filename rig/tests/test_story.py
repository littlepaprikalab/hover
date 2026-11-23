"""Cycle records and generated sentences (rig/story.py), from hand-made observations."""

from __future__ import annotations

from typing import Any

from rig.obs import CommandObs, EventObs, HeartbeatObs, Obs, PlantObs
from rig.protocol import CommandResultCode, Health, Heartbeat, HeartbeatFlag, Role, Sender
from rig.story import History, StepWindow, cycle_record, sentence, sentence_for_record, tell

MS = 1_000_000
T0 = 1_000 * MS  # the moment of injection
SENDER = {"A": Sender.NODE_A, "B": Sender.NODE_B}


def hb(t_ms: float, node: str, role: Role) -> HeartbeatObs:
    h = Heartbeat(SENDER[node], 0, 1, 0, role, Health.OK, HeartbeatFlag.NONE, 0, 0, 0)
    return HeartbeatObs(T0 + int(t_ms * MS), node, h)


def cmd(t_ms: float, node: str, epoch: int) -> CommandObs:
    return CommandObs(T0 + int(t_ms * MS), node, 0, epoch, CommandResultCode.ACCEPTED, node, epoch)


def plant(t_ms: float, alt: float, owner: str, epoch: int) -> PlantObs:
    return PlantObs(T0 + int(t_ms * MS), 0, alt, 0.0, 14.7, owner, epoch, 5, False, True)


def ev(t_ms: float, node: str, type_: str, **data: Any) -> EventObs:
    return EventObs(T0 + int(t_ms * MS), node, type_, {"node": node, "type": type_, **data})


def history(obs: list[Obs]) -> History:
    h = History(30_000 * MS)
    for o in sorted(obs, key=lambda o: o.rx_ns):
        h.add(o)
    return h


def window(op: str | None, node: str | None = None, end_ms: float = 1000) -> StepWindow:
    return StepWindow(
        T0, T0 + int(end_ms * MS), op, node, {"primary": "B", "standby": "A"}, 20, 10.0, 0.5
    )


def detected_flight() -> list[Obs]:
    """B primary until it freezes at 0 ms; A counts three misses and takes over."""
    obs: list[Obs] = []
    for t in range(-100, 0, 20):
        obs += [hb(t + 2, "B", Role.PRIMARY), cmd(t + 5, "B", 2), plant(t + 1, 10.0, "B", 2)]
    for t in range(-100, 300, 20):
        role = Role.STANDBY if t < 60 else Role.PRIMARY
        obs.append(hb(t + 3, "A", role))
    obs += [ev(25, "A", "peer_miss", count=1), ev(45, "A", "peer_miss", count=2)]
    obs += [ev(65, "A", "peer_miss", count=3)]
    obs += [ev(66, "A", "takeover", epoch=3, kind="detected", peer_misses=3)]
    for t in range(80, 300, 20):
        obs += [cmd(t + 4, "A", 3), plant(t + 1, 9.95 if t < 200 else 10.0, "A", 3)]
    obs += [plant(10, 9.99, "B", 2), plant(30, 9.98, "B", 2), plant(50, 9.97, "B", 2)]
    return obs


def test_detected_takeover_grid_and_summary() -> None:
    rec = cycle_record(7, window("freeze_node", "B"), history(detected_flight()))
    assert rec is not None
    assert rec["step"] == 7 and rec["t0_rx_ns"] == T0
    bins = {b["k"]: b for b in rec["bins"]}
    assert sorted(bins) == list(range(-3, 8))
    assert bins[-1]["hb"] == {"A": True, "B": True} and bins[-1]["cmd_from"] == "B"
    assert bins[0]["hb"] == {"A": True, "B": False} and bins[0]["cmd_from"] is None
    assert [bins[k]["peer_miss"] for k in (1, 2, 3)] == [1, 2, 3]
    assert bins[3]["owner"] == "B"  # the plant obeys B until A's first command
    assert bins[4]["cmd_from"] == "A" and bins[4]["owner"] == "A"
    assert bins[4]["role"]["A"] == "PRIMARY" and bins[4]["role"]["B"] is None
    s = rec["summary"]
    assert s["kind"] == "detected" and (s["failed"], s["survivor"]) == ("B", "A")
    assert s["takeover_ms"] == 84 and s["epoch"] == 3 and s["misses"] == 3
    assert s["gap_ms"] == 99  # from B's last command at -15 ms to A's first at +84 ms
    assert s["dip_m"] == 0.05 and s["missed_cycles"] == 4


def test_detected_sentence_is_written_from_the_numbers() -> None:
    record, story = tell(7, window("freeze_node", "B"), history(detected_flight()))
    assert record is not None and story is not None
    text = "".join(seg[0] for seg in story)
    assert text == (
        "Node B went silent at 0 ms. Node A counted 3 missed heartbeats and took command at "
        "+84 ms. The drone went 99 ms without a command and dipped 0.050 m, inside its 0.5 m "
        "limit."
    )
    tones = {seg[0]: seg[1] for seg in story}
    assert tones["0 ms"] == "alert" and tones["+84 ms"] == "ok" and tones["99 ms"] == "alert"
    assert tones["0.050 m"] == "ok"
    record["summary"]["dip_m"] = 0.7
    outside = sentence_for_record(record)
    assert ["0.700 m", "alert"] in outside and "outside its 0.5 m limit" in outside[-1][0]


def test_planned_handover_aligns_on_the_yield() -> None:
    """Crash loop on A: restarts, then health gives up; the grid's 0 is the yield."""
    obs: list[Obs] = []
    for t in range(-100, 300, 20):
        role_a = Role.PRIMARY if t < 60 else (Role.YIELDING if t < 100 else Role.HALTED)
        role_b = Role.STANDBY if t < 80 else Role.PRIMARY
        obs += [hb(t + 2, "A", role_a), hb(t + 3, "B", role_b)]
    obs += [cmd(t + 5, "A", 1) for t in range(-100, 0, 20)]
    obs += [ev(19, "A", "process_restart", process="control", attempt=1, reason="exit")]
    obs += [ev(39, "A", "process_restart", process="control", attempt=2, reason="exit")]
    obs += [ev(59, "A", "yield_requested", process="control", reason="restarts_exhausted")]
    obs += [ev(62, "A", "role_change", to="YIELDING")]
    obs += [ev(83, "B", "takeover", epoch=2, kind="planned", peer_misses=0)]
    obs += [cmd(t + 5, "B", 2) for t in range(100, 300, 20)]
    rec = cycle_record(3, window("crash_loop", "A"), history(obs))
    assert rec is not None
    assert rec["t0_rx_ns"] == T0 + 59 * MS
    bins = {b["k"]: b for b in rec["bins"]}
    assert bins[-2]["marks"] == ["crash", "restart"] and bins[-1]["marks"] == ["crash", "restart"]
    assert bins[0]["marks"] == ["yield"] and bins[0]["role"]["A"] == "YIELDING"
    s = rec["summary"]
    assert s["kind"] == "planned" and (s["failed"], s["survivor"]) == ("A", "B")
    assert s["takeover_ms"] == 46  # B's first command at +105 ms, from the yield at +59 ms
    assert s["gap_ms"] == 120 and s["missed_cycles"] == 5
    text = "".join(seg[0] for seg in sentence_for_record(rec))
    assert text == (
        "Node A kept crashing, so it gave up command on purpose at 0 ms. Node B took over at "
        "+46 ms, so the drone missed 5 cycles."
    )


def test_no_takeover_means_no_cycle_record() -> None:
    obs: list[Obs] = [cmd(t, "A", 1) for t in range(0, 500, 20)]
    assert cycle_record(1, window("cut_link"), history(obs)) is None


def text_of(story: list[list[Any]] | None) -> str:
    assert story is not None
    return "".join(seg[0] for seg in story)


def test_sentences_for_steps_without_a_handover() -> None:
    deadline = history([ev(20, "A", "deadline_missed", process="control", late_ms=15)])
    assert text_of(sentence(window("delay_cycle", "A"), deadline)) == (
        "Node A missed one deadline by 15 ms. It was logged; nothing else changed."
    )
    restart = history(
        [
            ev(60, "A", "process_restart", process="control", attempt=1, reason="hang"),
            ev(85, "A", "process_started", process="control", ms_to_checkin=21),
        ]
    )
    assert text_of(sentence(window("hang", "A"), restart)) == (
        "Node A's control task stopped responding. Health restarted it in 21 ms and Node A "
        "kept command."
    )
    cut = history([ev(70, "B", "peer_link_lost", on=True)])
    assert text_of(sentence(window("cut_link"), cut)) == (
        "The link between the nodes was cut. Node B could see through the drone that Node A "
        "was still commanding, so it stayed on standby."
    )
    stale = history([ev(3, "B", "stand_down", epoch_seen=3, reason="plant_reject")])
    assert "stood down at +3 ms; epoch 3 stays in command" in text_of(
        sentence(window("resume_node", "B"), stale)
    )
    crashed = history([ev(1650, "rig", "plant_crashed", altitude_m=0.0)])
    assert "It hit the ground 1650 ms after" in text_of(
        sentence(window("freeze_node", "A", end_ms=3000), crashed)
    )
    assert sentence(window("clear", "A"), history([])) is None


def test_history_keeps_only_its_window() -> None:
    h = History(100 * MS)
    for t in range(0, 300, 10):
        h.add(ev(t, "A", "peer_miss", count=t))
    kept = h.between(0, T0 * 2)
    assert kept[0].rx_ns == T0 + 190 * MS and kept[-1].rx_ns == T0 + 290 * MS
