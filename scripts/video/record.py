#!/usr/bin/env python3
"""Record the demo video's footage (docs/video/script.md) from a running rig.

Drives the dashboard in headless Chromium and captures what it shows (Chrome's screencast,
1920×1080 JPEG frames, each stamped on arrival), while a second WebSocket connection to the
rig logs the run's events so assemble.py can cut to them. Also renders the cards (title,
terminal, code, results) and the captions. See scripts/video/README.md.

    python3 scripts/video/record.py --out video --node-shell "ssh node-a" --runs runs

Takes, in order: console (the system row and the recovery ladder), baseline (no failover:
the drone falls), gauntlet (paused after each narrated step for as long as its narration),
then the cards and captions. --only picks some of them.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import websockets
import yaml
from playwright.async_api import Browser, Page, async_playwright

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plan as P  # noqa: E402

ROOT = P.ROOT
TAKES = ("console", "baseline", "gauntlet", "cards", "captions")
QNX_APIS = [
    "name_attach",
    "name_open",
    "MsgReceive",
    "MsgReply",
    "MsgSend",
    "MsgSendPulse",
    "MsgRegisterEvent",
    "TimerTimeout",
    "timer_create",
    "ionotify",
    "posix_spawn",
    "posix_spawnattr_setflags",
    "posix_spawnattr_setschedpolicy",
    "posix_spawnattr_setschedparam",
    "pthread_setschedparam",
    "SCHED_FIFO",
    "POSIX_SPAWN_SETSCHEDULER",
]
PROCS = "health|control|redundancy|iogw|faultd"
CAPTION_ZONE = 240  # px at the bottom of the frame that the label and subtitles may cover
SPEEDS = (2, 3, 4, 5, 6, 8, 10, 12, 16)  # speed badges; assemble.py rounds up to one of these


def log(msg: str) -> None:
    print(f"[record {time.strftime('%H:%M:%S')}] {msg}", flush=True)


# ----- capture ------------------------------------------------------------------------------


class Screencast:
    """Chrome's screencast of one page: a JPEG per new frame, stamped when it arrives."""

    def __init__(self, page: Page, folder: Path, quality: int) -> None:
        self.page, self.dir, self.quality = page, folder, quality
        self.frames: list[tuple[float, str]] = []
        self.cdp: Any = None

    async def start(self) -> float:
        (self.dir / "frames").mkdir(parents=True, exist_ok=True)
        self.cdp = await self.page.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", self._frame)
        await self.cdp.send(
            "Page.startScreencast",
            {
                "format": "jpeg",
                "quality": self.quality,
                "maxWidth": P.WIDTH,
                "maxHeight": P.HEIGHT,
                "everyNthFrame": 1,
            },
        )
        return time.monotonic()

    def _frame(self, p: dict) -> None:
        t = time.monotonic()
        name = f"frames/{len(self.frames) + 1:06d}.jpg"
        (self.dir / name).write_bytes(base64.b64decode(p["data"]))
        self.frames.append((t, name))
        asyncio.ensure_future(
            self.cdp.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
        )

    async def stop(self) -> None:
        await asyncio.sleep(0.3)
        await self.cdp.send("Page.stopScreencast")
        await asyncio.sleep(0.2)


