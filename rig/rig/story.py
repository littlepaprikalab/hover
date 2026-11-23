"""What the dashboard says after a step (docs/05): the cycle grid and the generated sentence.

Pure functions over what the rig received, timed by ``rx_ns`` (CLAUDE.md rule 6). The server
keeps a short ``History`` of observations and calls ``tell`` when a step finishes.

A sentence is a list of ``[text, tone]`` segments. ``tone`` is ``None`` for plain text,
``"alert"`` for the fault and the gap, ``"ok"`` for the recovery and results within limits.
The dashboard renders the segments as they are; every number in them comes from here.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from rig.obs import CommandObs, EventObs, HeartbeatObs, Obs, PlantObs
from rig.protocol import Role

NS_PER_MS = 1_000_000
BINS = range(-3, 8)  # docs/03: 11 bins of cycle_ms, from -3 to +7 around t0
GAP_WINDOW_MS = 2000  # the same window as the command_gap_ms metric (docs/04)
OTHER = {"A": "B", "B": "A"}

Segment = list[Any]  # [text, tone]


class History:
    """The last ``keep_ns`` of observations, oldest first."""

    def __init__(self, keep_ns: int) -> None:
        self.keep_ns = keep_ns
        self._obs: deque[Obs] = deque()

    def add(self, obs: Obs) -> None:
        self._obs.append(obs)
        while self._obs and obs.rx_ns - self._obs[0].rx_ns > self.keep_ns:
            self._obs.popleft()

    def between(self, t_from: int, t_to: int) -> list[Obs]:
        return [o for o in self._obs if t_from <= o.rx_ns <= t_to]

    def before(self, t: int) -> list[Obs]:
        return [o for o in self._obs if o.rx_ns < t]


@dataclass(frozen=True)
class StepWindow:
    """One finished step: when it was injected, when it ended, and what it injected."""

    t0: int
    end: int
    op: str | None
    node: str | None  # the inject's resolved node, if any
    targets: dict[str, str]  # primary/standby -> node at t0
    cycle_ms: int
    target_m: float
    limit_m: float  # altitude_dev_m limit, for "inside its limit"


def _ms(ns: int) -> int:
    return round(ns / NS_PER_MS)


def _events(obs: Iterable[Obs], type_: str, node: str | None = None) -> list[EventObs]:
    return [
        o
        for o in obs
        if isinstance(o, EventObs) and o.type == type_ and (node is None or o.node == node)
    ]


def _accepted(obs: Iterable[Obs]) -> list[CommandObs]:
    return [o for o in obs if isinstance(o, CommandObs) and o.accepted]


def _owner(name: str) -> str | None:
    return name if name in ("A", "B") else None


def command_gap_ms(obs: list[Obs], before: list[Obs], t0: int) -> int:
    """Longest interval between accepted commands in [t0, t0 + 2 s], from the last one before t0."""
    end = t0 + GAP_WINDOW_MS * NS_PER_MS
    prior = _accepted(before)
    last = prior[-1].rx_ns if prior else t0
    worst = 0
    for c in _accepted(obs):
        if c.rx_ns > end:
            break
        worst = max(worst, c.rx_ns - last)
        last = c.rx_ns
    return _ms(worst)


def dip_m(obs: list[Obs], target_m: float) -> float:
    devs = [abs(o.altitude_m - target_m) for o in obs if isinstance(o, PlantObs)]
    return round(max(devs, default=0.0), 3)


def _handover_t0(obs: list[Obs], w: StepWindow, kind: str, failed: str, take_ns: int) -> int:
    """Detected: the moment of injection. Planned: the moment health gave up on the task.

    That is ``yield_requested``, or redundancy's role change to YIELDING if the event was lost.
    """
    if kind != "planned":
        return w.t0
    for o in obs:
        if o.rx_ns > take_ns:
            break
        if (
            isinstance(o, EventObs)
            and o.node == failed
            and (
                (o.type == "role_change" and o.data.get("to") == "YIELDING")
                or o.type == "yield_requested"
            )
        ):
            return o.rx_ns
    return w.t0


def cycle_record(step: Any, w: StepWindow, history: History) -> dict[str, Any] | None:
    """The cycle grid for a step with a takeover in it (docs/03 ``cycle_record``), else None."""
    obs = history.between(w.t0, w.end)
    takeovers = _events(obs, "takeover")
    if not takeovers:
        return None
    take = takeovers[0]
    survivor, kind = take.node, str(take.data.get("kind", "detected"))
    failed = OTHER[survivor]
    t0 = _handover_t0(obs, w, kind, failed, take.rx_ns)
    cyc = w.cycle_ms * NS_PER_MS
    start, stop = t0 + BINS.start * cyc, t0 + BINS.stop * cyc

    # The plant's owner as the grid starts: the last one the rig saw before it.
    owner: str | None = None
    for o in history.before(start):
        if isinstance(o, PlantObs | CommandObs):
            owner = _owner(o.owner)
    new_epoch = int(take.data.get("epoch", 0))
    first_new = next(
        (c for c in _accepted(history.between(t0, w.end)) if c.epoch >= new_epoch), None
    )

    bins = []
    window = history.between(start, stop - 1)
    i = 0
    for k in BINS:
        b_end = t0 + (k + 1) * cyc
        hb = {"A": False, "B": False}
        role: dict[str, str | None] = {"A": None, "B": None}
        cmd_from = None
        peer_miss = None
        marks: list[str] = []
        while i < len(window) and window[i].rx_ns < b_end:
            o = window[i]
            i += 1
            if isinstance(o, HeartbeatObs):
                hb[o.node] = True
                role[o.node] = o.hb.role.name
            elif isinstance(o, CommandObs):
                owner = _owner(o.owner)
                if o.accepted:
                    cmd_from = o.node
            elif isinstance(o, PlantObs):
                owner = _owner(o.owner)
            elif isinstance(o, EventObs) and o.node == survivor and o.type == "peer_miss":
                peer_miss = int(o.data.get("count", 0))
            elif isinstance(o, EventObs) and o.node == failed:
                if o.type == "process_restart":
                    if o.data.get("reason") == "exit":
                        marks.append("crash")
                    marks.append("restart")
                elif o.type == "yield_requested":
                    marks.append("yield")
        bins.append(
            {
                "k": k,
                "hb": hb,
                "role": role,
                "cmd_from": cmd_from,
                "owner": owner,
                "peer_miss": peer_miss,
                "marks": list(dict.fromkeys(marks)),
            }
        )

    gap = command_gap_ms(obs, history.before(w.t0), w.t0)
    summary = {
        "takeover_ms": _ms(first_new.rx_ns - t0) if first_new else None,
        "gap_ms": gap,
        "dip_m": dip_m(obs, w.target_m),
        "kind": kind,
        "failed": failed,
        "survivor": survivor,
        "epoch": new_epoch,
        "misses": int(take.data.get("peer_misses", 0)),
        "missed_cycles": max(0, round(gap / w.cycle_ms) - 1),
        "limit_m": w.limit_m,
    }
    return {"step": step, "t0_rx_ns": t0, "bins": bins, "summary": summary}


# ----- sentences ------------------------------------------------------------------------------


def _n(v: float) -> str:
    return f"{v:g}"


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def sentence_for_record(record: dict[str, Any]) -> list[Segment]:
    s = record["summary"]
    f, sv = s["failed"], s["survivor"]
    take = f"+{s['takeover_ms']} ms" if s["takeover_ms"] is not None else "an unknown time"
    if s["kind"] == "planned":
        return [
            [f"Node {f} kept crashing, so it gave up command on purpose at ", None],
            ["0 ms", "alert"],
            [f". Node {sv} took over at ", None],
            [take, "ok"],
            [", so the drone missed ", None],
            [_plural(s["missed_cycles"], "cycle"), "alert"],
            [".", None],
        ]
    inside = s["dip_m"] <= s["limit_m"]
    return [
        [f"Node {f} went silent at ", None],
        ["0 ms", "alert"],
        [f". Node {sv} counted ", None],
        [_plural(s["misses"], "missed heartbeat"), "alert"],
        [" and took command at ", None],
        [take, "ok"],
        [". The drone went ", None],
        [f"{s['gap_ms']} ms", "alert"],
        [" without a command and dipped ", None],
        [f"{s['dip_m']:.3f} m", "ok" if inside else "alert"],
        [f", {'inside' if inside else 'outside'} its {_n(s['limit_m'])} m limit.", None],
    ]


def sentence(w: StepWindow, history: History) -> list[Segment] | None:
    """The "How did it go?" sentence for a step without a handover, or None."""
    obs = history.between(w.t0, w.end)

    def at(o: EventObs) -> str:
        return f"+{_ms(o.rx_ns - w.t0)} ms"

    primary = w.targets.get("primary")
    standby = w.targets.get("standby")
    if crashed := _events(obs, "plant_crashed"):
        return [
            ["With both nodes frozen, nobody commanded the drone. It hit the ground ", None],
            [f"{_ms(crashed[0].rx_ns - w.t0)} ms", "alert"],
            [" after the last node went silent.", None],
        ]
    if downs := _events(obs, "stand_down"):
        d = downs[0]
        return [
            [
                f"Node {d.node} woke up still believing it was in command. The drone rejected "
                f"its old epoch, so it stood down at ",
                None,
            ],
            [at(d), "ok"],
            [f"; epoch {d.data.get('epoch_seen')} stays in command.", None],
        ]
    restarts = [e for e in _events(obs, "process_restart") if e.data.get("reason") == "hang"]
    if restarts:
        r = restarts[0]
        started = [
            e
            for e in _events(obs, "process_started", r.node)
            if e.data.get("process") == r.data.get("process") and e.rx_ns >= r.rx_ns
        ]
        proc = r.data.get("process", "control")
        if started:
            ms = int(started[0].data.get("ms_to_checkin", 0))
            return [
                [f"Node {r.node}'s {proc} task stopped responding. Health restarted it in ", None],
                [f"{ms} ms", "ok"],
                [f" and Node {r.node} kept command.", None],
            ]
        return [[f"Node {r.node}'s {proc} task stopped responding. Health restarted it.", None]]
    if misses := _events(obs, "deadline_missed"):
        m = misses[0]
        return [
            [f"Node {m.node} missed one deadline by ", None],
            [f"{m.data.get('late_ms', 0)} ms", "alert"],
            [". It was logged; nothing else changed.", None],
        ]
    if w.op == "cut_link":
        lost = [e for e in _events(obs, "peer_link_lost") if e.data.get("on") is True]
        sb = lost[0].node if lost else standby or "B"
        return [
            ["The link between the nodes was cut. ", None],
            [
                f"Node {sb} could see through the drone that Node {OTHER[sb]} was still "
                "commanding, so it stayed on standby.",
                "ok",
            ],
        ]
    if w.op == "restore_link":
        cleared = [e for e in _events(obs, "peer_link_lost") if e.data.get("on") is False]
        if cleared:
            return [
                [f"The link came back. Node {cleared[0].node} cleared “peer link lost” at ", None],
                [at(cleared[0]), "ok"],
                [f"; Node {primary or OTHER[cleared[0].node]} stayed in command.", None],
            ]
    warned = [e for e in _events(obs, "no_standby") if e.data.get("on") is True]
    if w.op == "freeze_node" and warned:
        p = warned[0].node
        return [
            [
                f"Node {OTHER[p]} went silent. Node {p} kept flying the drone and warned "
                "“no standby” at ",
                None,
            ],
            [at(warned[0]), "alert"],
            [".", None],
        ]
    if w.op in ("recover", "resume_node") and w.node:
        back = [
            o
            for o in obs
            if isinstance(o, HeartbeatObs) and o.node == w.node and o.hb.role == Role.STANDBY
        ]
        if back:
            return [
                [f"Node {w.node} came back as standby at ", None],
                [f"+{_ms(back[0].rx_ns - w.t0)} ms", "ok"],
                [f" and took nothing back; Node {OTHER[w.node]} kept command.", None],
            ]
    return None


def tell(step: Any, w: StepWindow, history: History) -> tuple[dict[str, Any] | None, Any]:
    """The cycle record (or None) and the sentence (or None) for a finished step."""
    record = cycle_record(step, w, history)
    if record is not None:
        return record, sentence_for_record(record)
    return None, sentence(w, history)
