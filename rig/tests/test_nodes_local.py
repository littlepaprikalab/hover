"""End to end on Linux: the real node processes (node/posix glue) against the real rig.

A short script through the runner: reset, freeze the primary, wake it as a stale primary, cut
and restore the link. It takes a few seconds; the full suite and gauntlet run with ``make e2e``.
Skipped if the nodes do not build.
"""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest

from rig.hosts import ROOT, LocalNodes, build_local_nodes
from rig.runner import Runner
from rig.scenario import parse
from rig.system import local_system

SCRIPT = {
    "name": "smoke",
    "mode": "gauntlet",
    "settle_s": 0.3,
    "precondition_timeout_s": 3,
    "step_timeout_s": 3,
    "steps": [
        {
            "id": 1,
            "name": "Primary goes silent",
            "requires": {"primary": "A", "standby": "B"},
            "inject": {"op": "freeze_node", "target": "primary"},
            "expect": [
                {"event": "takeover", "node": "B", "where": {"kind": "detected"}, "within_ms": 500},
                {"metric": "takeover_ms", "max": 250},
                {"role": {"B": "PRIMARY", "A": "SILENT"}, "by_ms": 1000},
                {"epoch": 2},
                {"metric": "altitude_dev_m", "max": 0.3},
            ],
        },
        {
            "id": 2,
            "name": "Stale primary wakes up",
            "requires": {"primary": "B"},
            "inject": {"op": "resume_node", "target": "A"},
            "expect": [
                {"event": "stand_down", "node": "A", "within_ms": 500},
                {"role": {"A": "STANDBY", "B": "PRIMARY"}, "by_ms": 1000},
                {"epoch": 2},
            ],
        },
        {
            "id": 3,
            "name": "Cut the link",
            "requires": {"primary": "B", "standby": "A"},
            "inject": {"op": "cut_link"},
            "expect": [
                {"event": "peer_link_lost", "node": "A", "where": {"on": True}, "within_ms": 500},
                {"no_event": "takeover", "node": "any", "for_ms": 500},
            ],
        },
        {
            "id": 4,
            "name": "Restore the link",
            "requires": {"primary": "B", "standby": "A"},
            "inject": {"op": "restore_link"},
            "expect": [
                {"event": "peer_link_lost", "node": "A", "where": {"on": False}, "within_ms": 500},
                {
                    "final_state": {
                        "primary": "B",
                        "standby": "A",
                        "epoch": 2,
                        "all_healthy": True,
                    },
                    "by_ms": 1000,
                },
            ],
        },
    ],
}


@pytest.fixture(scope="module")
def built() -> None:
    if err := build_local_nodes():
        pytest.skip(f"node build failed: {err[-500:]}")


def test_failover_end_to_end(built: None, tmp_path: Path) -> None:
    async def go() -> dict:
        system, nodes = local_system()
        await system.start()
        nodes.log_dir = tmp_path
        try:
            nodes.start("A")
            nodes.start("B")
            return await Runner(system, parse(SCRIPT), "local", tmp_path).run()
        finally:
            nodes.stop_all()
            system.close()

    results = asyncio.run(go())
    steps = results["scenarios"][0]["steps"]
    assert results["state"] == "passed", json.dumps(results["scenarios"], indent=1)
    takeover = next(c for c in steps[0]["checks"] if c["text"].startswith("takeover_ms"))
    assert takeover["measured"] > 40  # three missed heartbeats cannot be faster
    assert (tmp_path / "summary.md").read_text().startswith("# smoke: PASSED (4/4")


def test_health_clears_a_crash_loop_flag_left_behind(built: None, tmp_path: Path) -> None:
    """A crash-loop flag outlives process restarts, not the node software: health removes it when
    it starts, so a flag left by an interrupted run cannot keep a process down for good."""
    conf = (ROOT / "target" / "node-a.local.conf").read_text()
    (tmp_path / "node-a.local.conf").write_text(conf + f"state_dir = {tmp_path}\n")
    flag = tmp_path / "hover-A-crashloop-redundancy"
    flag.touch()
    nodes = LocalNodes(conf_dir=tmp_path)
    nodes.start("A")
    try:
        deadline = time.monotonic() + 3
        while flag.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert not flag.exists()
    finally:
        nodes.stop_all()
