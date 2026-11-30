# 02 · Architecture

## System at a glance

```
            Linux host (Google Cloud VM, Ubuntu 24.04)
 ┌───────────────────────────────────────────────────────────────┐
 │  rig (Python)                                                 │
 │   plant + arbiter ── monitor ── fault injector ── runner      │
 │        │   ▲            ▲              │             │        │
 │        │   │            │              │        dashboard (web)│
 └────────┼───┼────────────┼──────────────┼──────────────────────┘
   sensor │   │ commands   │ heartbeats   │ faults (UDP) / freeze (SIGSTOP on QEMU)
          ▼   │            │ + events     ▼
 ┌─────────────────────────┐   heartbeat   ┌─────────────────────────┐
 │ Node A (QNX 8.0, QEMU)  │◄─────────────►│ Node B (QNX 8.0, QEMU)  │
 │ Health  Control         │               │ Health  Control         │
 │ Redundancy  I/O gateway │               │ Redundancy  I/O gateway │
 │ faultd                  │               │ faultd                  │
 └─────────────────────────┘               └─────────────────────────┘
```

Both nodes run identical binaries. Only configuration differs (`node_id`, `initial_primary`, peer address).

## Node processes

| Process | Job | Priority (`SCHED_FIFO`; config key `prio_<process>`) | Period |
|---|---|---|---|
| **health** | Watches every other process; runs the recovery ladder; starts and restarts processes; reports node health to Redundancy every cycle | 50, highest | 20 ms timer |
| **control** | Runs the altitude control law; gets the latest sensor reading from I/O gateway and hands it the command | 45 | 20 ms timer |
| **redundancy** | Owns the node's role and epoch; sends and receives heartbeats; decides takeover, yield and stand-down; enables or disables output | 40 | every cycle |
| **iogw** (I/O gateway) | The only process that talks to the plant: receives sensor and acknowledgement packets, sends commands only while enabled | 40 | event driven |
| **faultd** | Receives fault commands from the rig and applies them to local processes. Test-only | 10, lowest | event driven |

**Why Health outranks Control:** a Control process stuck in a loop must not starve the process that is supposed to detect it.

