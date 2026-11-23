"""The dashboard server (rig/server.py) against the fake system: HTTP, WebSocket and runs.

Each test starts a real server on a free port and talks to it as the browser does.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import zipfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import pytest
import yaml
from fakes import FakeSystem
from websockets.asyncio.client import ClientConnection, connect
from websockets.exceptions import InvalidStatus

from rig.obs import CommandObs, EventObs
from rig.protocol import CommandResultCode
from rig.server import DashboardServer, Flight

STEP_DEADLINE = {
    "id": 1,
    "name": "One missed deadline",
    "requires": {"primary": "A", "standby": "B"},
    "inject": {"op": "delay_cycle", "target": "primary", "ms": 30},
    "expect": [
        {"event": "deadline_missed", "node": "primary", "within_ms": 100},
        {"metric": "altitude_dev_m", "max": 0.1},
    ],
}
STEP_SILENT = {
    "id": 2,
    "name": "Primary goes silent",
    "requires": {"primary": "A", "standby": "B"},
    "inject": {"op": "freeze_node", "target": "primary"},
    "expect": [
        {"event": "takeover", "node": "standby", "where": {"kind": "detected"}, "within_ms": 300},
        {"metric": "takeover_ms"},
        {"epoch": "+1"},
    ],
}
COMMON = {"settle_s": 0.1, "precondition_timeout_s": 0.5, "step_timeout_s": 1.0}
GAUNTLET = {
    "name": "gauntlet",
    "mode": "gauntlet",
    **COMMON,
    "limits": {"takeover_ms": 200},
    "steps": [STEP_DEADLINE, STEP_SILENT],
}
SUITE = {
    "name": "suite",
    "mode": "suite",
    **COMMON,
    "limits": {"takeover_ms": 200},
    "scenarios": [
        {"id": "missed_deadline", "name": "One missed deadline", "steps": [STEP_DEADLINE]},
        {"id": "primary_silent", "name": "Primary goes silent", "steps": [STEP_SILENT]},
    ],
}


class Browser:
    """A WebSocket client that keeps every message and can wait for a particular one."""

    def __init__(self, ws: ClientConnection) -> None:
        self.ws = ws
        self.seen: list[dict[str, Any]] = []
        self._task = asyncio.create_task(self._read())
        self._new = asyncio.Event()

    async def _read(self) -> None:
        async for text in self.ws:
            self.seen.append(json.loads(text))
            self._new.set()

    async def send(self, **msg: Any) -> None:
        await self.ws.send(json.dumps(msg))

    async def wait(
        self, type_: str, pred: Callable[[dict[str, Any]], bool] = lambda m: True, timeout=8.0
    ) -> dict[str, Any]:
        async def look() -> dict[str, Any]:
            i = 0
            while True:
                while i < len(self.seen):
                    m = self.seen[i]
                    i += 1
                    if m["type"] == type_ and pred(m):
                        return m
                self._new.clear()
                await self._new.wait()

        return await asyncio.wait_for(look(), timeout)

    def of(self, type_: str) -> list[dict[str, Any]]:
        return [m for m in self.seen if m["type"] == type_]


def setup_dirs(tmp_path: Path) -> dict[str, Path]:
    scripts, static, runs = tmp_path / "scenarios", tmp_path / "static", tmp_path / "runs"
    for d in (scripts, static / "js", runs):
        d.mkdir(parents=True)
    (scripts / "gauntlet.yaml").write_text(yaml.safe_dump(GAUNTLET))
    (scripts / "suite.yaml").write_text(yaml.safe_dump(SUITE))
    (static / "index.html").write_text("<!doctype html><title>failover</title>")
    (static / "js" / "app.js").write_text("export const ok = 1;")
    (tmp_path / "secret.txt").write_text("not for the browser")
    return {"scripts_dir": scripts, "static_dir": static, "runs_dir": runs}


def serve(
    tmp_path: Path,
    body: Callable[[DashboardServer, FakeSystem], Awaitable[None]],
    **kwargs: Any,
) -> FakeSystem:
    async def go() -> FakeSystem:
        system = FakeSystem()
        system.start()
        server = DashboardServer(
            system,  # type: ignore[arg-type]
            target="fake",
            bind="127.0.0.1",
            port=0,
            **setup_dirs(tmp_path),
            **kwargs,
        )
        await server.start()
        try:
            await body(server, system)
        finally:
            await server.close()
            system.close()
        return system

    return asyncio.run(go())


async def http_get(port: int, path: str) -> tuple[int, dict[str, str], bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(f"GET {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
    await writer.drain()
    data = await reader.read()
    writer.close()
    head, _, body = data.partition(b"\r\n\r\n")
    lines = head.decode().split("\r\n")
    headers = dict(line.split(": ", 1) for line in lines[1:])
    return int(lines[0].split()[1]), headers, body


def ws_url(server: DashboardServer) -> str:
    return f"ws://127.0.0.1:{server.port}/ws"


def test_static_files_and_what_is_refused(tmp_path: Path) -> None:
    async def body(server: DashboardServer, system: FakeSystem) -> None:
        status, headers, page = await http_get(server.port, "/")
        assert status == 200 and headers["Content-Type"].startswith("text/html")
        assert b"failover" in page
        status, headers, _ = await http_get(server.port, "/js/app.js?v=1")
        assert status == 200 and headers["Content-Type"].startswith("text/javascript")
        for path in ("/missing.css", "/../secret.txt", "/%2e%2e/secret.txt", "/.hidden"):
            status, _, _ = await http_get(server.port, path)
            assert status == 404, path

    serve(tmp_path, body)


def test_hello_gives_scripts_snapshot_and_altitude(tmp_path: Path) -> None:
    async def body(server: DashboardServer, system: FakeSystem) -> None:
        await asyncio.sleep(0.3)  # let the fake nodes publish a few cycles
        async with connect(ws_url(server)) as ws:
            b = Browser(ws)
            scripts = await b.wait("scripts")
            assert set(scripts["scripts"]) == {"gauntlet", "suite"}
            assert "demo_baseline" in scripts["errors"]  # not in this test's scenarios dir
            assert scripts["scripts"]["suite"]["scenarios"][1]["level_tag"] == "L3"
            assert [r["n"] for r in scripts["ladder"]] == ["L0", "L1", "L2", "L3"]
            alt = await b.wait("altitude")
            assert alt["replace"] is True and alt["samples"]
            snap = await b.wait("snapshot")
            assert snap["nodes"]["A"]["role"] == "PRIMARY" and snap["nodes"]["A"]["alive"]
            assert snap["nodes"]["B"]["role"] == "STANDBY"
            assert snap["plant"]["owner"] == "A" and snap["plant"]["target_m"] == 10.0
            assert snap["link"]["state"] == "ok" and snap["run"]["status"] == "idle"
            # Then 10 snapshots a second.
            n = len(b.of("snapshot"))
            await asyncio.sleep(0.55)
            assert len(b.of("snapshot")) - n >= 4

    serve(tmp_path, body)


def test_websocket_from_another_origin_is_refused(tmp_path: Path) -> None:
    async def body(server: DashboardServer, system: FakeSystem) -> None:
        with pytest.raises(InvalidStatus) as e:
            async with connect(ws_url(server), origin="http://elsewhere.example"):  # type: ignore[arg-type]
                pass
        assert e.value.response.status_code == 403

    serve(tmp_path, body)


def test_running_the_gauntlet_from_the_browser(tmp_path: Path) -> None:
    async def body(server: DashboardServer, system: FakeSystem) -> None:
        async with connect(ws_url(server)) as ws:
            b = Browser(ws)
            await b.send(type="run", script="gauntlet")
            running = await b.wait("snapshot", lambda m: m["run"]["status"] == "running")
            assert running["run"]["steps_total"] == 2
            await b.send(type="run", script="gauntlet")
            busy = await b.wait("notice")
            assert busy["level"] == "error" and "in progress" in busy["text"]
            done = await b.wait("run_update", lambda m: m["state"] in ("passed", "failed"))
            assert done["state"] == "passed", done
            # Stories come once story_after_ms has passed since each step's t0.
            told = await b.wait(
                "run_update", lambda m: all(st["story"] for st in m["scenarios"][0]["steps"])
            )
            s1, s2 = told["scenarios"][0]["steps"]
            assert "".join(x[0] for x in s1["story"]).startswith("Node A missed one deadline")
            assert "".join(x[0] for x in s2["story"]).startswith("Node A went silent at 0 ms")
            assert [c["state"] for c in s2["checks"]] == ["passed"] * 3
            rec = await b.wait("cycle_record")
            assert rec["step"] == 2 and rec["summary"]["kind"] == "detected"
            assert rec["summary"]["survivor"] == "B" and len(rec["bins"]) == 11
            snap = await b.wait("snapshot", lambda m: m["run"]["status"] == "passed")
            assert snap["run"]["checks_passed"] == snap["run"]["checks_total"] == 5
            totals = snap["flight"]["totals"]
            assert totals["handovers"] == 1 and totals["longest_gap_ms"] > 0
            assert snap["flight"]["owner"][-1][1:] == ["B", 2]
            events = [m["event"]["type"] for m in b.of("event")]
            assert "step_started" in events and "takeover" in events
            assert all("rx_ns" in m["event"] for m in b.of("event"))
            # A browser that connects now gets the run, its records and recent events.
            async with connect(ws_url(server)) as ws2:
                late = Browser(ws2)
                await late.wait("snapshot")
                assert late.of("run_update")[0]["state"] == "passed"
                assert late.of("cycle_record")[0]["step"] == 2
                assert len(late.of("event")) > 5

    serve(tmp_path, body)


def test_forced_failure_stops_the_gauntlet_and_offers_the_record(tmp_path: Path) -> None:
    """docs/07, M3: the stopped-on-failure state, forced with a takeover_ms limit of 10."""

    async def body(server: DashboardServer, system: FakeSystem) -> None:
        async with connect(ws_url(server)) as ws:
            b = Browser(ws)
            await b.send(type="run", script="gauntlet")
            done = await b.wait("run_update", lambda m: m["state"] in ("passed", "failed"))
            assert done["state"] == "failed"
            step = done["scenarios"][0]["steps"][1]
            assert step["state"] == "failed" and step["message"].startswith("takeover_ms ≤ 10")
            failed = [c for c in step["checks"] if c["state"] == "failed"]
            assert failed[0]["limit"] == 10 and "within 10 ms" in failed[0]["message"]
            assert done["limits"]["takeover_ms"] == 10
            # The step failed 10 ms in; its grid and sentence still show the takeover after.
            rec = await b.wait("cycle_record")
            assert rec["summary"]["takeover_ms"] > 10
            told = await b.wait("run_update", lambda m: m["scenarios"][0]["steps"][1]["story"])
            assert "took command at +" in "".join(
                x[0] for x in told["scenarios"][0]["steps"][1]["story"]
            )
            # While the rig keeps recording after the failure, the record is not offered yet.
            assert done["record_url"] is None or not done["finishing"]
            busy = await b.wait("snapshot", lambda m: m["run"].get("finishing"))
            assert busy["run"]["status"] == "failed" and busy["run"]["record_url"] is None
            written = await b.wait("run_update", lambda m: m["record_url"])
            assert written["run_id"] == done["run_id"] and not written["finishing"]
            status, headers, data = await http_get(server.port, written["record_url"])
            assert status == 200 and headers["Content-Type"] == "application/zip"
            names = zipfile.ZipFile(io.BytesIO(data)).namelist()
            assert any(n.endswith("/results.json") for n in names)
            assert any(n.endswith("/summary.md") for n in names)
            status, _, _ = await http_get(server.port, "/runs/nope.zip")
            assert status == 404
            # The flight goes on recording for a moment, so the late takeover is counted.
            snap = await b.wait("snapshot", lambda m: m["flight"] and m["flight"]["end_ns"])
            assert snap["flight"]["totals"]["handovers"] == 1

    serve(tmp_path, body, limits={"takeover_ms": 10})


def test_one_scenario_from_the_suite(tmp_path: Path) -> None:
    async def body(server: DashboardServer, system: FakeSystem) -> None:
        async with connect(ws_url(server)) as ws:
            b = Browser(ws)
            await b.send(type="run_scenario", scenario="no_such_thing")
            assert "No scenario" in (await b.wait("notice"))["text"]
            await b.send(type="run_scenario", scenario="primary_silent")
            done = await b.wait("run_update", lambda m: m["state"] in ("passed", "failed"))
            assert done["state"] == "passed" and done["mode"] == "suite"
            assert [sc["id"] for sc in done["scenarios"]] == ["primary_silent"]
            rec = await b.wait("cycle_record")
            assert rec["scenario"] == "primary_silent"

    system = serve(tmp_path, body)
    assert ("delay_cycle", "A") not in system.injected


def test_pause_resume_stop_and_reset(tmp_path: Path) -> None:
    async def body(server: DashboardServer, system: FakeSystem) -> None:
        async with connect(ws_url(server)) as ws:
            b = Browser(ws)
            await b.send(type="run", script="gauntlet")
            await b.send(type="pause_after_step")
            paused = await b.wait("snapshot", lambda m: m["run"]["status"] == "paused")
            assert paused["run"]["steps_passed"] <= 1
            await b.send(type="resume")
            await b.wait("snapshot", lambda m: m["run"]["status"] == "running")
            await b.send(type="stop_and_reset")
            stopped = await b.wait("run_update", lambda m: m["state"] == "stopped")
            assert stopped["state"] == "stopped"
            info = await b.wait("notice", lambda m: m["text"].startswith("Both nodes are reset"))
            assert info["level"] == "info"
            snap = await b.wait("snapshot", lambda m: m["run"]["status"] == "stopped")
            assert snap["nodes"]["A"]["role"] == "PRIMARY"

    system = serve(tmp_path, body)
    assert [op for op, _ in system.injected].count("soft_reset") >= 4  # the run's, then ours


def test_recover_resumes_a_frozen_node_first(tmp_path: Path) -> None:
    async def body(server: DashboardServer, system: FakeSystem) -> None:
        async with connect(ws_url(server)) as ws:
            b = Browser(ws)
            await b.wait("snapshot")
            await system.inject("freeze_node", "B")
            server.nodes["B"].frozen = True  # the fake does not publish inject events
            await b.send(type="recover", node="B")
            await b.send(type="recover", node="C")
            assert "No node" in (await b.wait("notice"))["text"]
            await b.send(type="hello")
            assert (
                "Unknown message type"
                in (await b.wait("notice", lambda m: "type" in m["text"]))["text"]
            )
            await b.ws.send("not json")
            await b.wait("notice", lambda m: "JSON" in m["text"])

    system = serve(tmp_path, body)
    assert system.injected[-2:] == [("resume_node", "B"), ("recover", "B")]


def test_flight_measures_a_gap_that_began_before_it_started() -> None:
    """A fault right after the reset: the gap runs from the command before the flight."""
    ms = 1_000_000

    def accepted(t: int, node: str) -> CommandObs:
        return CommandObs(t * ms, node, 0, 1, CommandResultCode.ACCEPTED, node, 1)

    f = Flight(1000 * ms, 10.0, last_accept_ns=995 * ms)
    f.on_obs(EventObs(1001 * ms, "rig", "step_started", {}), "s1")
    f.on_obs(accepted(1093, "B"), "s1")
    f.on_obs(accepted(1113, "B"), "s1")
    assert f.to_dict(0.5)["totals"]["longest_gap_ms"] == 98


def test_an_origin_allowed_by_name_may_connect_others_still_may_not(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """A reverse proxy (Cloud Shell's Web Preview) reaches the server under another name."""
    preview = "https://8080-cs-1234.cs-us-west1-ijlt.cloudshell.dev"

    async def body(server: DashboardServer, system: FakeSystem) -> None:
        async with connect(ws_url(server), origin=preview) as ws:  # type: ignore[arg-type]
            assert (await Browser(ws).wait("scripts"))["type"] == "scripts"
        with pytest.raises(InvalidStatus) as e:
            async with connect(ws_url(server), origin="https://elsewhere.example"):  # type: ignore[arg-type]
                pass
        assert e.value.response.status_code == 403

    with caplog.at_level(logging.WARNING):
        serve(tmp_path, body, allow_origins=[preview.upper() + "/"])  # normalized
    refusals = [r for r in caplog.records if r.name == "rig.server"]
    assert len(refusals) == 1
    assert "--allow-origin https://elsewhere.example" in refusals[0].getMessage()


def test_plain_page_requests_log_no_handshake_tracebacks(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    async def body(server: DashboardServer, system: FakeSystem) -> None:
        for path in ("/", "/js/app.js", "/missing"):
            await http_get(server.port, path)
        await asyncio.sleep(0.1)

    with caplog.at_level(logging.DEBUG):
        serve(tmp_path, body)
    assert not [r for r in caplog.records if "opening handshake failed" in r.getMessage()]
