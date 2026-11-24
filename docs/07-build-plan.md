# 07 · Build plan

Today is Sunday, Nov 22, 2026. Submissions close **Tuesday, Dec 15, 2:00 PM Eastern (11:00 AM Pacific)**. Plan to submit by the evening of Dec 14 and keep Dec 15 morning as buffer.

Each milestone ends with an acceptance test. Do not start a milestone's polish before the previous milestone's test passes.

## M0 · Environment works (by Wed, Nov 25)

- VM up with nested virtualization; QNX SDP 8.0 installed; `qcc` and `mkqnximage` on the path.
- Two QEMU nodes boot; networking per docs/06 (or a recorded alternative); fixed addresses.
- A hello-world C program built with `qcc` runs on both nodes.
- A UDP datagram goes host to node, node to node, and node to host.
- `SIGSTOP`/`SIGCONT` of one QEMU process freezes and resumes that node.
- Link cut rule blocks node-to-node traffic only.
- Repo created with the layout from CLAUDE.md, LICENSE, empty README, these docs.

**Acceptance:** a script `scripts/check_env.sh` runs all of the above and prints PASS for each line. Record any deviations in docs/06.

## M1 · One node flies the drone (by Sun, Nov 29)

Build in this order:

1. `node/common/protocol.h` and Python `rig/protocol.py` with size checks and round-trip tests.
2. Rig plant and arbiter (docs/02, docs/03) with pytest tests: hover holds 10 m under a constant correct command; failsafe after `plant_hold_ms`; arbiter accepts and rejects per the rule table.
3. `node/logic/`: control law; health ladder (levels 0–2) as a pure state machine with unit tests for every transition.
4. QNX glue for timers, pulses, `MsgSend` between control and iogw, process spawning by health.
5. Processes: health, control, iogw, faultd. Redundancy can be a stub that is always PRIMARY at epoch 1.
6. Rig monitor: receives heartbeats and events, timestamps them, writes run records.

**Acceptance:**
- Node A alone holds 10.0 m ± 0.05 m for 60 s on QNX.
- `delay_cycle` 30 ms produces one `deadline_missed` and nothing else.
- `hang` on control produces a restart and a `process_started` within 150 ms, and the drone stays within 0.5 m.
- Logic unit tests pass on Linux.

## M2 · Two nodes, failover (by Sun, Dec 6)

1. `node/logic/redundancy`: role state machine from docs/02 as pure logic, with unit tests for every transition, including the plant-witness rule, stale primary stand-down and link cut without ping-pong.
2. Redundancy process: heartbeats (health-gated), role changes, output gate, events.
3. Health level 2: yield after repeated restarts.
4. Rig fault injector: faultd ops plus host actions (freeze, resume, cut, restore).
5. Scenario runner: YAML loading, preconditions, expectations, metrics, settle, suite and gauntlet modes, `summary.md`.
6. `rig/scenarios/suite.yaml`, `gauntlet.yaml`, `demo_baseline.yaml` per docs/04.

**Acceptance:**
- The suite passes every scenario on QNX three runs in a row.
- The gauntlet passes all ten steps on QNX.
- The baseline demo shows the drone hitting the ground.
- Recorded `takeover_ms` for a silent primary is under 100 ms (or the limit used is recorded with the reason).

**Status on QNX (Nov 23, 2026), on two QEMU nodes running QNX 8.0:**

- M0: `scripts/check_env.sh` passes every line (docs/06).
- M1: after a reset, with Node B frozen, Node A alone held 10.0 m within 0.007 m for 61 s. `delay_cycle` 30 ms gave one `deadline_missed` (late 16 ms) and nothing else. `hang` on control gave a restart, with `process_started` 77 ms after the injection, a 25 ms check-in and a 0.054 m dip. Logic tests pass.
- M2: the suite passed three runs in a row, the gauntlet ten in a row, and in the baseline demo the drone hit the ground 1.57 s after the primary froze. A detected takeover took 73.7–92.1 ms, under the 100 ms limit. All measured values are in docs/04, "Limits used".
- M3: the gauntlet was run from a browser (Cloud Shell Web Preview, through an SSH tunnel to the rig on qnx-dev) and followed on the dashboard: 10/10 steps, 34/34 checks (`20261123T085220Z-gauntlet`: detected takeover 81 ms, planned-handover gap 91 ms, restart 25 ms, link-cut gap 21 ms, largest dip 0.061 m). With `--limit takeover_ms=10` the run stopped at step 7 with the "Stopped at step 7" banner, Node A still flying the drone and the run record offered for download (`20261123T091003Z-gauntlet`; the dashboard showed the takeover at +77 ms). A repeat after PR #23 records the takeover too (`20261123T093239Z-gauntlet`: +62 ms). Screenshots: [`docs/screenshots/`](screenshots/).
- M4, fresh clone (Nov 24): main at `76b5cd9` cloned to a new directory and built and run following only the README's "Build and run" (the one-time steps were already done on qnx-dev and matched it): nodes started, `make -C node` without warnings, deployed, gauntlet 10/10 (`20261124T005547Z-gauntlet`), `python -m rig serve` serving the dashboard. The first gauntlet failed step 7 on the late takeover (docs/04). Fixed on the way: `scripts/check_env.sh` now creates its build folder, and `scripts/deploy.sh` no longer prints a harmless `arp` message after a node reboots.

## M3 · Dashboard (by Thu, Dec 10)

1. Rig WebSocket server and static file serving.
2. Console screen with Chart skin: status line, system row, inject panel with expectations, event log.
3. Cycle grid and generated sentences from `cycle_record`.
4. Gauntlet screen: flight timeline, handover close-up, step list with live checks.
5. Every state in the "States" table of docs/05; motion with reduced-motion support.

**Acceptance:** with the nodes running on QNX, a person can run the gauntlet from the browser and follow it without reading logs; the stopped-on-failure state is shown by forcing a failure (for example, set `takeover_ms` limit to 10).

## M4 · Evidence and README (by Sat, Dec 12)

- Commit one complete gauntlet run record under `docs/evidence/` (events, results, summary).
- README per docs/08, including the "Where QNX is used" table with file and function links.
- Clean build from a fresh clone, following only the README.
- Screenshots of the dashboard for the Devpost gallery.

## M5 · Video and submission (by Mon, Dec 14)

- Record and edit the video per docs/08; upload to YouTube, public.
- Devpost text description per docs/08; category Robotics & Medical; repo URL; video URL.
- Optional: tutorial for the bonus prize, if M0–M4 are complete.
- Submit. Keep Dec 15 morning for fixes only.

## If time runs short, cut in this order

1. Logbook and Placard skins
2. Timeline and Settings screens
3. Clock-offset monitor
4. High Availability Manager integration
5. Tutorial
6. Motion in the dashboard (keep it in the gauntlet timeline if anywhere)

**Never cut:** the QNX build, detected and planned takeover, stale-primary stand-down, the link-cut behaviour, the gauntlet runner, the README's QNX evidence, the video.