**How the priorities are set (QNX, `node/qnx/spawn.c`):** health puts itself at `prio_health` with `pthread_setschedparam()` and starts every other process at its own priority with `posix_spawn()` and `POSIX_SPAWN_SETSCHEDULER`, so a restarted process gets its priority back. All use `SCHED_FIFO`; the values are config keys (defaults in the table, `0` leaves a process at its parent's priority). QNX 8.0 lets every process use 1 to 63 by default, and the nodes run as root. Two QNX rules shape the rest (checked against the QNX 8.0 docs):

- A thread that receives a pulse or message runs at the sender's priority, lower as well as higher, until it receives the next one. So each process's own timer and socket pulses carry its own priority, set explicitly in the glue: `SIGEV_PULSE_PRIO_INHERIT` would mean the process's *initial* priority, and health is started at the shell's priority and raises its own afterwards. Health therefore handles every tick at 50 (where it detects hangs and restarts processes); a check-in from control is handled at 45 and a fault from faultd at 10. In `pidin`, a blocked process shows the priority of the last pulse it received.
- `posix_spawn()` returns once the child has initialized, which runs at the child's priority, so starting faultd holds health up for that long (at boot, and if faultd exits).
- A process that dies on a signal such as `SIGSEGV` is held by `dumper`, which the QEMU image runs, until its core file is written. Health kills and reaps a failed process before it restarts it (`stop()` in `node/health/main.c`), so it would wait behind `dumper`, at 50 behind 10, and stop ticking for as long as that takes. So `fo_spawn()` starts every child with a core file limit of 0 (`RLIMIT_CORE`, which `dumper` honours; health lowers its own limit only around `posix_spawn()`, so health keeps its own core files), and a crashed child ends at once. To get a core file from a node process while debugging, start it by hand. Measured on node-a with `kill -SEGV` on control (Nov 30): before the change, `dumper` held control for 58 to 233 ms over five runs while it wrote a 2 MB core, health blocked in `waitpid()` for 11 to 174 ms, and in the longest run the node's heartbeats stopped for long enough that its peer logged `peer_link_lost`; with it, over four runs, no core file, control was a zombie within 2 ms, health never blocked, and the restart was logged with reason `exit` instead of `hang`. `pidin -p <name> rlimits` shows health at `infinity` and its children at `0`.

The Linux glue ignores priorities: local mode runs unprivileged and tests the logic, not the timing.

Health is the parent of the other processes: it spawns them at boot and restarts them. If QNX's High Availability Manager (`ham`, `libham`) is present in the image, restarts may go through it instead (stretch goal); keep restart logic behind one function so either works.

## Application interface (the kit boundary)

`control` is the application slot. Everything else is the kit and must not know what the application controls.

- The kit moves **opaque application payloads**: an input payload from the plant to the app, an output payload from the app to the plant (up to 64 bytes each, see docs/03). Only `control` and the rig's plant model interpret them.
- The app's contract with the kit is three things: block on the cycle tick; exchange "my output for this cycle" for "latest input" with iogw; send a `CHECKIN` pulse when the cycle's work is done.
- Put the drone's control law in `node/control/app_altitude.c` behind `app_init()`, `app_step(const input*, output*)`. A second app would be a second file implementing the same two functions.

## How processes talk inside a node (QNX native IPC)

Use QNX channels and connections located by name (`name_attach()` / `name_open()`, confirmed on QNX 8.0: docs/06, "First QNX build"). Each process registers `hover-<node>-<name>`: `hover-A-health`, `hover-A-control`, `hover-A-redundancy`, `hover-A-iogw` and `hover-A-faultd` on Node A, listed under `/dev/name/local/` on the node.

| From → To | Mechanism | Content | Why this mechanism |
|---|---|---|---|
| timer → health, control, redundancy, iogw | Periodic timer delivering a **pulse** to the process's own channel every `cycle_ms` (`timer_create()` on `CLOCK_MONOTONIC` with a `SIGEV_PULSE_INIT` event) | tick | QNX idiom for periodic work; no signals. iogw's tick only drives its `ALIVE` pulse |
| control → iogw | **`MsgSend()`** twice per cycle (send/receive/reply) | first `GET_INPUT`: reply = latest sensor input; then `PUT_OUTPUT`: request = this cycle's command, computed from that input; reply = whether iogw forwarded it to the plant. No `PUT_OUTPUT` while iogw has no sensor reading yet | Synchronous exchange shows QNX message passing; iogw replies immediately. Two calls, so the command is computed from this cycle's reading |
| control → health | **Pulse** `CHECKIN`, value = cycle number (low 24 bits) and how long the cycle's work took in ms (high 8 bits, saturating at 255) | "cycle k done, took n ms" | Never blocks the control loop; control measures its own cycle time with `CLOCK_MONOTONIC`, so health needs no copy of control's timer |
| iogw, redundancy → health | **Pulse** `ALIVE` each cycle | liveness | Same ladder watches every process |
| health → redundancy | **Pulse** `HEALTH`, value = health level (OK, DEGRADED, YIELD) every cycle | node health | Redundancy kicks the heartbeat only while this is fresh |
| redundancy → iogw | **Pulse** `OUTPUT`, value = enabled flag + epoch | output gate | |
| redundancy → iogw | **`MsgSend()`** each cycle | reply: plant status (current epoch, owner, last accepted command age, last reject) | Plant "witness" for takeover decisions |
| faultd → control | **Pulse** `FAULT_DELAY` (value = ms), `FAULT_CLEAR` | delay the next cycle; cancel a pending delay | |
| faultd → control, redundancy, iogw | **Pulse** `FAULT_HANG`, `FAULT_CRASH` | hang: block forever; crash: exit now. For `crash_loop`, faultd first writes that process's crash-loop flag, so every restart exits again | Any monitored process can be the target of `hang` and `crash_loop` (docs/03) |
| faultd → health | **Pulse** `RECOVER`, `SOFT_RESET` | Health restarts control and redundancy (recover) or every process (soft reset); redundancy comes back in BOOT | Recovery goes through the same parent that does restarts |

The UDP sockets belong to iogw (plant), redundancy (peer heartbeat, rig monitor) and faultd (fault port).

Implementation notes (from the Linux build, which the QNX glue must match):

- Every process talks through one glue interface (`node/common/ipc.h`): a named channel with a periodic timer, readable-socket notifications, pulses and send/receive/reply. `node/posix/` implements it for local testing; `node/qnx/` implements it with native QNX channels, pulses, timers and `MsgSend`/`MsgReceive`/`MsgReply`.
- Connections are opened lazily and reopened after an error, because the process at the other end may be restarting.
- A message call (control or redundancy to iogw) must not stall the caller's cycle if iogw is hung: the Linux glue times out after 10 ms; the QNX glue needs an equivalent bound.
- iogw stops forwarding commands if redundancy has not refreshed the output gate within `health_fresh_ms`, so a dead or hung redundancy process cannot leave output enabled.
- When health restarts redundancy, or recovers the node, the new redundancy process is started with `--rejoin` and never claims initial primary; after a soft reset it starts without it.
- Crash-loop flags live in the node's `state_dir` (default `/tmp`; `/dev/shmem` on the QEMU nodes, because `/tmp` is on disk there) as `hover-<node>-crashloop-<process>`; faultd writes them and every monitored process checks its own at startup. Health removes them all when it starts: a flag outlives restarts, not the node software, so one left by an interrupted run (or a redeploy without a node reboot) cannot keep a process down.

## Health-gated watchdog

Redundancy sends a heartbeat every cycle **only if** it received a `HEALTH` pulse within `health_fresh_ms` and that pulse says OK, DEGRADED or YIELD. Health reports DEGRADED while a restart is in progress or after recent deadline misses, and YIELD from the moment it decides to hand over until the node is recovered; a yielding or halted node therefore keeps sending heartbeats (role YIELDING or HALTED), so the peer knows it is alive but not eligible. So:

- If Health dies or stalls, heartbeats stop and the peer takes over (level 3).
- If Redundancy dies, heartbeats stop and the peer takes over.
- If the whole node freezes, heartbeats stop and the peer takes over.

The heartbeat is the watchdog kick, and only a node whose monitor says it is sound can kick it. **Output follows the same rule:** without fresh health, redundancy also disables output, so a node whose monitor has gone quiet stops commanding. The plant witness then goes quiet and the peer can take over; otherwise the peer would see a node still commanding and treat the missing heartbeats as a cut link. (A hardware watchdog via `wdtkick` is a possible stretch goal if QEMU's emulated watchdog works with QNX; not required.)

## Recovery ladder (run by Health)

| Level | Trigger | Response | Node keeps command? |
|---|---|---|---|
| 0 | Control check-in later than `control_deadline_ms` after its cycle started | Log `deadline_missed`; count it | Yes |
| 1 | No check-in from a process for `hang_cycles` consecutive cycles, or the process exited | Kill and restart that process. Must check in again within `restart_budget_ms` | Yes |
| 2 | More than `max_restarts` restarts of the same process within `restart_window_ms` | Stop restarting. Report `YIELD`: the node hands command to the standby on purpose | No, hands over |
| 3 | Node silent: no heartbeats for `takeover_misses` cycles | Handled by the **peer**, not this node: standby takes over | No, taken over |

While the primary's Control is being restarted (level 1), no new commands are sent; the plant holds the last command for `plant_hold_ms`. That is expected and is part of what the scenarios measure.

Health level: **DEGRADED** while any process is starting or restarting (including at boot, until every process has checked in), **YIELD** once a process has been given up (latched until recover or soft reset), **OK** otherwise. A level 0 deadline miss is logged but does not change the level.

**Frozen node is not a hang.** If health's own tick arrives more than two cycles late (the whole node was frozen and resumed, or the host stalled), every process looks silent at once. Health then gives every process a fresh start instead of restarting them all. A real hang after the resume is still caught three cycles later. A process that was being restarted gets a fresh `restart_budget_ms` from the resume, so it is still restarted (`budget`) if it never checks in. Its `process_started.ms_to_checkin` still counts from the restart, stall included, so the stall shows in that number instead of being hidden. Checked on the QEMU nodes by stopping health for 200 ms while it restarted control: the check-in read 215 to 224 ms, within 2 ms of the gap between the two log lines, where the old code read 0. Health runs at the highest priority, so it is not starved by a spinning process; a late tick means the node itself was stopped.

## Roles and epochs (run by Redundancy)

### States

| State | Sends heartbeats | Sends commands | Meaning |
|---|---|---|---|
| BOOT | no | no | Listening for `boot_listen_ms` after start |
| STANDBY | yes (role=STANDBY) | no | Shadowing: Control runs, output disabled |
| PRIMARY | yes (role=PRIMARY) | yes, stamped with its epoch | In command |
| YIELDING | yes (role=YIELDING) | yes, until handover is confirmed | Health asked to hand over |
| HALTED | yes (role=HALTED) | no | Yielded; not eligible until recovered |

### Transitions

- **BOOT → PRIMARY** if `initial_primary` is set, no peer heartbeat claiming command (PRIMARY or YIELDING) was heard during `boot_listen_ms`, and the plant reports no owner (epoch 0). Epoch becomes 1. A peer already up as STANDBY or HALTED does not block this; otherwise a peer that finished booting first would leave both nodes on standby.
- **BOOT → STANDBY** in every other case. **A recovered node always comes back as standby.**
- **STANDBY → PRIMARY (detected takeover)** when all hold:
  1. no heartbeat from the peer for `takeover_misses` consecutive cycles, **and**
  2. the plant reports its last accepted command is older than `witness_quiet_ms` (the primary really is not commanding), **and** the plant has accepted at least one command since its reset. A plant that has never been commanded is not evidence of a failed primary: at a cold boot it would let the standby race the initial primary. If the initial primary never comes up, the drone stays on its stand, unarmed. **And**
  3. own health is OK.
  New epoch = highest epoch seen (from heartbeats or plant) + 1.
- **STANDBY → PRIMARY (planned takeover)** immediately when a peer heartbeat says role=YIELDING and own health is OK. New epoch = peer epoch + 1.
- **PRIMARY → YIELDING** when Health reports YIELD.
- **YIELDING → HALTED** when the peer's heartbeat shows PRIMARY with a higher epoch, or the plant rejects this node's command. Output disabled, Control stopped.
- **PRIMARY or YIELDING → STANDBY (stand down)** when the plant rejects a command because a higher epoch exists, or a peer heartbeat shows PRIMARY with a higher epoch. This covers a **stale primary**: a node frozen, then resumed, still believing it is in command.
- **HALTED → BOOT** only on an explicit recover command from the rig (faultd), after faults are cleared.

### Why condition 2 (the plant witness) exists

Without it, cutting the link between the nodes causes ping-pong: B stops hearing A, promotes to epoch 2, the plant rejects A, A stands down, A now hears nothing from B either, promotes to epoch 3, and so on. With the witness, B sees through the plant that commands are still being accepted, so it stays standby and reports `peer_link_lost`. The plant stands in for the actuator-side feedback a real vehicle would provide.

The witness is the age **the plant reports** in its latest sensor packet, nothing more. The standby does not add the time since that packet arrived: if the plant goes silent (in testing, the rig stalls), that silence says nothing about whether the primary is commanding. If no sensor packet has arrived for `takeover_misses` cycles, the witness gives no evidence either way, and condition 2 does not hold. A real quiet primary is still caught on time, though occasionally one cycle later. The plant stamps an accepted command at its own 20 ms cycle and reports whole milliseconds, so its age passes `witness_quiet_ms` (> 40) at the third sensor packet after the cycle that accepted the primary's last command. That usually comes before the standby's third missed heartbeat. When the freeze lands just after the primary's last command, it comes after it, and the standby takes over at its fourth missed heartbeat instead: 4 of 57 detected takeovers on QNX so far (88–96 ms, under the 100 ms limit) and 1 of 11 gauntlets in local mode (docs/04, "A late takeover"). The owner chose to keep this as it is (Nov 23): the gauntlet still checks for exactly three misses, so such a take fails and is run again. (Found Nov 23 in Linux local mode: the rig stalled for about 50 ms during a link cut, and the standby, then adding the silence to the last reported age of 14 ms, took over from a primary that was still commanding.)

### Primary warnings

The primary raises `no_standby` when the peer's heartbeat has been missing for `takeover_misses` cycles or the peer reports HALTED, and clears it when a STANDBY heartbeat returns.

## Plant and arbiter (in the rig)

- **Dynamics:** one vertical axis. Mass 1.5 kg, gravity 9.81 m/s², linear drag 0.5 N·s/m, thrust 0–30 N. Integrate at 1 ms. Small random gusts (configurable, default ±0.3 N, a new value every 200 ms) and sensor noise (±5 mm, ±5 mm/s) so the trace is not perfectly flat. Randomness is seeded, so a run can be repeated exactly. Ground at 0 m: if altitude reaches 0 with downward speed, mark `crashed` and stop.
- **Start:** after a reset the drone holds position at 10.0 m until the first command is accepted, like a vehicle held on a stand, so the nodes' boot time does not cost altitude.
- **Sensor:** every 20 ms, send altitude, vertical speed and plant status to both nodes.
- **Command hold and failsafe:** an accepted command is applied for at most `plant_hold_ms` after it arrives. After that thrust drops to 0 (motors idle) until a new command is accepted. This makes command gaps physically visible: with no failover the drone hits the ground about 1.6 s after its last command. A 66 ms gap costs under a centimetre by the time commands resume, but the drone is then falling at about 40 cm/s; with the reference controller the bottom of the dip is about 5 cm below target. An accepted command whose application payload is malformed is counted and not applied (a bug in the node, not a fault to simulate).
- **Epoch arbiter:** the plant keeps `(current_epoch, owner)`. A command is **accepted** if its epoch is greater than `current_epoch` (the sender becomes owner) or equal to it and the sender is the owner. Otherwise it is **rejected** and the sender is told the current epoch and owner.
- **Witness data:** every sensor packet carries `current_epoch`, `owner` and `last_accept_age_ms`.

Expect the real dips to be centimetres, not the 0.2 m shown in the mockups; those numbers were placeholders. The measured value is what goes in the README and video.

## Control law

PID on altitude error with hover feed-forward (`m·g`), derivative from the measured vertical speed, output clamped to 0–30 N, integral clamped to 3 N of correction and frozen while the output saturates. Gains kp 40, kd 14, ki 12 (natural frequency about 5.2 rad/s, damping about 0.94), tuned against the plant model: a 0.5 m step settles within 1 cm in 8 s, and a steady 0.3 N gust is trimmed out. Same code and gains on both nodes. The standby runs it on live sensor data so it is ready to command the moment it is promoted (no integrator jump: hot standby).

## Timing parameters (all config values)

| Name | Default | Notes |
|---|---|---|
| `cycle_ms` | 20 | Control and heartbeat period |
| `control_deadline_ms` | 15 | Control must check in within this after its cycle starts |
| `hang_cycles` | 3 | Missed check-ins before a restart (level 1) |
| `restart_budget_ms` | 150 | Restarted process must check in within this |
| `max_restarts` | 2 | Within the window; one more failure means level 2 |
| `restart_window_ms` | 2000 | |
| `health_fresh_ms` | 40 | Redundancy needs a Health pulse this recent to send a heartbeat |
| `takeover_misses` | 3 | Missed peer heartbeats before a detected takeover |
| `witness_quiet_ms` | 40 | Plant's last accepted command must be older than this |
| `boot_listen_ms` | 200 | |
| `plant_hold_ms` | 25 | How long the plant applies a command before failsafe |
| `takeover_limit_ms` | 100 | Pass/fail limit for detected takeover |
| `altitude_band_m` | 0.5 | Pass/fail limit for altitude deviation |

QEMU timing jitters. If tests fail on timing alone, loosen the limits in config and record the values used; do not change the logic to hide it.

## Stretch: clock-offset monitor

Every heartbeat carries the sender's monotonic time. Each node estimates the offset and drift of the peer's clock from received heartbeats (round trips via the peer's echo field, see docs/03), and reports it in its events. The dashboard plots it; drift beyond a threshold becomes a health input. On a single host both QEMU nodes share one oscillator, so real drift will be near zero; provide a fault that adds an artificial skew to one node's reported time. `ClockAdjust()` is the QNX API for slewing a clock; using it is optional.
