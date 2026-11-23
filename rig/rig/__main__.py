"""Command line (run from the rig/ directory).

    python -m rig local                          plant, rig and two local nodes; Ctrl-C to stop
    python -m rig local --run gauntlet suite     ...and run scripts, then stop
    python -m rig run gauntlet                   run a script against the QEMU nodes
    python -m rig check scenarios/*.yaml         validate scripts without running them

Scripts are paths, or names in rig/scenarios/. Exit status 0 means every script passed.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import sys
from pathlib import Path
from typing import Any

from rig import __version__
from rig.hosts import ROOT, build_local_nodes
from rig.records import new_run_dir
from rig.runner import Runner
from rig.scenario import ScenarioError, Script, load
from rig.system import System, local_system, qemu_system

SCENARIOS = ROOT / "rig" / "scenarios"


def find_script(name: str) -> Path:
    p = Path(name)
    if p.exists():
        return p
    for cand in (SCENARIOS / name, SCENARIOS / f"{name}.yaml"):
        if cand.exists():
            return cand
    raise ScenarioError(f"no script {name!r} (looked in {SCENARIOS})")


class ConsoleReporter:
    """Prints one line per step as it finishes."""

    def __init__(self) -> None:
        self.seen: dict[tuple[str, Any], str] = {}

    def __call__(self, results: dict[str, Any]) -> None:
        for sc in results["scenarios"]:
            for st in sc["steps"]:
                key = (sc["id"], st["id"])
                if st["state"] in ("passed", "failed") and self.seen.get(key) != st["state"]:
                    self.seen[key] = st["state"]
                    mark = "PASS" if st["state"] == "passed" else "FAIL"
                    where = f"{sc['id']} / " if results["mode"] == "suite" else ""
                    print(f"  {mark}  {where}step {st['id']}: {st['name']}", flush=True)
                    if st["state"] == "failed":
                        print(f"        {st['message']}", flush=True)
            key = (sc["id"], "scenario")
            if (
                sc["state"] == "failed"
                and sc["message"].startswith("reset")
                and key not in self.seen
            ):
                self.seen[key] = "failed"
                print(f"  FAIL  {sc['id']}: {sc['message']}", flush=True)


async def run_scripts(system: System, scripts: list[Script], target: str) -> bool:
    ok = True
    for script in scripts:
        run_dir = new_run_dir(script.name)
        print(f"{script.name}: running ({script.mode}), records in {run_dir}", flush=True)
        results = await Runner(system, script, target, run_dir, ConsoleReporter()).run()
        print(f"{script.name}: {results['state'].upper()}", flush=True)
        ok = ok and results["state"] == "passed"
    return ok


async def cmd_local(scripts: list[Script], build: bool) -> int:
    if build:
        if err := build_local_nodes():
            print(f"node build failed:\n{err}", file=sys.stderr)
            return 2
    system, nodes = local_system()
    try:
        await system.start()
    except OSError as e:
        print(f"cannot open rig ports ({e}); is another rig running?", file=sys.stderr)
        system.close()
        return 2
    log_dir = new_run_dir("local-nodes")
    nodes.log_dir = log_dir
    for n in ("A", "B"):
        nodes.start(n)
    print(f"local mode: nodes started (stderr logs in {log_dir})", flush=True)
    try:
        if scripts:
            return 0 if await run_scripts(system, scripts, "local") else 1
        while True:  # no scripts: report the state once a second until Ctrl-C
            await asyncio.sleep(1)
            alt = system.view.plant.altitude_m if system.view.plant else float("nan")
            print(f"{system.view.describe(system.clock())}, altitude {alt:.3f} m", flush=True)
    finally:
        nodes.stop_all()
        system.close()


async def cmd_run(scripts: list[Script]) -> int:
    system = qemu_system()
    await system.start()
    try:
        return 0 if await run_scripts(system, scripts, "qemu") else 1
    finally:
        system.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m rig", description="Test rig for the hover failover kit."
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="cmd")
    p = sub.add_parser("local", help="run the plant, the rig and two local (Linux) nodes")
    p.add_argument("--run", nargs="+", default=[], metavar="SCRIPT", help="scripts to run")
    p.add_argument("--no-build", action="store_true", help="do not rebuild the nodes first")
    p = sub.add_parser("run", help="run scripts against the QEMU nodes")
    p.add_argument("scripts", nargs="+", metavar="SCRIPT")
    p = sub.add_parser("check", help="validate scripts")
    p.add_argument("scripts", nargs="+", metavar="SCRIPT")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd is None:
        parser.print_help()
        return 0
    try:
        names = args.run if args.cmd == "local" else args.scripts
        scripts = [load(find_script(s)) for s in names]
    except ScenarioError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.cmd == "check":
        for s in scripts:
            print(f"{s.path}: ok ({s.mode}, {len(s.scenarios)} scenarios, {len(s.steps)} steps)")
        return 0
    with contextlib.suppress(KeyboardInterrupt):
        if args.cmd == "local":
            return asyncio.run(cmd_local(scripts, not args.no_build))
        return asyncio.run(cmd_run(scripts))
    return 130


if __name__ == "__main__":
    sys.exit(main())
