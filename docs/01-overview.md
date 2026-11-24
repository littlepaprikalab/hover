# 01 · Overview

## One sentence

A reusable failover kit for QNX 8.0 control applications: two QNX computers run the same control app, and when the one in command fails, in any of several ways, the other takes over within 100 ms. A simulated drone holding altitude is the reference application that proves it.

## Product framing (keep this consistent everywhere)

- **The product is the failover kit:** health monitoring and the recovery ladder, role and epoch management, the output gate, and the fault-injection test bench with its dashboard.
- **The drone is the reference application.** It exists to make failover visible and measurable: lost altitude is the cost of a late command. It is not the product.
- **Code boundary:** the kit must not know it is flying a drone. The application is one process (`control`) behind a small interface: "here is the latest input, give me this cycle's output, check in when done." Another app (a robot joint, an infusion pump simulation) should be able to replace it without touching Health, Redundancy or the I/O gateway.

## Why this project

The owner wrote flight software on VxWorks: the watchdog that switches control to another onboard computer when resets stop, and clock-drift detection for task scheduling. This project rebuilds that pattern on QNX 8.0 and shows what QNX's microkernel adds: a failing **process** can be restarted on its own, so switching **computers** becomes the last step of a recovery ladder instead of the first.

QNX already ships single-machine pieces (the High Availability Manager restarts processes; `wdtkick` kicks a hardware watchdog; `ClockAdjust()` slews the clock). What it does not ship is the layer between two machines: deciding who is in command, handing over, and making sure only one is obeyed. That layer is this project.

## The scenario

A drone holds a target altitude of 10.0 m. The plant (drone) simulator on the host sends altitude readings to both nodes every 20 ms. Each node runs the same control law. Only the primary's thrust commands are applied. The test rig injects faults and checks that:

- the right recovery happens (log, restart, hand over, take over),
- it happens within the time limits,
- the drone never goes long without a command and never leaves its altitude band,
- only one node is ever obeyed.

## Scope

**In scope (must ship):**
- Four node processes on QNX: Control, Health, Redundancy, I/O gateway; plus a small fault listener.
- The recovery ladder, levels 0–3 (docs/02).
- Epoch-based arbitration in the plant, including a stale primary waking up.
- Fault injection for every scenario in docs/04.
- Test suite mode and gauntlet mode, driven by YAML scripts.
- Web dashboard: console view and gauntlet view (docs/05), one skin.
- README, demo video under 3 minutes, build and run instructions.

**Stretch (only after the above works end to end):**
1. More dashboard skins (tokens are already specified).
2. Clock-offset monitor between the nodes, shown on the dashboard.
3. Use QNX's High Availability Manager for process restarts (if available in the image).
4. A written tutorial for the bonus prize (docs/08).

**Out of scope:** real hardware, real flight dynamics beyond one vertical axis, more than two nodes, security of the UDP links.

## Hackathon rules that constrain the code

From the official rules (owner has the full text):

- Must run on or target **QNX 8.0**, on any QNX-supported hardware **including QEMU**.
- Built or significantly updated between **Nov 2 and Dec 15, 2026**. This is a new project.
- **Public repo** on GitHub, GitLab or Bitbucket with an **open-source license** visible in the repo's About section.
- The repo **must show the project genuinely builds for or runs on QNX 8.0**, not merely mention it.
- **Build and run instructions** must state the QNX version, the target (QEMU) and the toolchain.
- The submission description must **point reviewers to the QNX-specific files, functions and output**.
- Demo video **under 3 minutes**, public on YouTube, showing it running on QNX. No copyrighted music or third-party trademarks without permission.
- All material in English.

## Judging criteria (equal weight)

| Criterion | What judges look for | How this project answers |
|---|---|---|
| Technological implementation | Real engineering; non-trivial; actually runs on QNX | Native QNX IPC and timers, measured timings, automated test runs |
| Design | A complete product, not a proof of concept | Dashboard that explains each fault before and after it runs |
| Potential impact | A real problem in a market QNX serves; why real-time | Fail-operational control for robots and drones; altitude loss as the cost of late commands |
| Innovation & AI creativity | Devpost's wording: "Is this a creative, non-obvious use of QNX and does the team show genuine understanding of the problem space they're working in?" It asks nothing about AI in the project | Recovery ladder built on microkernel process isolation: restart the broken part, so switching computers is the last resort; epoch arbitration; stale-primary handling |

Prizes the project can compete for: Robotics & Medical category, Grand Prize, the "Best use of QNX-specific technologies" bonus, and the "Best codelab / tutorial" bonus. A project can win at most one overall prize, one bonus prize and Community Choice.

## Glossary

| Term | Meaning here |
|---|---|
| Node | One QNX computer (a QEMU virtual machine): Node A or Node B |
| Primary | The node whose commands the drone obeys |
| Standby | The other node: running the same control law, output disabled |
| Cycle | One 20 ms control period |
| Heartbeat | Packet each node sends every cycle; sent only while the node's Health says it is sound |
| Epoch | Command generation number; +1 at every takeover; the drone obeys only the current epoch's owner |
| Plant | The simulated drone (control-engineering term for the thing being controlled) |
| Rig | The Python program on the Linux host: plant, arbiter, monitor, fault injector, runner, dashboard server |
| Gauntlet | One continuous flight with ten steps (faults and recoveries) in a fixed order, no resets |
| Suite | Each scenario run on its own, from a reset |
