# CLAUDE.md: brief for the coding session

Read this file first, then the docs in `docs/` in numbered order. They are the source of truth for this project. If something you find in the code or in QNX's documentation contradicts them, stop and say so instead of silently picking one.

## What we are building

A **reusable failover kit for QNX 8.0 control applications**, demonstrated on a redundant flight computer pair. The kit is the product; a simulated drone holding altitude is the reference application that makes failover visible. Keep the kit (health, redundancy, I/O gateway, fault injection) independent of the drone: the drone-specific code lives only in `control` and in the rig's plant model.

Two QNX nodes (Node A and Node B) run identical software. One is **primary** and commands a simulated drone holding altitude. The other is a **hot standby**. A health-gated watchdog, a recovery ladder and an epoch-based command arbiter make sure the drone keeps flying when the primary fails, whether it fails slowly (a task hangs or crashes) or all at once (the node freezes).

A test rig on the Linux host runs the drone simulator, injects faults, checks expectations, and serves a web dashboard. A scripted **gauntlet** runs ten steps of faults and recoveries in one continuous flight.

Entry for the QNX Global Hackathon 2026 (Devpost). Category: **Robotics & Medical**. Deadline: **Dec 15, 2026, 2:00 PM Eastern (11:00 AM Pacific)**.

## Read in this order

| File | What it settles |
|---|---|
| `docs/01-overview.md` | Goal, hackathon rules that constrain the code, judging criteria |
| `docs/02-architecture.md` | Processes, roles, recovery ladder, epoch rules, timing |
| `docs/03-interfaces.md` | Every packet and port, byte for byte |
| `docs/04-faults-and-gauntlet.md` | Fault catalogue, scenario script format, runner behaviour |
| `docs/05-dashboard.md` | Dashboard screens, data it needs, skin tokens |
| `docs/06-environment.md` | Google Cloud VM, QNX SDP 8.0, two QEMU nodes, networking |
| `docs/07-build-plan.md` | Milestones with acceptance tests |
| `docs/08-submission.md` | README, video and tutorial requirements |

## Repository layout (create it this way)

```
CLAUDE.md
Makefile                  `make test`: Linux unit tests, rig tests and lint in one command
README.md                 judge-facing; written in milestone M4 (see docs/08)
LICENSE                   MIT, unless the owner says otherwise
docs/                     these specs
node/                     C11 code that runs on QNX
  common/                 protocol.h, config, logging, time helpers
  logic/                  pure state machines, no OS calls (unit-tested on Linux)
  qnx/                    QNX glue: channels, pulses, timers, spawn, HAM
  posix/                  Linux glue for local testing only (see "Testing without QNX")
  control/ health/ redundancy/ iogw/ faultd/   one directory per process
  tests/                  unit tests for common/ and logic/, run on Linux
  Makefile                builds with qcc for x86_64 QNX 8.0; `make HOST=linux` for local
target/                   QNX image additions, startup script, node-a.conf, node-b.conf
rig/                      Python 3.11+ test rig
  rig/                    package: plant, arbiter, monitor, faults, runner, server
  scenarios/              gauntlet.yaml, suite.yaml
  tests/                  pytest
dashboard/                static HTML/CSS/JS served by the rig, no build step
scripts/                  host scripts: start/stop nodes, network, deploy, freeze/resume
```

## Non-negotiable rules

1. **The nodes must genuinely run on QNX 8.0.** The judges check for QNX-specific code. Node processes use QNX native IPC (channels, pulses), QNX timers, and QNX process management. Keep that code in `node/qnx/` and name it clearly so the README can point to it.
2. **Never guess a QNX API.** QNX 8.0 differs from older QNX versions and from Linux. Before using any QNX function, header or utility, check the QNX 8.0 documentation (qnx.com/developers/docs/8.0). If you can't confirm it, write the code behind a clearly marked `TODO(verify-qnx)` and tell the owner.
3. **Logic is separate from OS glue.** Role decisions, the recovery ladder, epoch rules and deadline checks live in `node/logic/` as pure functions over explicit state and inputs. No sockets, clocks or IPC inside them. This makes them unit-testable on Linux.
4. **Every number in `docs/02-architecture.md` → "Timing parameters" is a config value**, not a literal in code.
5. **All times are monotonic.** Use `CLOCK_MONOTONIC` on nodes and `time.monotonic_ns()` in the rig. Never use wall-clock time for timing logic.
6. **The rig is the single timekeeper for measurements.** It timestamps every packet it receives on arrival. Node timestamps are carried for the clock-offset stretch goal only.
7. **No real secrets or credentials in the repo.** The repo will be public.
8. **Never commit anything from the QNX SDP installation**: headers, libraries, tools, license files or generated QNX images. They are licensed to the owner, not ours to redistribute. Our own source, build files and the binaries we compile are fine.
9. **Ask before** changing a wire format, renaming a scenario, or changing the gauntlet order. The dashboard, scripts and docs depend on them.

## Testing without QNX

The coding session may run on a machine without QNX. So:

- `node/logic/` is plain C11 with unit tests that build and run on Linux (`make -C node HOST=linux test`).
- `node/posix/` is a Linux implementation of the same glue interface (Unix-domain datagram sockets, timerfd, `poll()` and `posix_spawn` instead of QNX channels, pulses and timers). With it, both nodes can run as Linux processes against the rig for end-to-end tests in CI.
- The rig's tests (`pytest`) cover the plant, arbiter, expectation checker and scenario runner without any nodes.
- **The QNX build is the product.** The Linux glue exists to test logic, and the README must say so. Freezing a node is done differently on Linux (`SIGSTOP` on the node's processes) than on QEMU (`SIGSTOP` on the QEMU process); the rig hides this behind one interface.

## Conventions

- C11, `-Wall -Wextra -Werror`, no dynamic allocation after startup in the control path.
- Python: type hints, `ruff` and `pytest`; dependencies pinned in `rig/requirements.txt` (keep them few: `websockets`, `pyyaml`).
- Logs are one JSON object per line.
- Every commit message ends with the attribution lines the session is configured to add.

## Definition of done for any task

- Builds for QNX (`make -C node`) and Linux (`make -C node HOST=linux`) without warnings.
- Logic tests and rig tests pass.
- If behaviour changed, the matching doc in `docs/` is updated in the same commit.
- If the architecture explainer changed (`docs/architecture.html` or `docs/diagrams/*.svg`), `docs/architecture.pdf` is exported again with `scripts/export_architecture_pdf.py` and committed with it. `make test` fails until it is.