class Rig:
    """Our own connection to the rig: the latest snapshot and run, and every event."""

    def __init__(self, url: str) -> None:
        self.ws_url = re.sub(r"^http", "ws", url.rstrip("/")) + "/ws"
        self.snap: dict = {}
        self.run: dict | None = None
        self.records: list[dict] = []
        self.events: list[tuple[float, dict]] = []
        self.queue: asyncio.Queue[tuple[float, dict]] = asyncio.Queue()
        self.ws: Any = None

    async def connect(self) -> None:
        self.ws = await websockets.connect(self.ws_url, max_size=None)
        asyncio.ensure_future(self._read())
        await self.wait(lambda: bool(self.snap), 10, "the rig's first snapshot")

    async def _read(self) -> None:
        async for raw in self.ws:
            t = time.monotonic()
            m = json.loads(raw)
            kind = m.get("type")
            if kind == "snapshot":
                self.snap = m
            elif kind == "run_update":
                if not self.run or self.run.get("run_id") != m.get("run_id"):
                    self.records = []
                self.run = m
            elif kind == "cycle_record":
                self.records.append(m)
                self.queue.put_nowait(
                    (t, {"node": "rig", "type": "cycle_record", "step": m.get("step")})
                )
            elif kind == "event":
                self.events.append((t, m["event"]))
                self.queue.put_nowait((t, m["event"]))

    async def send(self, msg: dict) -> None:
        await self.ws.send(json.dumps(msg))

    async def wait(self, pred: Callable[[], bool], timeout: float, what: str) -> None:
        end = time.monotonic() + timeout
        while not pred():
            if time.monotonic() > end:
                raise TimeoutError(f"timed out waiting for {what}")
            await asyncio.sleep(0.05)

    def status(self) -> str:
        return (self.snap.get("run") or {}).get("status") or "idle"

    def ready(self) -> bool:
        run = self.snap.get("run") or {}
        nodes = self.snap.get("nodes") or {}
        return (
            run.get("status") not in ("running", "paused", "resetting")
            and not run.get("finishing")
            and all((nodes.get(n) or {}).get("alive") for n in "AB")
        )

    def drain(self) -> None:
        while not self.queue.empty():
            self.queue.get_nowait()


def measured(run: dict | None, step: int | None, prefix: str) -> float | None:
    """A check's measured value from a run_update, by the start of its text."""
    for sc in (run or {}).get("scenarios", []):
        for st in sc.get("steps", []):
            if step is not None and st.get("id") != step:
                continue
            for c in st.get("checks", []):
                if c.get("text", "").startswith(prefix) and c.get("measured") is not None:
                    return float(c["measured"])
    return None


