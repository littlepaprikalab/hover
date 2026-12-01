# 08 · Submission

## Checklist (from the official rules)

- [ ] Public repo on GitHub with all source, assets and instructions.
- [ ] `LICENSE` at the repo root (MIT), detected by GitHub and shown in the About section.
- [ ] The repo shows the project genuinely builds for and runs on QNX 8.0: QNX build files, QNX-specific code, run records from QNX.
- [ ] Build and run instructions state the QNX version, the target (QEMU x86_64) and the toolchain (`qcc` from SDP 8.0).
- [ ] Category selected: **Robotics & Medical**.
- [ ] Text description explaining features, with the QNX-specific files, functions and output named so reviewers can verify them.
- [ ] Demo video under 3 minutes, public on YouTube, showing the project running on QNX. No copyrighted music, no third-party trademarks without permission.
- [ ] Everything in English.
- [ ] Optional: tutorial URL for the Best Codelab / Tutorial bonus.
- [ ] Submitted before Dec 15, 2026, 2:00 PM Eastern.

## README outline

1. **Title and one sentence:** "A failover kit for QNX 8.0 control applications. Two QNX computers fly a simulated drone; when one fails, the other takes over in under 100 ms."
2. **Demo:** the video link and one dashboard screenshot.
3. **What it does:** the recovery ladder (table), takeover and epochs in three sentences, the gauntlet.
4. **Results:** the `summary.md` table from the committed run record, with measured values (takeover time, gap, dip, restart time).
5. **Why QNX:** process isolation lets a failing task be restarted without rebooting the node, so switching computers is the last resort; native message passing and pulses keep the control loop from blocking on monitoring; timer pulses give the 20 ms cycle.
6. **Where QNX is used** (judges check this):

   | What | File | Functions or tools |
   |---|---|---|
   | Periodic 20 ms cycle | `node/qnx/glue.c` (`fo_loop_add_timer`) | `timer_create` on `CLOCK_MONOTONIC` with a `SIGEV_PULSE_INIT` event at the process's own priority (`pthread_getschedparam`), `timer_settime` |
   | Control ↔ I/O gateway exchange | `node/qnx/glue.c` (`fo_conn_call`, `fo_loop_wait`, `fo_loop_reply`) | `MsgSend` bounded by `TimerTimeout`, `MsgReceive`, `MsgReply` |
   | Check-ins and health pulses | `node/qnx/glue.c` (`fo_conn_pulse`) | `MsgSendPulse` |
   | Named channels | `node/qnx/glue.c` (`fo_loop_open`, `fo_conn_open`) | `name_attach`, `name_open` |
   | Socket readiness as pulses | `node/qnx/glue.c` (`fo_loop_add_fd`) | `ionotify`, `MsgRegisterEvent` |
   | Process start, restart and priorities | `node/qnx/spawn.c` (`fo_spawn`, `fo_sched_self`), `node/health/main.c` | `posix_spawn` with `POSIX_SPAWN_SETSCHEDULER` and `SCHED_FIFO`, so each process starts at its own priority; `pthread_setschedparam` for health itself; `kill` and `waitpid` to restart; started and stopped on the node with QNX's `on -d` and `slay` (`scripts/deploy.sh`) |
   | Node images | `target/`, `scripts/` | `mkqnximage`, buildfiles |
   | Toolchain | `node/Makefile` | `qcc -V…` |
   | Evidence | `docs/evidence/` | run record produced on QNX 8.0 in QEMU |

   Fill the table from the real code at M4; never list a function the code does not call.
7. **Architecture:** the deployment diagram (`docs/diagrams/deployment.svg`) and the process table; the other diagrams in `docs/diagrams/` where they help.
8. **Build and run:** prerequisites (QNX SDP 8.0, version recorded; Ubuntu 24.04 host; QEMU), exact commands from a fresh clone to a running gauntlet.
9. **Linux local mode:** one paragraph saying it exists for testing logic only.
10. **What was built during the hackathon:** all of it, started Nov 2026.
11. **License.**

## Devpost text description

Use Devpost's sections:

- **Inspiration:** flight software experience on VxWorks: the watchdog that hands control to another computer, and why QNX's microkernel changes that design.
- **What it does:** the kit, the reference drone, the ladder, the gauntlet, the dashboard.
- **How we built it:** QNX 8.0 in QEMU on a cloud VM; C on the nodes with QNX native IPC; Python rig; plain web dashboard. Include the "Where QNX is used" table.
- **Challenges:** timing in emulation; avoiding split-brain ping-pong (the plant-witness rule); stale primaries waking up after a freeze.
- **Accomplishments:** the measured numbers.
- **What we learned:** a few honest lines.
- **What's next:** real hardware (two Raspberry Pis), a hardware watchdog, more than two nodes, other reference apps.

## Video (under 3:00)

