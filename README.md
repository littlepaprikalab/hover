# hover

A failover kit for QNX 8.0 control applications. Two QNX computers fly a simulated drone; when one fails, the other takes over in under 100 ms.

By Samantha Chan, for the QNX Global Hackathon 2026, category **Robotics & Medical**.

## Demo

**Video (2:56):** _the YouTube link is added here when the video is published._ It is recorded from the running system, with both nodes on QNX 8.0 in QEMU, in the dashboard's Logbook skin; its script is [`docs/video/script.md`](docs/video/script.md).

![The dashboard's Console during a gauntlet on the QNX nodes, paused after step 7](docs/screenshots/readme-console.png)

_The dashboard during a gauntlet on the QNX nodes, paused after step 7. Node B was in command and froze; Node A counted three missed heartbeats and took over under epoch 3, and the drone held its 10 m. More in [`docs/screenshots/`](docs/screenshots/)._

## What it does

A drone in flight or a surgical robot mid-operation can't just stop when its computer fails, so it carries two. The hard part is the switch: too late and the machine falls, too soon and both computers fight for control. hover is that switch, as a kit for any QNX control application.

Two QNX nodes, A and B, run identical software. One is **primary** and commands the drone; the other is a **hot standby**, running the same control loop with its output off. In a real vehicle both computers ride on board, wired to the motors, as redundant flight computers do. In this demo they are two QEMU virtual machines, and the drone is simulated by the test rig on the same host, over a virtual network that stands in for the vehicle's wiring. On each node, the `health` process watches the others and climbs a **recovery ladder**, smallest fix first:

| Level | When | What hover does | Node keeps command? |
|---|---|---|---|
| 0 | Control checks in later than 15 ms into its 20 ms cycle | Logs the missed deadline | Yes |
| 1 | A process misses 3 check-ins in a row, or exits | Kills and restarts just that process | Yes |
| 2 | A process needs a third restart within 2 s | Stops restarting and hands command to the standby on purpose | No: planned handover |
| 3 | The whole node goes silent | The **other** node takes over after 3 missed heartbeats | No: detected takeover |

The nodes send each other a heartbeat every 20 ms. The standby takes over only when it has missed 3 in a row *and* the drone reports it has accepted no command for more than 40 ms, so a cut cable between the nodes never causes a takeover on its own. Every takeover raises the **epoch**; every command carries its sender's epoch, and the drone obeys only the highest it has seen, so a primary that wakes up from a freeze still believing it is in charge is ignored and stands down.

The kit (`health`, `redundancy`, the I/O gateway `iogw`, and `faultd` for fault injection) knows nothing about drones. The application is one process, `control`, and its drone-specific part is one file, [`node/control/app_altitude.c`](node/control/app_altitude.c), behind `app_init()` and `app_step()`. A test rig on the Linux host simulates the drone and the arbiter that enforces epochs, injects faults, checks the results and serves the dashboard.

The **gauntlet** is ten faults and recoveries in one continuous flight, with no resets between them. For each step the rig states what should happen, injects the fault and checks the outcome against the packets and events it timestamps itself.

## Results

From the committed run record [`docs/evidence/20261123T054530Z-gauntlet/`](docs/evidence/20261123T054530Z-gauntlet/) ([`summary.md`](docs/evidence/20261123T054530Z-gauntlet/summary.md)): the gauntlet on QNX 8.0 in QEMU, **10 of 10 steps passed**. Times are measured by the rig, from the step's fault.

| Step | Fault | What happened | Measured | Limit |
|---|---|---|---|---|
| 1 | One missed deadline | Node A logs it (47 ms); no role change | dip 0.021 m | 0.1 m |
| 2 | Control task hangs | Health restarts control on A; A stays primary | back in **26 ms**; dip 0.073 m | 150 ms; 0.5 m |
| 3 | Control task keeps crashing | A gives up after two restarts and hands over; B takes command, epoch 2 | longest gap between commands **61 ms** | 160 ms |
| 4 | Recover Node A | A rejoins as standby (211 ms); no takeover | | |
| 5 | Standby goes silent | B warns "no standby" (75 ms); no role change | dip 0.007 m | 0.1 m |
| 6 | Recover Node A | A back on standby (24 ms) | | |
| 7 | Primary goes silent | A counts 3 missed heartbeats and takes over, epoch 3 | first command under the new epoch **81 ms** after the freeze | 100 ms |
| 8 | Stale primary wakes up | B sees the higher epoch and stands down | **21 ms** after it resumes | 200 ms |
| 9 | Cut the link | B reports the lost link (78 ms) but stays standby: no takeover in 2 s | longest gap between commands **20 ms** | 40 ms |
| 10 | Restore the link | A primary, B standby, epoch 3, all healthy (25 ms) | | |

Over more runs: in the M2 acceptance (Nov 23, 2026), 3 full test suites and 10 gauntlets ran in a row on QNX and all passed. Detected takeovers took 77.7–82.2 ms in the gauntlets and 73.7–92.1 ms in the suites; restarts took 24–26 ms. One known timing race can make a takeover wait for a fourth missed heartbeat (4 of 57 detected takeovers on QNX so far, the slowest at 96 ms, still under the limit); the gauntlet checks for exactly three, so it counts that run as a failure ([docs/04, "A late takeover"](docs/04-faults-and-gauntlet.md#a-late-takeover-gauntlet-nov-23-qnx)). Every range: [docs/04, "Limits used"](docs/04-faults-and-gauntlet.md#limits-used).

## Why QNX

- **Restart a part, not the computer.** Each node function is its own process, in its own address space. When control hangs or crashes, health kills and respawns just that process (back in 26 ms in the run above) while redundancy and the I/O gateway keep running and the node stays primary. Switching computers is the last resort, not the first.
- **Monitoring never blocks the control loop.** Check-ins are pulses: tiny one-way messages (`MsgSendPulse`). The one blocking exchange, control's request to the I/O gateway, is a `MsgSend` bounded to 10 ms with `TimerTimeout`, so a hung server cannot stall the cycle.
- **Timer pulses give the 20 ms cycle.** Each process is a single thread blocked in one `MsgReceive` on its own channel, where its timer, its sockets (through `ionotify`) and the other processes all arrive as pulses or messages.
- **Priorities that hold.** Health runs at `SCHED_FIFO` 50, above control at 45, so a control task stuck in a loop cannot starve the process meant to catch it. `posix_spawn` with `POSIX_SPAWN_SETSCHEDULER` gives a restarted process its own priority back.

## Where QNX is used

Everything QNX-specific is in [`node/qnx/`](node/qnx/), behind the interface in [`node/common/ipc.h`](node/common/ipc.h).

| What | File | Functions or tools |
|---|---|---|
| Periodic 20 ms cycle (health, control, redundancy, iogw) | [`node/qnx/glue.c`](node/qnx/glue.c#L135) (`fo_loop_add_timer`) | `timer_create` on `CLOCK_MONOTONIC` with a `SIGEV_PULSE_INIT` event at the process's own priority ([`pthread_getschedparam`](node/qnx/glue.c#L94)), `timer_settime` |
| Named channels | [`node/qnx/glue.c`](node/qnx/glue.c#L104) (`fo_loop_open`, `fo_conn_open`, `fo_conn_close`) | `name_attach` (`/dev/name/local/hover-A-control` and so on), `ConnectAttach` to the process's own channel for its timer and socket pulses, `name_open`, `name_close` |
| One receive loop per process | [`node/qnx/glue.c`](node/qnx/glue.c#L198) (`fo_loop_wait`, `fo_loop_reply`) | `MsgReceive` for pulses and messages on one channel, `MsgReply`, `MsgError` to refuse system messages, `ConnectDetach` on `_PULSE_CODE_DISCONNECT` |
| Control ↔ I/O gateway exchange (control and redundancy to iogw) | [`node/qnx/glue.c`](node/qnx/glue.c#L283) (`fo_conn_call`) | `MsgSend` bounded by `TimerTimeout` (`_NTO_TIMEOUT_SEND`, `_NTO_TIMEOUT_REPLY`, 10 ms) |
| Check-ins and health pulses | [`node/qnx/glue.c`](node/qnx/glue.c#L275) (`fo_conn_pulse`) | `MsgSendPulse`: control's check-in and the alive pulses of redundancy and iogw to health, health's level to redundancy, output on/off to iogw, faults from faultd |
| Socket readiness as pulses (iogw, redundancy, faultd) | [`node/qnx/glue.c`](node/qnx/glue.c#L176) (`fo_loop_add_fd`, `fo_loop_rearm`) | `ionotify` with `_NOTIFY_ACTION_POLLARM`, `MsgRegisterEvent` (required for server-delivered events in QNX 8.0) |
| Process start, restart and priorities | [`node/qnx/spawn.c`](node/qnx/spawn.c) (`fo_spawn`, `fo_sched_self`), [`node/health/main.c`](node/health/main.c#L30) (`spawn`, `stop`) | `posix_spawn` with `POSIX_SPAWN_SETSCHEDULER` and `SCHED_FIFO` (`posix_spawnattr_setflags`, `posix_spawnattr_setschedpolicy`, `posix_spawnattr_setschedparam`), so each process starts at its own priority; `pthread_setschedparam` for health itself; `kill` and `waitpid` to restart |
| Start and stop on the node | [`scripts/deploy.sh`](scripts/deploy.sh) | QNX's `on -d` (spawn detached) to start health, `slay -9` to stop |
| Node images | [`docs/06-environment.md`](docs/06-environment.md#qemu-and-the-two-nodes), [`scripts/start_nodes.sh`](scripts/start_nodes.sh) | `mkqnximage --type=qemu --arch=x86_64`; its `ifs.bin` booted headless in QEMU with KVM |
| Toolchain | [`node/Makefile`](node/Makefile) | `qcc -Vgcc_ntox86_64` (QNX SDP 8.0.0, GCC 12.2.0) |
| Evidence | [`docs/evidence/`](docs/evidence/) | run records produced on QNX 8.0 in QEMU |

On a node, `uname -a` prints `QNX node-a 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64`, and `pidin -F "%N %p %J"` shows control at `45f`, redundancy and iogw at `40f` and faultd at `10f` (`f` is FIFO). Health runs at 50; while it waits, `pidin` shows the priority of the last pulse it received, so it reads `50f` or `40f` ([docs/06, "First QNX build"](docs/06-environment.md#first-qnx-build)).

The Linux glue in [`node/posix/`](node/posix/) implements the same interface with Unix-domain datagram sockets, timerfd, `poll()` and `posix_spawn`, for testing only (see [Linux local mode](#linux-local-mode)).

## Architecture

![Deployment: two QNX 8.0 nodes in QEMU and the Python rig on one Linux host](docs/diagrams/deployment.svg)

| Process | Job | Priority (`SCHED_FIFO`) | Period |
|---|---|---|---|
| `health` | Starts and watches every other process; runs the recovery ladder; reports the node's health to redundancy | 50 | 20 ms timer |
| `control` | The application: the altitude control law. Gets the latest sensor reading from iogw and hands it the command | 45 | 20 ms timer |
| `redundancy` | Owns the node's role and epoch; sends and receives heartbeats; decides takeover, handover and stand-down; turns output on or off | 40 | 20 ms timer |
| `iogw` | The I/O gateway, the only process that talks to the drone; sends commands only while output is on | 40 | event driven |
| `faultd` | Applies faults sent by the rig to local processes. Test only | 10 | event driven |

More diagrams in [`docs/diagrams/`](docs/diagrams/): [inside one node](docs/diagrams/node-ipc.svg), [code layers](docs/diagrams/code-layers.svg), [roles and epochs](docs/diagrams/roles.svg), [a takeover cycle by cycle](docs/diagrams/takeover-timeline.svg). The architecture explainer is [`docs/architecture.pdf`](docs/architecture.pdf), and the specs, which settle every detail, are [`docs/01`](docs/01-overview.md) to [`docs/08`](docs/08-submission.md).

| Directory | What it holds |
|---|---|
| [`node/`](node/) | C11 code that runs on QNX: [`logic/`](node/logic/) (pure state machines, unit-tested on Linux), [`qnx/`](node/qnx/) (QNX glue), one directory per process |
| [`target/`](target/) | Node configuration for Node A and Node B |
| [`rig/`](rig/) | The Python test rig: drone simulator and arbiter, monitor, fault injector, scenario runner, dashboard server; [`scenarios/`](rig/scenarios/) holds the gauntlet and the suite |
| [`dashboard/`](dashboard/) | The web dashboard (static HTML, CSS and JavaScript, no build step) |
| [`scripts/`](scripts/) | Host scripts: network, start and stop the nodes, deploy, link cut; [`video/`](scripts/video/) records the demo video |
| [`docs/`](docs/) | Specs, diagrams, the evidence run records, screenshots |

## Build and run

### What we used

| Item | Version |
|---|---|
| QNX | QNX SDP 8.0.0 (`com.qnx.qnx800` 8.0.0.00141), free non-commercial license, installed in `~/qnx800` |
| Toolchain | `qcc` from SDP 8.0 (GCC 12.2.0), target `gcc_ntox86_64` |
| Target | Two QEMU x86_64 virtual machines with KVM, 2 vCPUs and 1 GB each, images built with `mkqnximage` |
| Host | Ubuntu 24.04 on a Google Cloud `n2-standard-4` with nested virtualization; QEMU 8.2.2 |
| Rig | Python 3.11 or later, with PyYAML and websockets ([`rig/requirements.txt`](rig/requirements.txt)) |

Installing QNX SDP 8.0 needs a QNX account and license, which this repository does not provide: see [docs/06, "QNX SDP 8.0"](docs/06-environment.md#qnx-sdp-80). Nothing from the SDP is in this repository.

### Once: host packages, node images, SSH, link-cut helper

```bash
git clone https://github.com/littlepaprikalab/hover.git
cd hover
sudo apt install -y qemu-system qemu-utils bridge-utils nftables python3-venv
sudo usermod -aG kvm $USER      # then log out and back in
python3 -m venv ~/hover-venv
~/hover-venv/bin/pip install -r rig/requirements.txt
sudo scripts/install_fo_link.sh   # lets the rig cut the link between the nodes (gauntlet step 9)

# Two node images (about 13 s each), with a node-only SSH key
source ~/qnx800/qnxsdp-env.sh
ssh-keygen -q -t ed25519 -N '' -C hover-nodes -f ~/.ssh/hover_nodes
mkdir -p ~/nodes/a ~/nodes/b
(cd ~/nodes/a && mkqnximage --noprompt --type=qemu --arch=x86_64 --cpu=2 --ip=10.10.0.11 \
    --hostname=node-a --ssh-ident=$HOME/.ssh/hover_nodes.pub --build)
(cd ~/nodes/b && mkqnximage --noprompt --type=qemu --arch=x86_64 --cpu=2 --ip=10.10.0.12 \
    --hostname=node-b --ssh-ident=$HOME/.ssh/hover_nodes.pub --build)
```

Then add the nodes to `~/.ssh/config`, so the scripts can reach them as `node-a` and `node-b`:

```
Host node-a
    HostName 10.10.0.11
Host node-b
    HostName 10.10.0.12
Host node-a node-b
    User root
    IdentityFile ~/.ssh/hover_nodes
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
    UserKnownHostsFile ~/.ssh/known_hosts_hover
    ConnectTimeout 5
```

### Each time: start the nodes, build, deploy, run the gauntlet

From the repository's root:

```bash
scripts/start_nodes.sh          # both nodes, headless, on the host bridge fobr0 (created with sudo)
ssh node-a uname -a             # wait until both nodes answer: QNX node-a 8.0.0 ...
source ~/qnx800/qnxsdp-env.sh
make -C node                    # qcc build of every node process, into node/build/qnx/bin/
scripts/deploy.sh               # copy them and the node config to /data/fo/ on both nodes, start health
source ~/hover-venv/bin/activate
cd rig
python -m rig run gauntlet
```

The gauntlet takes about 25 s. The rig prints each step's result and writes the run record to `runs/<UTC time>-gauntlet/` at the repository's root (exit status 0 if every step passed). If step 7 fails with `peer_misses=4`, that is the known late takeover (see Results): run the gauntlet again. A failed run leaves the nodes as they were, here Node B frozen; the next run starts with a reset that resumes it. `scripts/check_env.sh` checks the whole environment (SDP, both nodes, network, faults) and prints PASS or FAIL for each item.

To watch it on the dashboard, serve it from `rig/` and open it through an SSH tunnel from your own machine:

```bash
python -m rig serve             # dashboard on 127.0.0.1:8080; stop with Ctrl-C
```

```bash
gcloud compute ssh qnx-dev --zone=us-west1-b -- -L 8080:localhost:8080   # or ssh -L 8080:localhost:8080 <host>
```

Then open <http://localhost:8080/>, go to Scenarios and press **Run the gauntlet**. The Console screen injects single faults. [`rig/README.md`](rig/README.md) covers Cloud Shell's Web Preview. To stop the nodes: `scripts/stop_nodes.sh`.

## Linux local mode

Linux local mode exists for testing the logic only: the same node code, built against [`node/posix/`](node/posix/) (Unix-domain sockets and timerfd instead of QNX channels, pulses and timers), runs as two sets of Linux processes on 127.0.0.x, so the logic and the rig can be tested on any Linux machine. It ignores priorities and says nothing about timing on QNX. **The QNX build is the product;** the results, screenshots and video come from the QNX nodes.

With gcc, make and the venv above (plus `pip install pytest ruff` for the tests):

```bash
make test                                     # node logic unit tests, rig tests, lint
cd rig && python -m rig local --run gauntlet  # builds the Linux nodes, starts them, runs the gauntlet
```

## What was built during the hackathon

All of it. The repository starts on Nov 22, 2026, with the specs in [`docs/`](docs/); the node software, QNX glue, rig, dashboard, scripts, evidence and video were written from then on, for the QNX Global Hackathon 2026. The code was written with [Claude Code](https://claude.com/claude-code); the video's narration voice is from ElevenLabs.

## License

MIT, see [`LICENSE`](LICENSE).