class Recorder:
    def __init__(self, args: argparse.Namespace, browser: Browser, rig: Rig) -> None:
        self.args, self.browser, self.rig = args, browser, rig
        self.out = Path(args.out)
        self.plan = P.Plan()
        self.facts: dict = self._load("facts.json")

    def _load(self, name: str) -> dict:
        f = self.out / name
        return json.loads(f.read_text()) if f.exists() else {}

    def _save_facts(self) -> None:
        (self.out / "facts.json").write_text(json.dumps(self.facts, indent=1) + "\n")

    async def page(self, hash_: str) -> Page:
        """The dashboard at 1920×1080, zoomed (CSS zoom keeps the frames sharp: Chrome's
        screencast captures CSS pixels, so a device scale factor would not help)."""
        ctx = await self.browser.new_context(
            viewport={"width": P.WIDTH, "height": P.HEIGHT}, device_scale_factor=1
        )
        await ctx.add_init_script(
            f"try {{ localStorage.setItem('hover.skin', {json.dumps(self.args.skin)}) }}"
            " catch (e) {}\n"
            "document.addEventListener('DOMContentLoaded', () => {"
            f" document.documentElement.style.zoom = '{self.args.zoom}'; }});"
        )
        page = await ctx.new_page()
        await page.goto(f"{self.args.url.rstrip('/')}/#/{hash_}")
        await page.wait_for_function("document.fonts.status === 'loaded'")
        await page.wait_for_timeout(1500)
        return page

    def take_dir(self, name: str) -> Path:
        d = self.out / "takes" / name
        if d.exists():
            for f in d.glob("frames/*.jpg"):
                f.unlink()
        d.mkdir(parents=True, exist_ok=True)
        return d

    def save_take(
        self, d: Path, cast: Screencast, t0: float, marks: dict, extra: dict | None = None
    ) -> None:
        rel = lambda t: round(t - t0, 4)  # noqa: E731
        take = {
            "t0": t0,
            "frames": [[rel(t), f] for t, f in cast.frames],
            "marks": {k: rel(v) for k, v in marks.items()},
            "events": [[rel(t), e] for t, e in self.rig.events if t >= t0 - 1],
            **(extra or {}),
        }
        (d / "take.json").write_text(json.dumps(take) + "\n")
        log(
            f"{d.name}: {len(cast.frames)} frames, {take['frames'][-1][0] if cast.frames else 0:.1f} s"  # noqa: E501
        )

    async def until_ready(self, timeout: float = 120) -> None:
        await self.rig.wait(
            self.rig.ready, timeout, "the rig to be ready (both nodes alive, no run)"
        )

    async def scroll(
        self, page: Page, js_target: str, block: str = "end", pad: int = CAPTION_ZONE
    ) -> None:
        """Scroll smoothly so an element is in view (block: start, center, end) or to the top.
        With block "end", the element's bottom stops `pad` px above the bottom of the frame,
        clear of the captions."""
        await page.evaluate(
            """([sel, block, pad]) => {
                 if (sel === 'top') { window.scrollTo({top: 0, behavior: 'smooth'}); return; }
                 const el = typeof sel === 'string' ? document.querySelector(sel) : null;
                 if (!el) return;
                 const r = el.getBoundingClientRect(), vh = window.innerHeight;
                 const off = block === 'start' ? r.top - pad
                   : block === 'center' ? r.top + r.height / 2 - vh / 2 : r.bottom + pad - vh;
                 const y = window.scrollY + off;
                 window.scrollTo({top: Math.max(0, y), behavior: 'smooth'});
               }""",
            [js_target, block, pad],
        )

    # ----- console: the system row, then the recovery ladder ------------------------------

    async def console(self) -> None:
        await self.until_ready()
        page = await self.page("console")
        d = self.take_dir("console")
        idea = self.plan.beat("idea")
        parts = {name: (a, b) for name, a, b in P.idea_parts(self.plan)}
        sys_len = parts["system"][1] - parts["system"][0]
        lad_from, lad_to = parts["ladder"]
        clicks = P.ladder_clicks(self.plan)
        cast = Screencast(page, d, self.args.quality)
        t0 = await cast.start()
        marks = {"system_from": t0 + 1.0}
        await asyncio.sleep(1.0 + sys_len + 0.5)
        # Start the ladder with no rung lit: pick a scenario outside the ladder, then scroll.
        await page.locator(".picker .pick", has_text="Standby goes silent").first.click()
        await self.scroll(page, ".ladder", "end")
        await asyncio.sleep(1.5)
        marks["ladder_from"] = time.monotonic()
        tags = {}
        for t_beat, tag in clicks:
            await asyncio.sleep(
                max(0.0, marks["ladder_from"] + (t_beat - lad_from) - time.monotonic())
            )
            pick = page.locator(
                ".picker .pick", has=page.locator(".pick-level", has_text=re.compile(f"^{tag}$"))
            ).first
            await pick.click()
            tags[tag] = time.monotonic()
        marks.update({f"pick_{k}": v for k, v in tags.items()})
        await asyncio.sleep(
            max(0.0, marks["ladder_from"] + (lad_to - lad_from) + 1.0 - time.monotonic())
        )
        await cast.stop()
        self.save_take(d, cast, t0, marks, {"beat": idea.id})
        await page.context.close()

    # ----- baseline: no failover, the drone falls ------------------------------------------

    async def baseline(self) -> None:
        for take in range(1, self.args.takes + 1):
            if await self.baseline_take():
                return
            log(f"baseline take {take}: the drone did not crash; trying again")
        raise RuntimeError(f"no baseline demo with a crash in {self.args.takes} takes")

    async def baseline_take(self) -> bool:
        await self.until_ready()
        page = await self.page("console")
        d = self.take_dir("baseline")
        self.rig.drain()
        cast = Screencast(page, d, self.args.quality)
        t0 = await cast.start()
        marks: dict[str, float] = {}
        await asyncio.sleep(
            self.plan.beat("baseline").dur + 1.0
        )  # calm flight, for the start of the beat
        marks["run"] = time.monotonic()
        await self.rig.send({"type": "run_scenario", "scenario": "baseline_no_failover"})
        freezes: list[float] = []
        end = time.monotonic() + 90
        while time.monotonic() < end:
            try:
                t, e = await asyncio.wait_for(self.rig.queue.get(), 0.5)
            except TimeoutError:
                continue
            if (
                e.get("node") == "rig"
                and e.get("type") == "reset_done"
                and "run" in marks
                and not freezes
            ):
                marks["reset_done"] = t
            if (
                e.get("node") == "rig"
                and e.get("type") == "inject"
                and e.get("op") == "freeze_node"
            ):
                freezes.append(t)
                marks["freeze_standby" if len(freezes) == 1 else "freeze_primary"] = t
            if e.get("type") == "plant_crashed" or (
                e.get("node") == "rig" and e.get("type") == "crashed"
            ):
                marks.setdefault("crash", t)
            if (
                e.get("node") == "rig"
                and e.get("type") == "reset_started"
                and "freeze_primary" in marks
            ):
                marks.setdefault(
                    "reset_after", t
                )  # the demo resets itself: the edit holds the crash
            if e.get("node") == "rig" and e.get("type") == "run_finished":
                marks["finished"] = t
                break
        if "crash" not in marks and (self.rig.snap.get("plant") or {}).get("crashed"):
            marks["crash"] = time.monotonic()
        await asyncio.sleep(1.0)
        await cast.stop()
        at_ms = measured(self.rig.run, 2, "plant_crashed")
        self.facts["ground_s"] = round(at_ms / 1000, 1) if at_ms is not None else None
        self._save_facts()
        self.save_take(
            d, cast, t0, marks, {"beat": "baseline", "state": (self.rig.run or {}).get("state")}
        )
        await page.context.close()
        await self.until_ready(180)  # the demo resets both nodes after itself
        return "freeze_primary" in marks and "crash" in marks and self.facts["ground_s"] is not None

    # ----- gauntlet ------------------------------------------------------------------------

    async def gauntlet(self) -> None:
        for take in range(1, self.args.takes + 1):
            state = await self.gauntlet_take(take)
            if state == "passed":
                return
            log(
                f"gauntlet take {take}: {state}; resetting both nodes"
                + (" and trying again" if take < self.args.takes else "")
            )
            await self.rig.send({"type": "stop_and_reset"})
            await asyncio.sleep(2)
            await self.until_ready(180)
        raise RuntimeError(f"no passing gauntlet in {self.args.takes} takes")

    async def gauntlet_take(self, take: int) -> str:
        await self.until_ready()
        page = await self.page("scenarios")
        await page.locator(".segmented button[data-mode=gauntlet]").click()
        await page.wait_for_timeout(600)
        d = self.take_dir("gauntlet")
        holds = P.gauntlet_holds(self.plan)
        self.rig.drain()
        cast = Screencast(page, d, self.args.quality)
        t0 = await cast.start()
        marks: dict[str, float] = {}
        await asyncio.sleep(6.0)  # the start of the gauntlet's first beat, before the click
        await page.locator("button.btn.go", has_text="Run the gauntlet").click()
        marks["click"] = time.monotonic()
        resume_at: tuple[int, float] | None = None
        step = 0
        end = time.monotonic() + 600
        state = "unknown"
        while time.monotonic() < end:
            if resume_at and time.monotonic() >= resume_at[1]:
                await self.rig.send({"type": "resume"})
                marks[f"r{resume_at[0]}"] = time.monotonic()
                resume_at = None
            try:
                t, e = await asyncio.wait_for(self.rig.queue.get(), 0.05)
            except TimeoutError:
                continue
            if e.get("node") != "rig":
                continue
            kind = e.get("type")
            if kind == "reset_done" and "s1" not in marks:
                marks["reset_done"] = t
            elif kind == "step_started":
                n = step = int(e.get("step"))
                marks[f"s{n}"] = t
                view = P.STEP_VIEW.get(n, "top")
                await self.scroll(
                    page, "top" if view == "top" else f".steps > li:nth-child({n})", "end"
                )
                if n in holds:
                    await self.rig.send({"type": "pause_after_step"})
            elif kind == "inject" and step:
                marks.setdefault(f"i{step}", t)
            elif kind == "run_paused" and step:
                marks[f"p{step}"] = t
                resume_at = (step, marks[f"s{step}"] + holds.get(step, 0.0))
            elif kind == "run_finished":
                marks["end"] = t
                state = e.get("state") or (self.rig.run or {}).get("state") or "unknown"
                break
        await self.scroll(page, "top")
        await asyncio.sleep(5.0)
        await self.rig.wait(
            lambda: (self.rig.run or {}).get("state") in ("passed", "failed", "stopped"),
            30,
            "the run's verdict",
        )
        state = (self.rig.run or {}).get("state", state)
        await cast.stop()
        run = self.rig.run or {}
        steps = [st for sc in run.get("scenarios", []) for st in sc.get("steps", [])]
        self.facts.update(
            {
                "restart_ms": measured(run, 2, "restart_ms"),
                "takeover_ms": measured(run, 7, "takeover_ms"),
                "gauntlet_passed": sum(st.get("state") == "passed" for st in steps),
                "gauntlet_run": run.get("run_id"),
                "gauntlet_take": take,
            }
        )
        self._save_facts()
        self.save_take(
            d, cast, t0, marks, {"beat": "gauntlet", "state": state, "run_id": run.get("run_id")}
        )
        await page.context.close()
        return state

    # ----- cards ---------------------------------------------------------------------------

    async def card(
        self, name: str, kind: str, data: dict, schedule: list[dict], seconds: float
    ) -> None:
        ctx = await self.browser.new_context(
            viewport={"width": P.WIDTH, "height": P.HEIGHT}, device_scale_factor=1
        )
        card = {
            "kind": kind,
            "skin": self.args.skin,
            "preview": self.preview,
            "data": data,
            "schedule": schedule,
        }
        await ctx.add_init_script(f"window.CARD = {json.dumps(card)};")
        page = await ctx.new_page()
        await page.goto((P.CARDS / "index.html").as_uri())
        await page.evaluate("window.cardReady")
        d = self.take_dir(name)
        cast = Screencast(page, d, self.args.quality)
        t0 = await cast.start()
        await page.evaluate("window.startCard()")
        await asyncio.sleep(seconds)
        # Nudge one last frame so the take reaches its full length.
        await page.evaluate("document.body.style.outline = '0px solid transparent'")
        await cast.stop()
        self.save_take(d, cast, t0, {"start": t0}, {"card": kind})
        await ctx.close()

    @property
    def preview(self) -> bool:
        return not self.args.node_shell

    def terminal_commands(self) -> list[dict]:
        if self.args.node_shell:
            shell = self.args.node_shell
            cmds = [f"{shell} uname -a", f"{shell} 'pidin -F \"%N %p %J\"' | grep -E '{PROCS}'"]
        else:  # local preview: say what it is
            cmds = ["uname -a", f"ps -o comm,cls,rtprio -C {PROCS.replace('|', ',')}"]
        out = []
        for c in cmds:
            r = subprocess.run(["bash", "-c", c], capture_output=True, text=True, timeout=30)
            lines = (r.stdout or r.stderr).rstrip("\n").splitlines()
            out.append({"cmd": c, "out": lines[:14]})
            log(f"$ {c}\n" + "\n".join(lines[:14]))
        m = re.search(r"\bQNX \S+ (\d+\.\d+\.\d+)", "\n".join(out[0]["out"]))
        self.facts["qnx_version"] = m.group(1) if m else None
        self._save_facts()
        return out

    def excerpt(self, path: str, ranges: list[tuple[str, str]], tag: str = "") -> dict:
        """Rows of a source file between anchor lines (first line containing each text)."""
        lines = (ROOT / path).read_text().splitlines()

        def find(text: str, after: int = 0) -> int:
            for i in range(after, len(lines)):
                if text in lines[i]:
                    return i
            raise ValueError(f"{text!r} not found in {path}")

        rows: list[dict] = []
        for a, b in ranges:
            i = find(a)
            j = find(b, i)
            if rows:
                rows.append({"no": None, "text": "    ⋮"})
            rows += [{"no": k + 1, "text": lines[k]} for k in range(i, j + 1)]
        return {"path": path, "tag": tag, "rows": rows}

    def code_sets(self) -> list[dict]:
        return [
            {
                "panes": [
                    self.excerpt(
                        "node/qnx/glue.c",
                        [(" * QNX 8.0 glue", " * Process priorities and spawning")],
                        "QNX native IPC",
                    )
                ]
            },
            {
                "panes": [
                    self.excerpt(
                        "node/health/main.c",
                        [("static void restart(", "fo_health_exited(h, p")],
                        "health restarts one task",
                    ),
                    self.excerpt(
                        "node/qnx/spawn.c",
                        [
                            ("pid_t fo_spawn(", "pid_t fo_spawn("),
                            ("int r = posix_spawnattr_setflags", "return r ? -1 : pid;"),
                        ],
                        "QNX spawn, real-time priority",
                    ),
                ]
            },
            {
                "panes": [
                    self.excerpt(
                        "node/control/main.c",
                        [("uint32_t elapsed_ms", "fo_conn_drop(&health);")],
                        "control checks in",
                    ),
                    self.excerpt(
                        "node/qnx/glue.c",
                        [
                            ("int fo_conn_pulse(", "return MsgSendPulse("),
                            ("rcvid_t rcvid = MsgReceive(", "rcvid_t rcvid = MsgReceive("),
                        ],
                        "QNX pulses",
                    ),
                ]
            },
        ]

    def results_data(self) -> dict:
        """The QNX record so far, from the run records (docs/04): streaks, totals, takeovers."""
        sys.path.insert(0, str(ROOT / "rig"))
        from rig.scenario import Limits  # noqa: E402

        runs = []
        for folder in self.args.runs:
            for f in sorted(Path(folder).glob("*/results.json")):
                try:
                    r = json.loads(f.read_text())
                except (OSError, json.JSONDecodeError):
                    continue
                if r.get("target") == "local" and not self.preview:
                    continue
                runs.append((f.parent.name, r))
        runs.sort(key=lambda x: x[0])
        out: dict[str, Any] = {}
        excluded = 0
        takeovers: list[float] = []
        for script in ("suite", "gauntlet"):
            spec = (
                yaml.safe_load((ROOT / f"rig/scenarios/{script}.yaml").read_text()).get("limits")
                or {}
            )
            std = {**vars(Limits()), **{k: float(v) for k, v in spec.items()}}
            seq = []
            for _name, r in runs:
                if r.get("script") != script or r.get("state") not in ("passed", "failed"):
                    continue
                if any(
                    abs(float(r.get("limits", {}).get(k, v)) - v) > 1e-9 for k, v in std.items()
                ):
                    excluded += 1  # run with --limit overrides, e.g. the forced-failure demo
                    continue
                seq.append(r["state"] == "passed")
                for sc in r.get("scenarios", []):
                    for st in sc.get("steps", []):
                        for c in st.get("checks", []):
                            if (
                                c.get("text", "").startswith("takeover_ms")
                                and c.get("measured") is not None
                            ):
                                takeovers.append(float(c["measured"]))
            streak = best = 0
            for ok in seq:
                streak = streak + 1 if ok else 0
                best = max(best, streak)
            out[script] = {"runs": len(seq), "passed": sum(seq), "streak": best}
        dates = sorted({n[:8] for n, _ in runs})
        out["takeover"] = {
            "n": len(takeovers),
            "min": min(takeovers, default=None),
            "max": max(takeovers, default=None),
        }
        out["excluded"] = excluded
        out["dates"] = [dates[0], dates[-1]] if dates else []
        return out

    async def cards(self) -> None:
        p = self.plan
        idea = dict((n, (a, b)) for n, a, b in P.idea_parts(p))
        await self.card(
            "card_title",
            "title",
            {
                "tagline": "a failover kit for QNX 8.0",
                "small": "Two flight computers, one drone, no lost commands",
            },
            [],
            idea["title"][1] + 0.6,
        )
        cmds = self.terminal_commands()
        host = socket.gethostname().split(".")[0]
        await self.card(
            "card_terminal",
            "terminal",
            {"title": f"{host}: terminal", "prompt": f"{host}:~$ "},
            P.terminal_schedule(p, cmds),
            p.beat("terminal").dur + 0.6,
        )
        await self.card(
            "card_code",
            "code",
            {"apis": QNX_APIS, "sets": self.code_sets()},
            P.code_schedule(p),
            p.beat("why").dur + 0.6,
        )
        res = self.results_data()
        self.facts["results"] = res
        self._save_facts()
        t = res["takeover"]
        to_range = f"{t['min']:.0f}–{t['max']:.0f} ms" if t["min"] is not None else "—"
        where = "on QNX" if not self.preview else "in local preview"
        dates = res["dates"]
        span = (
            f"{dates[0][:4]}-{dates[0][4:6]}-{dates[0][6:]}"
            + (
                f" to {dates[1][:4]}-{dates[1][4:6]}-{dates[1][6:]}"
                if dates and dates[1] != dates[0]
                else ""
            )
            if dates
            else ""
        )
        data = {
            "heading": "On QNX 8.0" if not self.preview else "Local preview (Linux nodes)",
            "tiles": [
                {
                    "key": "suite",
                    "lab": "Test suite",
                    "big": f"{res['suite']['streak']} in a row",
                    "sub": f"{res['suite']['passed']} of {res['suite']['runs']} runs passed {where}",  # noqa: E501
                },
                {
                    "key": "gauntlet",
                    "lab": "Gauntlet",
                    "big": f"{res['gauntlet']['streak']} in a row",
                    "sub": f"{res['gauntlet']['passed']} of {res['gauntlet']['runs']} runs passed {where}",  # noqa: E501
                },
                {
                    "key": "takeover",
                    "lab": "Detected takeover",
                    "big": to_range,
                    "sub": f"{t['n']} takeovers, limit 100 ms",
                },
            ],
            "repo": "github.com/littlepaprikalab/hover",
            "repo_note": "code · run records · build instructions",
            "note": f"From the run records{', ' + span if span else ''}"
            + (
                f"; {res['excluded']} runs with tightened limits left out"
                if res["excluded"]
                else ""
            )
            + ".",
            "closing": {
                "tagline": "Keep flying when a computer fails.",
                "repo": "github.com/littlepaprikalab/hover",
            },
        }
        await self.card(
            "card_results", "results", data, P.results_schedule(p), p.beat("results").dur + 0.6
        )

    # ----- captions: PNGs on a clear background -------------------------------------------

    async def png(self, card: dict, selector: str, path: Path) -> dict:
        """A caption, badge or label as a PNG of just that element, and where it sits."""
        ctx = await self.browser.new_context(
            viewport={"width": P.WIDTH, "height": P.HEIGHT}, device_scale_factor=1
        )
        await ctx.add_init_script(f"window.CARD = {json.dumps({'skin': self.args.skin, **card})};")
        page = await ctx.new_page()
        await page.goto((P.CARDS / "index.html").as_uri())
        await page.evaluate("window.cardReady")
        el = page.locator(selector)
        box = await el.bounding_box()
        await el.screenshot(path=str(path), omit_background=True)
        await ctx.close()
        return {"x": round(box["x"]), "y": round(box["y"])}

    async def captions(self) -> None:
        d = self.out / "captions"
        d.mkdir(parents=True, exist_ok=True)
        index = []
        for i, (beat, a, b, text) in enumerate(P.captions(self.plan, self.facts), 1):
            name = f"cap{i:02d}.png"
            at = await self.png({"kind": "caption", "data": {"text": text}}, ".cap", d / name)
            index.append(
                {"beat": beat, "from": a, "to": b, "text": text, "file": f"captions/{name}", **at}
            )
        badges = {}
        for k in SPEEDS:
            badges[str(k)] = {
                "file": f"captions/speed{k}.png",
                **await self.png(
                    {"kind": "badge", "data": {"text": f"×{k} speed"}},
                    ".badge",
                    d / f"speed{k}.png",
                ),
            }
        label = {
            "file": "captions/preview.png",
            **await self.png(
                {"kind": "blank", "preview": True, "data": {}}, "#preview", d / "preview.png"
            ),
        }
        karaoke = await self.karaoke(d)
        (d / "captions.json").write_text(
            json.dumps(
                {"captions": index, "speed": badges, "preview": label, "karaoke": karaoke},
                indent=1,
                ensure_ascii=False,
            )
            + "\n"
        )
        log(f"captions: {len(index)}, karaoke frames: {len(karaoke['frames'])}")

    async def karaoke(self, d: Path) -> dict:
        """The subtitles, one PNG per spoken word: the phrase, with the word being said lit."""
        kd = d / "karaoke"
        kd.mkdir(exist_ok=True)
        for f in kd.glob("*.png"):
            f.unlink()
        ctx = await self.browser.new_context(
            viewport={"width": P.WIDTH, "height": P.HEIGHT}, device_scale_factor=1
        )
        card = {"skin": self.args.skin, "kind": "karaoke", "data": {}}
        await ctx.add_init_script(f"window.CARD = {json.dumps(card)};")
        page = await ctx.new_page()
        await page.goto((P.CARDS / "index.html").as_uri())
        await page.evaluate("window.cardReady")
        band = page.locator(".kara-wrap")
        phrases = P.phrases(self.plan)
        frames = []
        for n, f in enumerate(P.karaoke_frames(self.plan), 1):
            words = [w["text"] for w in phrases[f["phrase"]]["words"]]
            await page.evaluate("([w, k]) => window.setKaraoke(w, k)", [words, f["word"]])
            name = f"karaoke/{n:04d}.png"
            await band.screenshot(path=str(d / name), omit_background=True)
            frames.append({"start": f["start"], "end": f["end"], "file": f"captions/{name}"})
        await page.evaluate("window.setKaraoke([], -1)")
        await band.screenshot(path=str(kd / "blank.png"), omit_background=True)
        box = await band.bounding_box()
        await ctx.close()
        return {
            "x": round(box["x"]),
            "y": round(box["y"]),
            "blank": "captions/karaoke/blank.png",
            "frames": frames,
        }