| Time | Shot | Point it makes |
|---|---|---|
| 0:00–0:15 | Baseline demo: no failover, drone altitude collapses to the ground | What is at stake |
| 0:15–0:35 | The idea: two QNX nodes, the recovery ladder (simple graphic) | What the kit does |
| 0:35–0:45 | Terminal on each node showing it is QNX 8.0, processes running | It really runs on QNX |
| 0:45–1:55 | Gauntlet from the dashboard. Show steps 2 (restart), 3 (planned handover), 7 (silent primary, cycle grid filling in), 8 (stale primary stands down), 9 (link cut, no takeover). Speed up the waits; caption each step | It works, under pressure, in both directions |
| 1:55–2:20 | Why QNX: the process-restart point, a glimpse of the IPC code | Technical depth |
| 2:20–2:45 | Results table; repo link; one-line close | The numbers |

Record at 1920×1080. The submitted video uses the **Logbook** skin (the owner's choice, Nov 26, from cuts in all three skins). Chart was the first recommendation, as the skin most likely to survive YouTube compression, so check the upload at 720p and 1080p before submitting: Logbook's typewriter face has thinner strokes. Music: none, or a track you have the rights to.

## Tutorial (bonus, only if M0–M4 are done)

Working title: **"A self-healing process on QNX 8.0: heartbeats, pulses and restarts, for VxWorks developers."**

The rules require it to teach a task on or for QNX 8.0 and be written during the hackathon. It does not have to be about this project, but drawing from it is easiest. Outline:

1. What changes from VxWorks: tasks in one address space versus isolated processes.
2. A worker process with a 20 ms timer pulse.
3. A monitor process receiving check-in pulses.
4. Detecting a missed check-in and restarting the worker.
5. Testing it: make the worker hang; watch the restart time.

Publish as `docs/tutorial/` in the repo (rendered on GitHub) or as a blog post; submit its URL.

**Status (Nov 30): done, as a hands-on codelab.** [`docs/tutorial/`](tutorial/README.md) is ready to submit by URL. The rules set no format: a written codelab qualifies, and it is judged on the same four criteria as the project.

- **Hands-on in stages.** The reader builds the monitor in four runnable stages (`monitor1.c` to `monitor3.c`, then the finished `monitor.c`), each with a checkpoint: a channel and a pulse; a timer tick and a worker started below the monitor's priority; failure detection and restart; the restart budget. Step 0 gets a QNX 8.0 QEMU target with plain `mkqnximage`, tried in an empty directory on `qnx-dev` (`docs/tutorial/setup.log`). A fresh-reader walkthrough on Nov 30 followed steps 4 to 7 literally, in two interactive ssh shells with real Ctrl-C, from a fresh checkout: every command worked as written and every checkpoint matched; its notes (how to get the code, what Ctrl-C does to the worker, when `mkqnximage --run` uses `sudo`) are in the page.
- **Verified on QNX 8.0.** Every QNX call and utility was checked against the 8.0 docs; `qcc` builds all programs without warnings under `-Werror`. `scripts/tutorial_check.sh` runs every stage on `node-a` with the page's commands and checks each against the page; it passed twice in a row on Nov 30, and `docs/tutorial/run.log` is the first of those runs, the one the page quotes.
- **Two figures** (Dec 1), in the style of `docs/diagrams/` with light and dark colours: the plan in step 2 (`img/plan.svg`: the monitor, the worker, the pulses and the priorities), replacing an ASCII sketch, and the stage 3 hang on a timeline (`img/hang-timeline.svg`), drawn from the run on the page: caught 77 ms after the last check-in, back 23 ms after the restart.
- **The page cannot drift.** `make test` runs `scripts/check_tutorial.py`: every code block on the page must be a slice of the files in `docs/tutorial/code/`, and every output block must come from `run.log` or `setup.log`.
- **What testing on QNX found.** `kill -SEGV` is caught as silence (75 to 77 ms) rather than as an exit in four of the seven runs we kept logs of, because the image runs `dumper`, which holds a crashed process while it writes the core file; so the monitor reaps with `WNOHANG` and never waits for a killed worker (it would otherwise wait, at priority 50, behind `dumper` at 10). `mkqnximage --getip` needs `arp`, which Ubuntu 24.04 lacks, and exits 0 without it; the page uses `ip neigh` instead.
- The same trap was in hover's own `health`, which kills a failed process and waits for it with a blocking `waitpid()` before restarting it. Fixed on Nov 30 by starting every node process with a core file limit of 0 (`node/qnx/spawn.c`; docs/02, "Node processes"), so `dumper` never holds a crashed node process. Measured on node-a with `kill -SEGV` on control: health used to block for 11 to 174 ms, and now never does; the suite and the gauntlet pass with the change on QNX. The longest of those stalls also showed that a late tick hid itself in `process_started.ms_to_checkin` (21 ms reported for a check-in 195 ms after the restart). Fixed the same day in `node/logic/health.c` (docs/02, "Frozen node is not a hang"). With health stopped for 200 ms during a control restart on node-b, the old code reported 0 ms and the new code 215 to 224 ms. No budget restart happened in either build, and the suite and the gauntlet pass.
