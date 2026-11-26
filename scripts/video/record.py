#!/usr/bin/env python3
"""Record the demo video's footage (docs/video/script.md) from a running rig.

Drives the dashboard in headless Chromium and captures what it shows (Chrome's screencast,
1920×1080 JPEG frames, each stamped on arrival), while a second WebSocket connection to the
rig logs the run's events so assemble.py can cut to them. Also renders the cards (title,
terminal, code, results) and the captions. See scripts/video/README.md.

    python3 scripts/video/record.py --out video --node-shell "ssh node-a" --runs runs

Takes, in order: console (the system row and the recovery ladder), baseline (no failover:
the drone falls), gauntlet (paused after each narrated step for as long as its narration),
each followed by its drone view, then the cards and captions. --only picks some of them;
--only drones redraws both drone views from the recorded takes, without flying again.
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
TAKES = ("baseline", "gauntlet", "drones", "cards", "captions")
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
CAPTION_ZONE = 290  # subtitles float over the frame's bottom 220 px (275 page px): shots stay above
PIDIN_NOTE = "# health runs at 50; idle, pidin shows the priority of the last message it handled"
SPEEDS = (2, 3, 4, 5, 6, 8, 10, 12, 16)  # speed badges; assemble.py rounds up to one of these


# The camera: frames chosen elements by scaling and moving the whole page with a CSS
# transform (with a transition, so it glides). The page itself is never scrolled, and the
# transform keeps the text sharp, unlike scaling the recorded frames. `bottom` keeps the
# framed elements above the captions.
# Highlights (plan.RINGS): a ring drawn into the page around an element, so it moves with the
# camera. It eases in, holds and fades; quiet enough to guide the eye, not to decorate.
RING_JS = """
window.__ring = (target, ms) => {
  const root = document.documentElement, z = parseFloat(root.style.zoom || '1');
  const grid = () => {
    const t = [...document.querySelectorAll('.panel-title')]
      .find((e) => e.textContent.trim() === 'Handover close-up');
    return t && t.closest('.card');
  };
  let el = null;
  if (target.startsWith('miss:')) {
    const row = [...(grid()?.querySelectorAll('.cgrid-row') || [])]
      .find((r) => /counts misses/.test(r.textContent));
    const sq = [...(row?.querySelectorAll('.sq') || [])]
      .find((q) => q.textContent.trim() === target.slice(5));
    el = sq && sq.closest('.cgrid-cell');
  } else if (target === 'takeover') {
    el = grid()?.querySelectorAll('.col-take');
  } else if (target.startsWith('panel:')) {
    const t = [...document.querySelectorAll('.panel-title')]
      .find((e) => e.textContent.trim() === target.slice(6));
    el = t && t.closest('.card');
  } else {
    el = document.querySelector(target);
  }
  const els = !el ? [] : el instanceof NodeList ? [...el] : [el];
  if (!els.length) return false;
  // Measure without the camera's transform: the ring lives in page coordinates.
  const prev = root.style.transform, tr = root.style.transition;
  root.style.transition = 'none'; root.style.transform = '';
  const rs = els.map((e) => e.getBoundingClientRect());
  root.style.transform = prev; void root.offsetHeight; root.style.transition = tr;
  const pad = 8;
  const x0 = Math.min(...rs.map((r) => r.left)) - pad, y0 = Math.min(...rs.map((r) => r.top)) - pad;
  const x1 = Math.max(...rs.map((r) => r.right)) + pad;
  const y1 = Math.max(...rs.map((r) => r.bottom)) + pad;
  const ring = document.createElement('div');
  Object.assign(ring.style, {
    position: 'absolute', left: `${x0 / z}px`, top: `${y0 / z}px`,
    width: `${(x1 - x0) / z}px`, height: `${(y1 - y0) / z}px`,
    border: '4px solid __RING__', borderRadius: '14px', zIndex: 9999, pointerEvents: 'none',
    boxShadow: '0 0 0 2px rgba(__OUTLINE__,0.85), 0 0 22px 4px rgba(__GLOW__,0.55)',
  });
  document.body.appendChild(ring);
  const fade = 280;
  ring.animate(
    [
      { opacity: 0, transform: 'scale(1.08)' },
      { opacity: 1, transform: 'scale(1)', offset: fade / ms },
      { opacity: 1, transform: 'scale(1)', offset: 1 - fade / ms },
      { opacity: 0, transform: 'scale(1)' },
    ],
    { duration: ms, easing: 'ease-out', fill: 'forwards' },
  ).finished.then(() => ring.remove());
  return true;
};
"""

CAMERA_JS = """
window.__camera = (sels, opts) => {
  opts = opts || {};
  const root = document.documentElement, z = parseFloat(root.style.zoom || '1');
  const ease = 'transform 0.9s cubic-bezier(.45,0,.2,1)';
  if (!window.__camOn) {
    window.scrollTo(0, 0); root.style.overflow = 'hidden'; root.style.transformOrigin = '0 0';
    window.__camOn = true;
  }
  const find = (sel) => {
    if (!sel.startsWith('panel:')) return document.querySelector(sel);
    const t = [...document.querySelectorAll('.panel-title')]
      .find((e) => e.textContent.trim() === sel.slice(6));
    return t && t.closest('.card');
  };
  const prev = root.style.transform;
  root.style.transition = 'none'; root.style.transform = '';
  const rects = (sels || []).map(find).filter(Boolean).map((e) => e.getBoundingClientRect());
  root.style.transform = prev; void root.offsetHeight; root.style.transition = ease;
  if (!rects.length) { root.style.transform = 'none'; return null; }
  const W = innerWidth, top = opts.top ?? 16, H = innerHeight - (opts.bottom ?? 250), m = 28;
  const x0 = Math.min(...rects.map((r) => r.left)) - m;
  const y0 = Math.min(...rects.map((r) => r.top)) - m;
  const x1 = Math.max(...rects.map((r) => r.right)) + m;
  const y1 = Math.max(...rects.map((r) => r.bottom)) + m;
  const s = Math.max(1, Math.min(W / (x1 - x0), (H - top) / (y1 - y0), opts.max ?? 2));
  // Centre the shot. Never past the page's top or left edge; a little page background past
  // the right or bottom edge is fine (the right-hand column needs it to sit in the middle).
  const docW = root.scrollWidth, docH = root.scrollHeight;
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const tx = clamp(W / 2 - s * (x0 + x1) / 2, W - s * docW - 320, 0);
  const ty = clamp(top + (H - top) / 2 - s * (y0 + y1) / 2, innerHeight - s * docH - 200, 0);
  root.style.transform = `translate(${tx / z}px, ${ty / z}px) scale(${s})`;
  return { s, tx, ty };
};
"""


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
        # The drone, for the drone view: altitude samples (the rig's own receive times, on
        # the same monotonic clock when the recorder runs on the rig's machine) and, from each
        # snapshot, who commands it and whether it has crashed.
        self.alt: dict[int, float] = {}
        self.alt_lag: list[float] = []
        self.drone: list[tuple[float, str | None, bool, int | None]] = []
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
                pl = m.get("plant") or {}
                age = pl.get("last_accept_age_ms")
                self.drone.append((t, pl.get("owner"), bool(pl.get("crashed")), age))
            elif kind == "altitude":
                for rx_ns, alt in m.get("samples") or []:
                    self.alt[int(rx_ns)] = float(alt)
                if m.get("samples") and not m.get("replace"):
                    self.alt_lag.append(t - m["samples"][-1][0] / 1e9)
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
        """The dashboard at 1920×1350 (plan.DASH_VIEW: scaled by 0.8 it fills the frame's
        height beside the drone strip), zoomed (CSS zoom keeps the frames sharp: Chrome's
        screencast captures CSS pixels, so a device scale factor would not help)."""
        ctx = await self.browser.new_context(
            viewport={"width": P.DASH_VIEW[0], "height": P.DASH_VIEW[1]}, device_scale_factor=1
        )
        await ctx.add_init_script(
            f"try {{ localStorage.setItem('hover.skin', {json.dumps(self.args.skin)}) }}"
            " catch (e) {}\n"
            "document.addEventListener('DOMContentLoaded', () => {"
            f" document.documentElement.style.zoom = '{self.args.zoom}'; }});\n"
            + CAMERA_JS
            + self.ring_js()
        )
        page = await ctx.new_page()
        await page.goto(f"{self.args.url.rstrip('/')}/#/{hash_}")
        await page.wait_for_function("document.fonts.status === 'loaded'")
        await page.wait_for_timeout(1500)
        await self.camera(page, None)
        return page

    def rings(self, page: Page, beat: str, beat_start: float, marks: dict) -> None:
        """Draw the beat's highlights (plan.RINGS) when its words are spoken: `beat_start` is
        the take time (monotonic) at which the edit starts the beat."""

        async def ring(at: float, target: str, dur: float, key: str) -> None:
            await asyncio.sleep(max(0.0, at - time.monotonic()))
            marks[key] = time.monotonic()
            if not await page.evaluate(
                "([t, ms]) => window.__ring(t, ms)", [target, int(dur * 1000)]
            ):
                log(f"highlight {key}: {target!r} not found on the page")

        for k, (t, target, dur) in enumerate(P.rings(self.plan, beat)):
            asyncio.ensure_future(ring(beat_start + t, target, dur, f"ring_{beat}_{k}"))

    async def camera(self, page: Page, shot: P.Shot) -> None:
        """Frame a shot (plan.py): elements to fit, and the most the camera may zoom."""
        sels, most = shot if shot else ([], 1.0)
        await page.evaluate(
            "([s, o]) => window.__camera(s, o)", [sels, {"max": most, "bottom": CAPTION_ZONE}]
        )

    async def reframe(self, page: Page, shot: P.Shot, delay: float) -> None:
        """Frame a shot again a moment later, once the page has caught up (the camera eases,
        so an unchanged shot does not move)."""
        if shot:
            await asyncio.sleep(delay)
            await self.camera(page, shot)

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
        end = cast.frames[-1][0] + 1 if cast.frames else t0
        lags = sorted(self.rig.alt_lag) or [0.0]
        # Same clock: use the rig's own sample times. Another machine: shift them by the lag.
        shift = lags[len(lags) // 2] if abs(lags[len(lags) // 2]) > 1.0 else 0.0
        take = {
            "t0": t0,
            "frames": [[rel(t), f] for t, f in cast.frames],
            "marks": {k: rel(v) for k, v in marks.items()},
            "events": [[rel(t), e] for t, e in self.rig.events if t >= t0 - 1],
            "drone": {
                "alt": [
                    [rel(ns / 1e9 + shift), a]
                    for ns, a in sorted(self.rig.alt.items())
                    if t0 - 1 <= ns / 1e9 + shift <= end
                ],
                "state": [[rel(t), o, c, f] for t, o, c, f in self.rig.drone if t0 - 1 <= t <= end],
            },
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
        await self.camera(page, P.BASELINE_SHOTS["calm"])
        await asyncio.sleep(1.2)  # let the camera settle before recording
        cast = Screencast(page, d, self.args.quality)
        t0 = await cast.start()
        # The edit starts the beat here (calm flight), so the highlights land on their words.
        marks: dict[str, float] = {"calm_from": t0 + 1.0}
        self.rings(page, "baseline", marks["calm_from"], marks)
        await asyncio.sleep(self.plan.beat("baseline").dur + 1.5)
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
                if len(freezes) == 2:
                    await self.camera(page, P.BASELINE_SHOTS["fall"])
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
        await self.drone_view("baseline")
        return "freeze_primary" in marks and "crash" in marks and self.facts["ground_s"] is not None

    # ----- gauntlet ------------------------------------------------------------------------

    async def gauntlet(self) -> None:
        for take in range(1, self.args.takes + 1):
            state = await self.gauntlet_take(take)
            if state == "passed":
                await self.drone_view("gauntlet")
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
                await self.camera(page, P.STEP_SHOTS.get(n))
                # The rig's event can beat the dashboard's redraw, so the shot above may have
                # measured the previous step's Now card (step 1's has 3 checks, step 2's 5):
                # frame it again once the page shows this step.
                asyncio.ensure_future(self.reframe(page, P.STEP_SHOTS.get(n), 0.5))
                if n in P.NARRATED_STEPS:
                    self.rings(page, P.NARRATED_STEPS[n], t - P.STEP_LEAD_IN, marks)
                if n in holds:
                    await self.rig.send({"type": "pause_after_step"})
            elif kind == "inject" and step:
                marks.setdefault(f"i{step}", t)
            elif kind == "run_paused" and step:
                marks[f"p{step}"] = t
                await self.camera(page, P.STEP_SHOTS.get(step))  # the step's card at full size
                resume_at = (step, marks[f"s{step}"] + holds.get(step, 0.0))
            elif kind == "run_finished":
                marks["end"] = t
                state = e.get("state") or (self.rig.run or {}).get("state") or "unknown"
                break
        await self.camera(page, None)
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

    async def drones(self) -> None:
        """Redraw the drone views of takes recorded earlier (after a change to the drone card).
        A take recorded in this run has had its drone view drawn already."""
        only = set(self.args.only.split(",")) if self.args.only else set(TAKES)
        for take in ("baseline", "gauntlet"):
            if take in only:
                continue  # drawn right after its take, in this run
            if (self.out / "takes" / take / "take.json").exists():
                await self.drone_view(take)
            else:
                log(f"drones: no {take} take in {self.out}/takes; skipped")

    async def drone_view(self, take: str) -> None:
        """Replay a take's drone, from the rig's altitude stream, as the strip beside it."""
        data = json.loads((self.out / "takes" / take / "take.json").read_text())
        length = data["frames"][-1][0] + 0.5
        await self.card(
            f"drone_{take}",
            "drone",
            {**data["drone"], "target": 10.0},
            [],
            length,
            viewport=(P.DRONE_W, P.HEIGHT_DASH),
        )

    # ----- cards ---------------------------------------------------------------------------

    async def card(
        self,
        name: str,
        kind: str,
        data: dict,
        schedule: list[dict],
        seconds: float,
        viewport: tuple[int, int] = (P.WIDTH, P.HEIGHT),
    ) -> None:
        ctx = await self.browser.new_context(
            viewport={"width": viewport[0], "height": viewport[1]}, device_scale_factor=1
        )
        card = {
            "kind": kind,
            "skin": self.args.skin,
            "preview": self.preview and kind != "drone",  # the edit labels the whole frame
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

    def ring_js(self) -> str:
        """RING_JS in this skin's ring colours (plan.RING_COLOURS)."""
        ring, outline, glow = P.RING_COLOURS.get(self.args.skin, P.RING_COLOURS["chart"])
        js = RING_JS.replace("__RING__", ring).replace("__OUTLINE__", outline)
        return js.replace("__GLOW__", glow)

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
        if self.args.node_shell:
            # pidin shows a waiting process at the priority of the last message it handled, so
            # health (50 while it works) usually reads 40 here: say so, in the terminal's words.
            out[1]["out"].append(PIDIN_NOTE)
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
        """The check-in in code: control pulses health, and the QNX call under it."""
        return [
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

    @staticmethod
    def check_results(res: dict) -> None:
        """The results card and the narration say every takeover is under 100 ms. Warn if
        the QNX run records no longer back that."""
        t = res["takeover"]
        if t["max"] is None or t["max"] >= 100:
            print(
                f"WARNING: results card: slowest takeover {t['max']} ms, the card says under"
                " 100 ms every time (run records in --runs)",
                file=sys.stderr,
            )

    async def cards(self) -> None:
        p = self.plan
        idea = dict((n, (a, b)) for n, a, b in P.idea_parts(p))
        await self.card(
            "card_title",
            "title",
            {
                "tagline": "a failover kit for QNX 8.0",
                "small": "for robots, medical devices and drones that can't just stop",
                "byline": f"{P.AUTHOR} · QNX Global Hackathon 2026 · December 2026",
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
            "card_explainer",
            "explainer",
            {},
            P.explainer_schedule(p),
            p.beat("idea").dur - idea["explainer"][0] + 0.6,
        )
        why = dict((n, (a, b)) for n, a, b in P.why_parts(p))
        restart = self.facts.get("restart_ms")
        await self.card(
            "card_node",
            "insideNode",
            {"restart": f"restarted in {restart:.0f} ms" if restart else "restarted"},
            P.node_schedule(p),
            why["node"][1] + 0.6,
        )
        await self.card(
            "card_code",
            "code",
            {"apis": QNX_APIS, "sets": self.code_sets()},
            P.code_schedule(p),
            why["code"][1] - why["code"][0] + 0.6,
        )
        res = self.results_data()
        self.facts["results"] = res
        self._save_facts()
        if not self.preview:
            self.check_results(res)
        ground = self.facts.get("ground_s")  # the baseline take's time to the ground
        tiles = []
        for k, lab, big in P.RESULTS:
            tile = {"key": k, "lab": lab, "big": big}
            if k == "crash":
                tile["tone"] = "alert"
                if ground is not None and ground < 2:
                    tile["big"] = f"{ground:.1f} s"
            tiles.append(tile)
        data = {
            "heading": "On QNX 8.0" if not self.preview else "Local preview (Linux nodes)",
            "tiles": tiles,
            "repo": "github.com/littlepaprikalab/hover",
            "repo_note": "code · run records · build instructions",
            "closing": {
                "tagline": "Keep machines running when a computer fails.",
                "repo": "github.com/littlepaprikalab/hover",
                # No third-party names on screen (docs/01); the README credits the tools.
                "credit": f"{P.AUTHOR} · QNX Global Hackathon 2026",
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
