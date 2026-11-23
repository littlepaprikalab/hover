"""Scenario scripts: the shipped ones load and match docs/04; mistakes are caught at load time."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from rig import scenario
from rig.scenario import EpochSpec, EventSpec, MetricSpec, ScenarioError

SCENARIOS = Path(__file__).resolve().parents[1] / "scenarios"

# docs/04, "The gauntlet (fixed order)". Changing this order needs the owner's OK (rule 9).
GAUNTLET = [
    (1, "One missed deadline", "delay_cycle"),
    (2, "Control task hangs", "hang"),
    (3, "Control task keeps crashing", "crash_loop"),
    (4, "Recover Node A", "recover"),
    (5, "Standby goes silent", "freeze_node"),
    (6, "Recover Node A", "resume_node"),
    (7, "Primary goes silent", "freeze_node"),
    (8, "Stale primary wakes up", "resume_node"),
    (9, "Cut the link", "cut_link"),
    (10, "Restore the link", "restore_link"),
]

# docs/04, "Scenario catalogue", without the demo-only baseline.
SUITE_IDS = [
    "missed_deadline",
    "control_hang",
    "control_crash_loop",
    "primary_silent",
    "standby_silent",
    "stale_primary",
    "link_cut",
]


def test_gauntlet_matches_the_spec() -> None:
    s = scenario.load(SCENARIOS / "gauntlet.yaml")
    assert s.mode == "gauntlet" and s.stop_on_failure and s.reset_first
    assert [(st.id, st.name, st.inject.op) for st in s.steps] == GAUNTLET
    assert s.limits.takeover_ms == 100
    step7 = s.steps[6]
    assert step7.inject.target == "primary"
    assert EventSpec("takeover", "A", {"kind": "detected", "peer_misses": 3}, 500) in step7.expect
    assert MetricSpec("takeover_ms", None) in step7.expect
    assert EpochSpec(3, False) in step7.expect


def test_suite_and_baseline_match_the_catalogue() -> None:
    suite = scenario.load(SCENARIOS / "suite.yaml")
    assert suite.mode == "suite" and not suite.stop_on_failure
    assert [sc.id for sc in suite.scenarios] == SUITE_IDS
    demo = scenario.load(SCENARIOS / "demo_baseline.yaml")
    assert [sc.id for sc in demo.scenarios] == ["baseline_no_failover"]
    assert demo.reset_after and demo.settle_s == 0


def gauntlet(**step) -> dict:
    base = {"id": 1, "name": "x", "inject": {"op": "cut_link"}, "expect": []}
    base.update(step)
    return {"name": "t", "mode": "gauntlet", "steps": [base]}


@pytest.mark.parametrize(
    "doc, message",
    [
        (gauntlet(inject={"op": "explode"}), "unknown op"),
        (gauntlet(inject={"op": "hang", "target": "primary"}), "missing 'process'"),
        (gauntlet(inject={"op": "freeze_node", "target": "C"}), "node must be one of"),
        (gauntlet(inject={"op": "cut_link", "target": "A"}), "takes no target"),
        (gauntlet(expect=[{"event": "x", "node": "A"}]), "missing 'within_ms'"),
        (gauntlet(expect=[{"metric": "speed"}]), "unknown metric"),
        (gauntlet(expect=[{"role": {"A": "BOSS"}, "by_ms": 1}]), "role for A"),
        (gauntlet(expect=[{"epoch": "two"}]), "epoch must be"),
        (gauntlet(expect=[{"wat": 1}]), "unknown expectation"),
        (gauntlet(requires={"primary": "A", "standby": "A"}), "two roles"),
        (gauntlet(colour="red"), "unknown key 'colour'"),
        ({"name": "t", "mode": "gauntlet", "start": {"primary": "B"}, "steps": []}, "start"),
        ({"name": "t", "mode": "suite", "steps": []}, "a suite has 'scenarios'"),
        ({"name": "t", "mode": "relay"}, "mode must be"),
    ],
)
def test_mistakes_are_caught_at_load_time(doc: dict, message: str) -> None:
    with pytest.raises(ScenarioError, match=message):
        scenario.parse(doc)


def test_unquoted_on_is_rejected_with_a_hint() -> None:
    doc = yaml.safe_load(
        "name: t\nmode: gauntlet\nsteps:\n- {id: 1, name: x, expect: "
        "[{event: no_standby, node: B, where: {on: false}, within_ms: 10}]}\n"
    )
    with pytest.raises(ScenarioError, match="quote it"):
        scenario.parse(doc)


def test_relative_epoch() -> None:
    s = scenario.parse(gauntlet(expect=[{"epoch": "+1"}]))
    assert s.steps[0].expect == (EpochSpec(1, True),)


def test_load_parses_a_script_again_only_when_it_changes(tmp_path: Path) -> None:
    """The dashboard loads every script on each connect, on the plant's event loop."""
    path = tmp_path / "t.yaml"
    path.write_text(yaml.safe_dump({**gauntlet(), "name": "first"}))
    first = scenario.load(path)
    assert scenario.load(path) is first
    path.write_text(yaml.safe_dump({**gauntlet(), "name": "second, edited"}))
    assert scenario.load(path).name == "second, edited"
    path.write_text("name: [unclosed\n")
    with pytest.raises(ScenarioError, match="t.yaml"):
        scenario.load(path)