async def main(args: argparse.Namespace) -> None:
    only = set(args.only.split(",")) if args.only else set(TAKES)
    if unknown := only - set(TAKES):
        sys.exit(f"--only: unknown {', '.join(sorted(unknown))}; choose from {', '.join(TAKES)}")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.nice:
        os.nice(args.nice)  # Chromium inherits it: the nodes and the rig come first
    rig = Rig(args.url)
    if only & {"console", "baseline", "gauntlet"}:
        await rig.connect()
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            executable_path=args.chrome or None,
            args=["--hide-scrollbars", "--force-color-profile=srgb"],
        )
        rec = Recorder(args, browser, rig)
        (out / "recording.json").write_text(
            json.dumps(
                {
                    "url": args.url,
                    "skin": args.skin,
                    "zoom": args.zoom,
                    "preview": rec.preview,
                    "node_shell": args.node_shell,
                },
                indent=1,
            )
            + "\n"
        )
        for name in TAKES:
            if name in only:
                log(f"take: {name}")
                await getattr(rec, name)()
        await browser.close()
    log(f"done: {out}/")


def cli(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument(
        "--url", default="http://localhost:8080", help="the rig's dashboard (default %(default)s)"
    )
    ap.add_argument("--out", default="video", help="output folder (default %(default)s)")
    ap.add_argument("--only", help=f"comma-separated takes: {','.join(TAKES)}")
    ap.add_argument(
        "--node-shell",
        default="",
        help='how to run a command on node A, e.g. "ssh node-a"; '
        "without it the footage says LOCAL PREVIEW",
    )
    ap.add_argument(
        "--runs",
        nargs="*",
        default=[str(ROOT / "runs")],
        help="run record folders for the results card",
    )
    ap.add_argument(
        "--takes",
        type=int,
        default=3,
        help="gauntlet attempts before giving up (default %(default)s)",
    )
    ap.add_argument("--skin", default="chart", choices=["chart", "logbook", "placard"])
    ap.add_argument(
        "--zoom", type=float, default=1.2, help="CSS zoom of the dashboard (default %(default)s)"
    )
    ap.add_argument(
        "--quality", type=int, default=90, help="JPEG quality of the frames (default %(default)s)"
    )
    ap.add_argument(
        "--nice",
        type=int,
        default=10,
        help="lower this process and Chromium's priority by this much (default %(default)s)",
    )
    ap.add_argument(
        "--chrome",
        default=os.environ.get("HOVER_CHROME", ""),
        help="Chromium binary, if Playwright's own is not installed",
    )
    return ap.parse_args(argv)


if __name__ == "__main__":
    args = cli()
    args.node_shell = args.node_shell.strip()
    if args.node_shell:
        shlex.split(args.node_shell)  # fail early on bad quoting
    asyncio.run(main(args))
