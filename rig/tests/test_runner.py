"""The scenario runner against a fake system (tests/fakes.py): no nodes, no sockets.

That is enough to test the runner's lifecycle: reset, preconditions, injection, checks,
settle, pause, stop and continue.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from fakes import FakeSystem

from rig.protocol import Role
from rig.runner import Runner
from rig.scenario import parse

SCRIPT = {
    "name": "mini",
    "mode": "gauntlet",
    "settle_s": 0.1,
    "precondition_timeout_s": 0.5,
    "step_timeout_s": 1.0,
    "steps": [
        {
            "id": 1,
            "name": "One missed deadline",
            "requires": {"primary": "A", "standby": "B"},
            "inject": {"op": "delay_cycle", "target": "primary", "ms": 30},
            "expect": [
                {"event": "deadline_missed", "node": "primary", "within_ms": 100},
                {"no_event": "role_change", "node": "any", "for_ms": 100},
                {"metric": "altitude_dev_m", "max": 0.1},
            ],
        },
        {
            "id": 2,
            "name": "Primary goes silent",
            "requires": {"primary": "A", "standby": "B"},
            "inject": {"op": "freeze_node", "target": "primary"},
            "expect": [
                {
                    "event": "takeover",
                    "node": "standby",
                    "where": {"kind": "detected"},
                    "within_ms": 300,
                },
                {"metric": "takeover_ms", "max": 200},
                {"role": {"B": "PRIMARY", "A": "SILENT"}, "by_ms": 500},
                {"epoch": "+1"},
            ],
        },
    ],
}


def run(script: dict, tmp_path: Path | None = None, **fake: Any) -> tuple[dict, FakeSystem]:
    async def go() -> tuple[dict, FakeSystem]:
        system = FakeSystem(**fake)
        system.start()
        try:
            runner = Runner(system, parse(script), "fake", tmp_path)  # type: ignore[arg-type]
            return await runner.run(), system
        finally:
            system.close()

    return asyncio.run(go())


def ops(system: FakeSystem, op: str) -> int:
    return sum(o == op for o, _ in system.injected)


def test_gauntlet_passes_and_writes_records(tmp_path: Path) -> None:
    results, system = run(SCRIPT, tmp_path)
    steps = results["scenarios"][0]["steps"]
    assert results["state"] == "passed", steps
    assert [s["state"] for s in steps] == ["passed", "passed"]
    assert steps[1]["targets"] == {"primary": "A", "standby": "B"}
    takeover = next(c for c in steps[1]["checks"] if c["text"].startswith("takeover_ms"))
    assert 55 <= takeover["measured"] <= 200
    # One reset before step 1, and none at the end.
    assert ops(system, "soft_reset") == 2 and ops(system, "cut_link") == 1
    for name in (
        "events.jsonl",
        "heartbeats.csv",
        "plant.csv",
        "commands.csv",
        "results.json",
        "summary.md",
    ):
        assert (tmp_path / name).exists(), name
    assert json.loads((tmp_path / "results.json").read_text())["state"] == "passed"
    summary = (tmp_path / "summary.md").read_text()
    assert summary.startswith("# mini: PASSED (2/2 steps passed)")
    assert "| 2 | Primary goes silent | passed |" in summary
    rig_events = [
        json.loads(line)["type"]
        for line in (tmp_path / "events.jsonl").open()
        if '"node": "rig"' in line
    ]
    assert rig_events[0] == "run_started" and rig_events[-1] == "run_finished"
    assert "reset_done" in rig_events and rig_events.count("step_passed") == 2


def test_gauntlet_stops_at_the_first_failure() -> None:
    script = json.loads(json.dumps(SCRIPT))
    script["steps"][0]["expect"].append({"event": "never_happens", "node": "A", "within_ms": 50})
    results, system = run(script)
    steps = results["scenarios"][0]["steps"]
    assert results["state"] == "failed"
    assert steps[0]["state"] == "failed" and "never_happens" in steps[0]["message"]
    assert steps[1]["state"] == "pending"
    assert ops(system, "freeze_node") == 0  # nothing more injected
    assert ops(system, "soft_reset") == 2  # and no reset after the failure


def test_suite_resets_before_each_scenario_and_carries_on() -> None:
    steps = SCRIPT["steps"]
    bad = json.loads(json.dumps(steps[0]))
    bad["expect"] = [{"event": "never_happens", "node": "A", "within_ms": 50}]
    script = {
        **{k: v for k, v in SCRIPT.items() if k != "steps"},
        "mode": "suite",
        "scenarios": [
            {"id": "broken", "steps": [bad]},
            {"id": "primary_silent", "steps": [steps[1]]},
        ],
    }
    results, system = run(script)
    assert [sc["state"] for sc in results["scenarios"]] == ["failed", "passed"]
    assert results["state"] == "failed"
    assert ops(system, "soft_reset") == 4


def test_precondition_failure_says_what_it_found() -> None:
    script = json.loads(json.dumps(SCRIPT))
    script["steps"][0]["requires"] = {"primary": "B"}
    results, system = run(script)
    step = results["scenarios"][0]["steps"][0]
    assert step["state"] == "failed"
    assert step["message"].startswith("precondition: expected B PRIMARY (healthy); found A PRIMARY")
    assert ops(system, "delay_cycle") == 0


def test_a_fault_the_node_rejects_fails_the_step() -> None:
    results, _ = run(SCRIPT, fail_ops={"delay_cycle": "control unreachable"})
    step = results["scenarios"][0]["steps"][0]
    assert step["state"] == "failed"
    assert step["message"] == "inject delay_cycle: control unreachable"


def test_reset_resets_a_silent_node_and_resends_while_faultd_does_not_answer() -> None:
    """A node whose redundancy was given up after a crash loop sends no heartbeats, so the
    reset cannot wait for them; and a faultd that does not answer gets the reset again."""

    async def go() -> tuple[dict, FakeSystem]:
        system = FakeSystem(no_reply={"A": 2})
        system.nodes["A"].update(role=Role.BOOT)  # alive, but no redundancy: no heartbeats
        system.rig = replace(system.rig, reset_silent_wait_s=0.2)
        system.start()
        try:
            results = await Runner(system, parse(SCRIPT), "fake").run()  # type: ignore[arg-type]
            return results, system
        finally:
            system.close()

    results, system = asyncio.run(go())
    assert results["state"] == "passed", results["scenarios"][0]["message"]
    assert system.injected.count(("soft_reset", "A")) == 3
    assert system.injected.count(("soft_reset", "B")) == 1


def test_a_failed_reset_fails_the_scenario() -> None:
    results, system = run(SCRIPT, fail_ops={"soft_reset": "health unreachable"})
    sc = results["scenarios"][0]
    assert sc["state"] == "failed" and sc["message"].startswith("reset failed: soft_reset")
    assert ops(system, "delay_cycle") == 0
    # The reset had cut the link; it must not leave it cut.
    assert ops(system, "cut_link") == 1 and ops(system, "restore_link") == 1
    assert system.injected.index(("restore_link", None)) > system.injected.index(("cut_link", None))


@pytest.mark.parametrize("limit, state", [(200, "passed"), (10, "failed")])
def test_forcing_a_failure_with_a_tight_limit(limit: int, state: str) -> None:
    """docs/07, M3: the stopped-on-failure state is shown by setting takeover_ms to 10."""
    script = json.loads(json.dumps(SCRIPT))
    script["steps"] = script["steps"][1:]
    script["limits"] = {"takeover_ms": limit}
    script["steps"][0]["expect"][1] = {"metric": "takeover_ms"}
    results, _ = run(script)
    assert results["state"] == state


def test_pause_holds_before_the_next_step_and_resume_carries_on() -> None:
    async def go() -> tuple[dict, list[bool]]:
        system = FakeSystem()
        system.start()
        paused_seen: list[bool] = []

        def on_update(results: dict) -> None:
            paused_seen.append(results["paused"])

        try:
            runner = Runner(system, parse(SCRIPT), "fake", None, on_update)  # type: ignore[arg-type]
            runner.pause()
            task = asyncio.create_task(runner.run())
            while not runner.results["paused"]:
                await asyncio.sleep(0.01)
            # Paused before step 1: nothing injected yet, however long we wait.
            await asyncio.sleep(0.2)
            assert ops(system, "delay_cycle") == 0
            runner.resume()
            return await task, paused_seen
        finally:
            system.close()

    results, paused_seen = asyncio.run(go())
    assert results["state"] == "passed" and results["paused"] is False
    assert True in paused_seen


def test_stop_cancels_the_run_and_marks_it_stopped(tmp_path: Path) -> None:
    async def go() -> tuple[dict, FakeSystem]:
        system = FakeSystem()
        system.start()
        try:
            runner = Runner(system, parse(SCRIPT), "fake", tmp_path)  # type: ignore[arg-type]
            task = asyncio.create_task(runner.run())
            while ops(system, "delay_cycle") == 0:
                await asyncio.sleep(0.01)
            runner.stop()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return runner.results, system
        finally:
            system.close()

    results, system = asyncio.run(go())
    assert results["state"] == "stopped"
    step = results["scenarios"][0]["steps"][0]
    assert step["state"] == "failed" and step["message"] == "stopped by request"
    assert ops(system, "freeze_node") == 0
    assert json.loads((tmp_path / "results.json").read_text())["state"] == "stopped"


def failing_at_the_takeover() -> dict:
    """Step 2 fails 10 ms in; the fake standby takes over 60 ms in, after the verdict."""
    script = json.loads(json.dumps(SCRIPT))
    script["steps"][1]["expect"] = [{"metric": "takeover_ms", "max": 10}]
    return script


def test_a_gauntlet_stopped_on_failure_keeps_recording_what_followed(tmp_path: Path) -> None:
    seen: list[str] = []

    async def go() -> tuple[dict, float]:
        system = FakeSystem()
        system.start()
        try:
            runner = Runner(
                system,  # type: ignore[arg-type]
                parse(failing_at_the_takeover()),
                "fake",
                tmp_path,
                lambda r: seen.append(r["state"]),
            )
            t = time.monotonic()
            results = await runner.run()
            return results, time.monotonic() - t
        finally:
            system.close()

    results, took = asyncio.run(go())
    assert results["state"] == "failed"
    assert seen.count("failed") >= 2  # announced at the verdict, and again once written
    events = [json.loads(line) for line in (tmp_path / "events.jsonl").open()]
    failed = next(e["rx_ns"] for e in events if e["type"] == "step_failed")
    after = [e["type"] for e in events if e["rx_ns"] > failed]
    assert "takeover" in after  # what the standby did after the check failed is on record
    assert [e["type"] for e in events].count("run_finished") == 1
    assert took >= 0.3
    assert json.loads((tmp_path / "results.json").read_text())["state"] == "failed"


def test_cancelling_while_recording_after_a_failure_keeps_the_verdict(tmp_path: Path) -> None:
    async def go() -> dict:
        system = FakeSystem()
        system.start()
        try:
            runner = Runner(system, parse(failing_at_the_takeover()), "fake", tmp_path)  # type: ignore[arg-type]
            task = asyncio.create_task(runner.run())
            while runner.results["state"] != "failed":
                await asyncio.sleep(0.01)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            return runner.results
        finally:
            system.close()

    results = asyncio.run(go())
    assert results["state"] == "failed"
    assert json.loads((tmp_path / "results.json").read_text())["state"] == "failed"


def test_records_name_the_script_relative_to_the_repository() -> None:
    from rig.records import ROOT
    from rig.scenario import load

    script = load(ROOT / "rig" / "scenarios" / "gauntlet.yaml")
    runner = Runner(FakeSystem(), script, "fake")  # type: ignore[arg-type]
    assert runner.results["path"] == "rig/scenarios/gauntlet.yaml"


def test_summary_says_a_failure_once_and_marks_unchecked_checks() -> None:
    from rig.records import summary_markdown

    message = "takeover_ms ≤ 10: no command under a new epoch within 10 ms"
    step = {
        "id": 7,
        "name": "Primary goes silent",
        "state": "failed",
        "message": message,
        "checks": [
            {"text": "takeover on A", "state": "pending", "measured": None, "message": ""},
            {
                "text": "takeover_ms ≤ 10",
                "state": "failed",
                "measured": None,
                "message": "no command under a new epoch within 10 ms",
            },
        ],
    }
    results = {
        "script": "gauntlet",
        "state": "failed",
        "started_utc": "2026-11-23T09:10:03Z",
        "target": "qemu",
        "path": "rig/scenarios/gauntlet.yaml",
        "mode": "gauntlet",
        "scenarios": [{"id": "gauntlet", "name": "", "steps": [step]}],
    }
    row = next(line for line in summary_markdown(results).splitlines() if line.startswith("| 7 "))
    assert row.count("no command under a new epoch within 10 ms") == 1
    assert "· takeover on A (not checked)" in row
