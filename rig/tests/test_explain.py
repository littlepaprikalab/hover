"""What the dashboard says before a run (rig/explain.py), from the real scenario scripts."""

from __future__ import annotations

from pathlib import Path

from rig.explain import script_info
from rig.scenario import load

SCENARIOS = Path(__file__).resolve().parents[1] / "scenarios"


def info(name: str) -> dict:
    return script_info(load(SCENARIOS / f"{name}.yaml"), name)


def test_gauntlet_steps_name_their_targets_and_outcomes() -> None:
    steps = info("gauntlet")["scenarios"][0]["steps"]
    assert len(steps) == 10
    s3, s7, s9 = steps[2], steps[6], steps[8]
    assert s3["target"] == "primary · A" and s7["target"] == "primary · B"
    assert s9["target"] == "link" and s9["run_label"] == "Cut the link"
    assert s3["outcome"] == "Node A gives up command; Node B takes over (planned); epoch 2"
    assert s7["does"].startswith("Freezes Node B completely")
    texts = [e["text"] for e in s7["expect"]]
    assert texts[0] == "Node A counts 3 missed heartbeats and takes over within 500 ms"
    assert texts[1] == "New primary's first command within 100 ms"
    assert [e["unit"] for e in s7["expect"]] == ["at_ms", "ms", "at_ms", "epoch"]
    assert [e["short"] for e in s7["expect"]] == ["takeover", "takeover", "roles", "epoch"]
    assert [e["short"] for e in steps[4]["expect"]] == ["warned", "quiet", "dip"]


def test_suite_scenarios_carry_their_ladder_level() -> None:
    scs = {sc["id"]: sc for sc in info("suite")["scenarios"]}
    tags = {k: v["level_tag"] for k, v in scs.items()}
    assert tags == {
        "missed_deadline": "L0",
        "control_hang": "L1",
        "control_crash_loop": "L2",
        "primary_silent": "L3",
        "standby_silent": "none",
        "stale_primary": "L3",
        "link_cut": "split",
    }
    assert scs["control_hang"]["run_label"] == "Run on Node A"
    assert "Split brain" in scs["link_cut"]["ladder_note"]
    assert scs["stale_primary"]["does"].count("Then:") == 1


def test_limits_feed_the_metric_phrases() -> None:
    sc = info("suite")["scenarios"][3]
    assert sc["id"] == "primary_silent"
    assert "within 100 ms" in sc["steps"][0]["expect"][1]["text"]
    baseline = info("demo_baseline")["scenarios"][0]
    assert baseline["level_tag"] == "demo"
    assert baseline["steps"][1]["expect"][0]["text"] == "The drone hits the ground within 3 s"
