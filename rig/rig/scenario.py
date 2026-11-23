"""Scenario scripts (docs/04, "Script format"): load and validate YAML into plain dataclasses.

All validation happens here, at load time, so a typo in a script fails before any fault is
injected rather than halfway through a flight.

``load`` keeps the scripts it has parsed and parses a file again only when it changes. The
dashboard server loads every script each time a browser connects, on the event loop the plant
runs on, and parsing them all took about 20 ms: a page reload stalled the drone's sensor loop
for a whole cycle.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from rig.protocol import Role
from rig.system import ALL_OPS, NODE_OPS

# libyaml's loader when PyYAML was built with it (about five times faster), else pure Python.
_YAML_LOADER = getattr(yaml, "CSafeLoader", yaml.SafeLoader)

NODE_SPECS = {"A", "B", "primary", "standby", "any", "rig"}
ROLE_KEYS = {"primary", "standby"}
METRICS = {"takeover_ms", "command_gap_ms", "restart_ms", "altitude_dev_m"}
ROLE_NAMES = {r.name for r in Role} | {"SILENT"}


class ScenarioError(ValueError):
    pass


@dataclass(frozen=True)
class Limits:
    takeover_ms: float = 100.0
    restart_ms: float = 150.0
    altitude_dev_m: float = 0.5
    command_gap_ms: float = 100.0

    def for_metric(self, metric: str) -> float:
        return float(getattr(self, metric))


@dataclass(frozen=True)
class Inject:
    op: str
    target: str | None = None
    args: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class EventSpec:
    type: str
    node: str
    where: dict[str, Any]
    within_ms: float


@dataclass(frozen=True)
class NoEventSpec:
    type: str
    node: str
    for_ms: float


@dataclass(frozen=True)
class RoleSpec:
    roles: dict[str, str]  # node -> role name, or SILENT
    by_ms: float


@dataclass(frozen=True)
class EpochSpec:
    value: int
    relative: bool  # "+1": the plant's epoch at t0 plus value


@dataclass(frozen=True)
class MetricSpec:
    metric: str
    max: float | None  # None: the script's limit


@dataclass(frozen=True)
class FinalStateSpec:
    primary: str | None
    standby: str | None
    epoch: int | None
    all_healthy: bool
    by_ms: float


CheckSpec = EventSpec | NoEventSpec | RoleSpec | EpochSpec | MetricSpec | FinalStateSpec


@dataclass(frozen=True)
class Step:
    id: int | str
    name: str
    requires: dict[str, str]  # primary/standby -> node
    inject: Inject | None
    expect: tuple[CheckSpec, ...]


@dataclass(frozen=True)
class Scenario:
    id: str
    name: str
    steps: tuple[Step, ...]


@dataclass(frozen=True)
class Script:
    name: str
    mode: str  # gauntlet | suite
    stop_on_failure: bool
    settle_s: float
    precondition_timeout_s: float
    step_timeout_s: float
    limits: Limits
    start: dict[str, str]
    scenarios: tuple[Scenario, ...]
    reset_first: bool = True
    reset_after: bool = False
    path: Path | None = None

    @property
    def steps(self) -> tuple[Step, ...]:
        return tuple(s for sc in self.scenarios for s in sc.steps)


def parse_limits(pairs: list[str]) -> dict[str, float]:
    """``["takeover_ms=10"]`` from the command line, checked against the known limits."""
    out = {}
    for pair in pairs:
        name, sep, value = pair.partition("=")
        if not sep or name not in Limits.__dataclass_fields__:
            known = ", ".join(Limits.__dataclass_fields__)
            raise ScenarioError(f"--limit {pair!r}: expected NAME=VALUE with NAME one of {known}")
        try:
            out[name] = _number(float(value), f"--limit {name}")
        except ValueError:
            raise ScenarioError(f"--limit {pair!r}: {value!r} is not a number") from None
    return out


def apply_limits(script: Script, overrides: dict[str, float]) -> Script:
    """The script with some limits replaced, for example to force a failure (docs/07, M3)."""
    if not overrides:
        return script
    return replace(script, limits=replace(script.limits, **overrides))


def _need(d: dict[str, Any], key: str, where: str) -> Any:
    if key not in d:
        raise ScenarioError(f"{where}: missing '{key}'")
    return d[key]


def _keys(d: Any, allowed: set[str], where: str) -> dict[str, Any]:
    if not isinstance(d, dict):
        raise ScenarioError(f"{where}: expected a mapping, got {d!r}")
    for k in d:
        if isinstance(k, bool):
            raise ScenarioError(
                f'{where}: key {k!r} is a YAML boolean; quote it (for example "on")'
            )
        if k not in allowed:
            raise ScenarioError(
                f"{where}: unknown key '{k}' (allowed: {', '.join(sorted(allowed))})"
            )
    return d


def _node(v: Any, where: str, allowed: set[str] = NODE_SPECS) -> str:
    if v not in allowed:
        raise ScenarioError(f"{where}: node must be one of {sorted(allowed)}, got {v!r}")
    return str(v)


def _number(v: Any, where: str) -> float:
    if isinstance(v, bool) or not isinstance(v, int | float) or v < 0:
        raise ScenarioError(f"{where}: expected a non-negative number, got {v!r}")
    return float(v)


def _roles(d: Any, where: str) -> dict[str, str]:
    d = _keys(d or {}, ROLE_KEYS, where)
    out = {k: _node(v, f"{where}.{k}", {"A", "B"}) for k, v in d.items()}
    if len(set(out.values())) != len(out):
        raise ScenarioError(f"{where}: one node cannot hold two roles")
    return out


def parse_check(d: Any, where: str) -> CheckSpec:
    if not isinstance(d, dict):
        raise ScenarioError(f"{where}: expected a mapping")
    if "event" in d:
        d = _keys(d, {"event", "node", "where", "within_ms"}, where)
        w = _keys(d.get("where") or {}, set(map(str, (d.get("where") or {}).keys())), where)
        return EventSpec(
            str(d["event"]),
            _node(d.get("node", "any"), where),
            dict(w),
            _number(_need(d, "within_ms", where), where),
        )
    if "no_event" in d:
        d = _keys(d, {"no_event", "node", "for_ms"}, where)
        return NoEventSpec(
            str(d["no_event"]),
            _node(d.get("node", "any"), where),
            _number(_need(d, "for_ms", where), where),
        )
    if "role" in d:
        d = _keys(d, {"role", "by_ms"}, where)
        roles = _keys(d["role"], {"A", "B"}, where)
        for n, r in roles.items():
            if r not in ROLE_NAMES:
                raise ScenarioError(f"{where}: role for {n} must be one of {sorted(ROLE_NAMES)}")
        return RoleSpec(dict(roles), _number(_need(d, "by_ms", where), where))
    if "epoch" in d:
        d = _keys(d, {"epoch"}, where)
        v = d["epoch"]
        if isinstance(v, str) and v.startswith("+") and v[1:].isdigit():
            return EpochSpec(int(v[1:]), True)
        if isinstance(v, int) and not isinstance(v, bool) and v >= 0:
            return EpochSpec(v, False)
        raise ScenarioError(f"{where}: epoch must be a number or '+N', got {v!r}")
    if "metric" in d:
        d = _keys(d, {"metric", "max"}, where)
        if d["metric"] not in METRICS:
            raise ScenarioError(f"{where}: unknown metric {d['metric']!r}")
        mx = _number(d["max"], where) if "max" in d else None
        return MetricSpec(d["metric"], mx)
    if "final_state" in d:
        d = _keys(d, {"final_state", "by_ms"}, where)
        fs = _keys(d["final_state"], {"primary", "standby", "epoch", "all_healthy"}, where)
        return FinalStateSpec(
            _node(fs["primary"], where, {"A", "B"}) if "primary" in fs else None,
            _node(fs["standby"], where, {"A", "B"}) if "standby" in fs else None,
            int(fs["epoch"]) if "epoch" in fs else None,
            bool(fs.get("all_healthy", False)),
            _number(_need(d, "by_ms", where), where),
        )
    raise ScenarioError(f"{where}: unknown expectation {d!r}")


def parse_inject(d: Any, where: str) -> Inject:
    d = _keys(d, {"op", "target", "ms", "process", "ppm"}, where)
    op = _need(d, "op", where)
    if op not in ALL_OPS:
        raise ScenarioError(f"{where}: unknown op {op!r}")
    target = d.get("target")
    if op in NODE_OPS:
        target = _node(target, f"{where}.target", {"A", "B", "primary", "standby"})
    elif target is not None:
        raise ScenarioError(f"{where}: {op} takes no target")
    args = {k: v for k, v in d.items() if k not in ("op", "target")}
    if op == "delay_cycle":
        args["ms"] = int(_number(_need(d, "ms", where), where))
    if op in ("hang", "crash_loop"):
        _node(_need(d, "process", where), where, {"control", "redundancy", "iogw"})
    return Inject(op, target, args)


def parse_step(d: Any, where: str) -> Step:
    d = _keys(d, {"id", "name", "requires", "inject", "expect"}, where)
    sid = _need(d, "id", where)
    where = f"{where} (step {sid})"
    expect = d.get("expect") or []
    if not isinstance(expect, list):
        raise ScenarioError(f"{where}: expect must be a list")
    return Step(
        sid,
        str(_need(d, "name", where)),
        _roles(d.get("requires"), f"{where}.requires"),
        parse_inject(d["inject"], f"{where}.inject") if d.get("inject") else None,
        tuple(parse_check(c, f"{where}.expect[{i}]") for i, c in enumerate(expect)),
    )


# Parsed scripts by resolved path: ((mtime_ns, size), Script). Scripts are frozen and nothing
# mutates them, so callers can share one.
_loaded: dict[Path, tuple[tuple[int, int], Script]] = {}


def load(path: str | Path) -> Script:
    path = Path(path)
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
        hit = _loaded.get(path.resolve())
        if hit and hit[0] == stamp and hit[1].path == path:
            return hit[1]
        doc = yaml.load(path.read_text(), Loader=_YAML_LOADER)
    except (OSError, yaml.YAMLError) as e:
        raise ScenarioError(f"{path}: {e}") from e
    script = parse(doc, str(path), path)
    _loaded[path.resolve()] = (stamp, script)
    return script


def parse(doc: Any, where: str = "script", path: Path | None = None) -> Script:
    top = {
        "name",
        "mode",
        "stop_on_failure",
        "settle_s",
        "precondition_timeout_s",
        "step_timeout_s",
        "limits",
        "start",
        "steps",
        "scenarios",
        "reset_first",
        "reset_after",
        "description",
    }
    doc = _keys(doc, top, where)
    mode = _need(doc, "mode", where)
    if mode not in ("gauntlet", "suite"):
        raise ScenarioError(f"{where}: mode must be gauntlet or suite")
    limits_d = _keys(doc.get("limits") or {}, set(Limits.__dataclass_fields__), f"{where}.limits")
    limits = Limits(**{k: _number(v, f"{where}.limits.{k}") for k, v in limits_d.items()})
    start = _roles(doc.get("start") or {"primary": "A", "standby": "B"}, f"{where}.start")
    if start != {"primary": "A", "standby": "B"}:
        raise ScenarioError(f"{where}.start: the reset always starts with A primary, B standby")

    if mode == "gauntlet":
        if "scenarios" in doc:
            raise ScenarioError(f"{where}: a gauntlet has 'steps', not 'scenarios'")
        steps = tuple(parse_step(s, where) for s in _need(doc, "steps", where))
        scenarios: tuple[Scenario, ...] = (Scenario(str(doc.get("name", "gauntlet")), "", steps),)
    else:
        if "steps" in doc:
            raise ScenarioError(f"{where}: a suite has 'scenarios', each with 'steps'")
        scenarios = tuple(
            Scenario(
                str(_need(sc, "id", where)),
                str(sc.get("name", sc["id"])),
                tuple(parse_step(s, f"{where} ({sc['id']})") for s in _need(sc, "steps", where)),
            )
            for sc in (
                _keys(s, {"id", "name", "steps"}, where) for s in _need(doc, "scenarios", where)
            )
        )
    ids = [s.id for s in scenarios]
    if len(set(ids)) != len(ids):
        raise ScenarioError(f"{where}: duplicate scenario ids")
    return Script(
        name=str(_need(doc, "name", where)),
        mode=mode,
        stop_on_failure=bool(doc.get("stop_on_failure", mode == "gauntlet")),
        settle_s=_number(doc.get("settle_s", 2.0), where),
        precondition_timeout_s=_number(doc.get("precondition_timeout_s", 5), where),
        step_timeout_s=_number(doc.get("step_timeout_s", 8), where),
        limits=limits,
        start=start,
        scenarios=scenarios,
        reset_first=bool(doc.get("reset_first", True)),
        reset_after=bool(doc.get("reset_after", False)),
        path=path,
    )
