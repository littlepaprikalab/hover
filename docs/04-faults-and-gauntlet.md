# 04 · Faults, scenarios and the gauntlet

## Two ways to run

| Mode | What it does | On a failed check | Purpose |
|---|---|---|---|
| **Suite** | Runs each scenario on its own, resetting between them | Records the failure, continues with the next scenario | Correctness evidence: a full pass/fail table |
| **Gauntlet** | Ten steps in one continuous flight, no resets | **Stops.** Injects nothing more, does not reset, keeps flying, and keeps recording for `record_after_failure_s` (5 s) after the verdict, so the record shows what the nodes did next | The demo, and proof that recovery leaves the system fit for the next failure |

Both read a YAML script from `rig/scenarios/` and run from the command line (`python -m rig run scenarios/gauntlet.yaml`) or from the dashboard. Same engine, same results format.

## Scenario catalogue

Targets name a **role** (`primary`, `standby`) or a **node** (`A`, `B`). The runner resolves roles to nodes at the moment of injection and records the mapping.

| ID | Name | Inject | Level tested | Expected outcome |
|---|---|---|---|---|
| `baseline_no_failover` | What happens without failover (demo only) | freeze standby, then freeze primary | none | Drone falls and hits the ground in about 1.5 s. Shows what is at stake. Not part of pass/fail totals |
| `missed_deadline` | One missed deadline | `delay_cycle` 30 ms on primary | 0 | Logged; no restart; no role change |
| `control_hang` | Control task hangs | `hang` control on primary | 1 | Control restarted, back within `restart_budget_ms`; primary keeps command |
| `control_crash_loop` | Control task keeps crashing | `crash_loop` control on primary | 2 | Primary yields; standby takes over (planned); epoch +1 |
| `primary_silent` | Primary goes silent | `freeze_node` primary | 3 | Standby takes over (detected) within `takeover_limit_ms`; epoch +1 |
| `standby_silent` | Standby goes silent | `freeze_node` standby | none | Primary keeps command and raises `no_standby` |
| `stale_primary` | Stale primary wakes up | `freeze_node` primary; after takeover, `resume_node` it | 3, then arbitration | Resumed node's commands are rejected; it stands down to standby |
| `link_cut` | Cut the link between nodes | `cut_link` | none | No takeover: standby sees through the plant that the primary is still commanding and raises `peer_link_lost`; epoch unchanged |

Fault semantics (from docs/03): `hang` is one-shot (it affects the running process; its restart is healthy). `crash_loop` persists until `clear` or `recover`.

## Script format

```yaml
name: gauntlet
mode: gauntlet               # gauntlet | suite
stop_on_failure: true        # gauntlet: true; suite: false
settle_s: 2.0                # steady flight required between steps
precondition_timeout_s: 5
step_timeout_s: 8
limits: {takeover_ms: 100, restart_ms: 150, altitude_dev_m: 0.5}
start: {primary: A, standby: B}
steps:
  - id: 1
    name: One missed deadline
    requires: {primary: A, standby: B}
    inject: {op: delay_cycle, target: primary, ms: 30}
    expect:
      - {event: deadline_missed, node: primary, within_ms: 100}
      - {no_event: role_change, node: any, for_ms: 1000}
      - {metric: altitude_dev_m, max: 0.1}
```

### Step lifecycle

1. **Check preconditions.** `requires` must hold (roles, and every listed node healthy) within `precondition_timeout_s`. If not, the step fails with a message saying what was expected and what was found. This catches mistakes in step order automatically.
2. **Inject.** Record `t0` = rig monotonic time immediately before the action (host actions) or before sending the fault datagram (faultd actions).
3. **Check expectations** as data arrives. Each check is `pending`, then `passed` or `failed`. A check that cannot pass any more fails immediately.
4. **Settle.** After all checks pass, wait until `settle_s` of steady flight has passed: no role changes, altitude within band.
5. Next step, or finish.

### Expectation vocabulary

| Form | Passes when |
|---|---|
| `{event: T, node: N, where: {...}, within_ms: X}` | An event of type T from node N, with matching fields, arrives within X ms of `t0` |
| `{no_event: T, node: N, for_ms: X}` | No such event arrives for X ms after `t0` |
| `{role: {A: PRIMARY, B: STANDBY}, by_ms: X}` | Heartbeats show those roles by X ms after `t0` |
| `{epoch: E}` | The plant's current epoch equals E at the end of the step, after settle. `E` may be relative: `"+1"` means the epoch at `t0` plus 1 |
| `{metric: M, max: V}` | The measured value is at most V |
| `{final_state: {primary: A, standby: B, epoch: E, all_healthy: true}, by_ms: X}` | All of it holds by X ms |

`node` may be `A`, `B`, `primary`, `standby` (resolved at injection), `any`, or `rig` for the rig's own events. In `role`, a node may also be `SILENT` (no fresh heartbeat, for example while frozen). A metric without `max` uses the script's `limits`.

Other script keys: `description` (free text), `reset_first` (gauntlet: reset before step 1, default true) and `reset_after` (reset once the run ends, used by the baseline demo so it leaves no node frozen). In YAML, quote the key `"on"` (as in `where: {"on": false}`): unquoted, YAML reads it as a boolean, and the loader rejects it.

### Metrics (all from rig receive times)

| Metric | Definition |
|---|---|
| `takeover_ms` | First command accepted by the plant under the new epoch, minus `t0` |
| `command_gap_ms` | Longest interval between consecutive accepted commands in `[t0, t0 + 2 s]` |
| `restart_ms` | `ms_to_checkin` from the `process_started` event |
| `altitude_dev_m` | Largest absolute difference between altitude and target in `[t0, end of settle]` |

## The gauntlet (fixed order)

Severity rises through the run; both handover directions are covered (A to B planned, B to A detected); every failure is followed by a recovery; the riskiest step (link cut) comes last; and the run ends where it started: one primary, one standby, all healthy.

| Step | Name | Requires | Inject | Expect |
|---|---|---|---|---|
| 1 | One missed deadline | A primary, B standby | `delay_cycle` 30 ms on primary | `deadline_missed` on A within 100 ms; no role change for 1 s; altitude within 0.1 m |
| 2 | Control task hangs | A primary, B standby | `hang` control on primary | `process_restart` on A within 100 ms; back within 150 ms; no role change for 1 s |
| 3 | Control task keeps crashing | A primary, B standby | `crash_loop` control on primary | A yields; B takes over (`planned`) within 3 s; B PRIMARY, A HALTED; epoch 2; command gap ≤ 160 ms (see "Limits used") |
| 4 | Recover Node A | B primary | `recover` A | A STANDBY within 1 s; A does not take command for 2 s; B clears `no_standby` |
| 5 | Standby goes silent | B primary, A standby | `freeze_node` standby (A) | B raises `no_standby` within 100 ms; no role change for 1 s; altitude within 0.1 m |
| 6 | Recover Node A | B primary | `resume_node` A | A STANDBY within 1 s; B clears `no_standby` |
| 7 | Primary goes silent | B primary, A standby | `freeze_node` primary (B) | A counts 3 misses and takes over (`detected`); `takeover_ms` ≤ 100; epoch 3 |
| 8 | Stale primary wakes up | A primary | `resume_node` B | B `stand_down` within 200 ms; A PRIMARY, B STANDBY within 500 ms; epoch still 3 |
| 9 | Cut the link | A primary, B standby | `cut_link` | B raises `peer_link_lost` within 200 ms; no takeover for 2 s; epoch still 3; command gap ≤ 40 ms (see "Limits used") |
| 10 | Restore the link | A primary, B standby | `restore_link` | B clears `peer_link_lost`; final state A primary, B standby, epoch 3, all healthy |

Write `rig/scenarios/gauntlet.yaml` from this table, and `rig/scenarios/suite.yaml` with one entry per catalogue scenario except `baseline_no_failover` (which gets its own `demo_baseline.yaml`).

### Changes from the dashboard mockups

The mockups (made before this spec) show nine steps. This spec has ten: step 8 (resume the frozen node) was missing, so step 9 would have run with Node B still frozen. The mockups also expected the link cut to cause a takeover; with the plant-witness rule (docs/02) the correct outcome is **no takeover**, which avoids ping-pong between the nodes. The dashboard must follow this spec, not the mockups.

## Limits used

Measured in Linux local mode (Nov 22, 2026; the link-cut gap again on Nov 23), and on QNX 8.0 in QEMU (Nov 23: the M2 acceptance runs, 3 suites and 10 gauntlets in a row, all passed; the step a value comes from is in brackets). No limit needed loosening for QEMU. After the process priorities (docs/02) went in, 3 suites and 4 gauntlets ran on QNX (Nov 23). The 3 suites and 3 gauntlets passed, with values inside the ranges below (detected takeover 75.2–92.9 ms, restart 25–27 ms, planned gap 72.1–79.2 ms in gauntlets and 81.8–100.0 ms in suites, link-cut gap 20.2–20.6 ms). One gauntlet failed at step 7 on timing ("A late takeover" below). The video's take (`20261123T222935Z-gauntlet`, in `docs/evidence/`; paused between steps for the narration) passed with a detected takeover of 95.5 ms, then the highest at the third missed heartbeat (A's third-miss tick fell 74.5 ms after the freeze; `20261124T053708Z-gauntlet` later measured 95.8 ms), a restart of 28 ms, a planned gap of 103.0 ms and a link-cut gap of 21.9 ms.

| Limit | Value | Measured, local | Measured, QNX in QEMU | Why |
|---|---|---|---|---|
| `takeover_ms` (detected) | 100 ms | 67–92 ms over 15 runs | 77.7–82.2 ms over 10 gauntlets (step 7); 73.7–92.1 ms over 3 suites (`primary_silent`) | 3 missed heartbeats at the standby's ticks, then its next control cycle |
| `command_gap_ms` (planned, crash loop) | 160 ms | 66–120 ms over 12 runs | 58.2–89.1 ms over 10 gauntlets (step 3); 100.3–120.5 ms over 3 suites | A sum of whole cycles: three crashes, each seen at a health tick (two restarts, then yield), then one cycle for redundancy to yield and one for the standby to take over. The first draft of this spec said 100 ms, which the design cannot meet reliably. Faster: health could reap a dead child the moment it exits instead of at its next tick |
| `command_gap_ms` (link cut) | 40 ms (was 30) | 20.2–21.8 ms over 13 runs; 30.7 and 33.5 ms in two more (Nov 23) | 20.3–21.9 ms over 10 gauntlets (step 9); 20.2–20.9 ms over 3 suites | Commands keep flowing; only jitter. The gap is whole 20 ms cycles plus jitter, so a single late command makes it up to 40 ms, and 30 ms left about 10 ms of headroom. Two of 15 local runs failed on one late arrival: 30.7 ms in a plain `make e2e`, and 33.5 ms with a browser redrawing on the same 4-core host (before the dashboard was throttled to 10 redraws a second); in the second, the rig's own plant loop also stalled for 42 ms. In local mode the rig and both nodes share the host and none is real-time scheduled, so host load shows up here whichever side is late. Two more runs after the change: 20.2 and 22.4 ms. At 40 ms one late command passes and a missed one sits right at the limit. Split brain is caught by the step's other checks (no takeover for 2 s, epoch unchanged), not by this one |
| `restart_ms` | 150 ms | — | 24–26 ms over 13 runs (gauntlet step 2, suite `control_hang`) | `ms_to_checkin` of the restarted control: spawn plus its first cycle |
| `altitude_dev_m` | 0.5 m (0.1 m where a step says so) | — | at most 0.076 m (gauntlet step 2, the control hang); 0.019–0.021 m for a missed deadline; 0.004–0.008 m with the standby frozen | The dip while the primary's control is restarted is the largest; handovers cost less |

### A late takeover (gauntlet, Nov 23, QNX)

In `20261123T092926Z-gauntlet`, step 7 failed: Node A took over at its **fourth** missed heartbeat, not the third (`peer_misses=4`; the check asks for 3). The takeover itself was correct and its `takeover_ms` was 96 ms, under the 100 ms limit. The cause is the plant witness (docs/02, condition 2), not the priorities change. The plant stamps an accepted command at its own 20 ms cycle, and the cycle that accepted B's last command ran 0.7 ms after the freeze. Its next two sensor packets reported ages of 19 and 39 ms, so only the third (59.6 ms after the freeze) passed `witness_quiet_ms` (> 40). That came 4.2 ms after A's third-miss tick (55.4 ms), so A waited one more cycle.

Over the 35 detected takeovers in the QNX records so far, the first "quiet" report arrived between 2.8 and 34.3 ms before the third-miss tick, and 4.2 ms after it in this run. The closest earlier call was +2.8 ms, in a suite before the priorities change. Where the freeze falls in the cycle decides it. docs/02 ("Why condition 2 exists") used to say the reported age always passes `witness_quiet_ms` before the standby has counted `takeover_misses` missed heartbeats; it now describes this case. The owner chose to change nothing (Nov 23): no limit, no logic and no `witness_quiet_ms` change. The step keeps its exact `peer_misses=3` check, so a take that slips fails and is run again.

It happened again on Nov 24, in the M4 fresh-clone check (docs/07): `20261124T005457Z-gauntlet` failed step 7 with `peer_misses=4`; `takeover_ms` was 88 ms. B's last command reached the plant 1.6 ms before the freeze, and the next three sensor packets reported 10, 29 and 50 ms. The third reached the rig 48.9 ms after the freeze, 0.6 ms before A's third-miss heartbeat (49.5 ms), but A's tick still ran before that packet reached A, so A waited one more cycle. Seen from the rig, a margin under a millisecond is not enough. The next run from the same clone passed 10/10 (`20261124T005547Z-gauntlet`). That makes 2 of 39 detected takeovers on QNX with a fourth miss; the closest call that still took over at the third is +2.8 ms.

It happened twice more. `20261124T053731Z-gauntlet` (Nov 24, the last of three gauntlets run in a row) failed step 7 with `peer_misses=4` and a `takeover_ms` of 92 ms. `20261126T015859Z-gauntlet` (Nov 26, the Chart video's first take) failed the same way at 94 ms; the recorder ran it again, and the next take passed 10/10 (`20261126T015947Z-gauntlet`, in `docs/evidence/`). In both, the first "quiet" report reached the rig 1.2 ms after A's third-miss heartbeat. Counting every detected takeover in the QNX records so far (Nov 26), **4 of 57** came at the fourth miss, at 88, 92, 94 and 96 ms. The slowest, 96 ms, is under the 100 ms limit. No limit changed.

The same race shows in Linux local mode: 1 of 11 gauntlets on Nov 23 failed step 7 this way (`takeover_ms` 83 ms, `peer_misses=4`). B's last command was accepted 1.2 ms before the freeze; at A's third-miss tick (43.6 ms) its latest plant report, from 28.6 ms, still said 29 ms. So A also raised `peer_link_lost` at that tick, one cycle before it took over: in these runs a genuine primary failure briefly shows on the dashboard as a lost link.

## Suite reset between scenarios

The gauntlet runs the same reset once before step 1 (`reset_first`, default true).

1. `cut_link`, so neither node hears the other's old processes while they restart; `resume_node` both nodes.
2. Wait until both nodes send heartbeats (a node that was just started needs a moment), for up to `reset_silent_wait_s` (2 s). A node still silent then is reset all the same: one whose redundancy process was given up (a crash loop of redundancy) sends no heartbeats, and only the reset brings it back.
3. Reset the plant (altitude 10.0 m, speed 0, epoch 0, no owner) and **hold** it: no sensor packets, commands ignored.
4. `soft_reset` both nodes, sending it again to a node whose faultd does not reply in time, until `reset_timeout_s`: the reply, not a heartbeat, shows the node can take the reset. A second copy is harmless, because faultd applies the reset before it replies, so every copy lands while the plant is held. Wait for the `boot` event from each, then release the plant. Node A's boot listen ends after that, so it finds the plant unowned at epoch 0 and becomes primary at epoch 1; B becomes standby.
5. Wait until heartbeats **sent after the reboot** show A PRIMARY and B STANDBY, both healthy, and a plant report **received after the reset began** shows the drone flying under A. (Heartbeats from the old processes stay fresh for up to `hb_fresh_ms`, and the held plant sends no reports, so its last one still shows the old A flying; counting either would end the reset before the new processes are up.)
6. `restore_link`; wait until A no longer reports `no_standby` and B no longer reports `peer_link_lost`.
7. Settle (`settle_s`), then start the scenario.

If any of these steps fails, the reset reports what failed and still restores the link, so a failed reset never leaves the nodes cut off from each other.

## Run records

Every run writes `runs/<UTC timestamp>-<script name>/`:

| File | Content |
|---|---|
| `events.jsonl` | every node and rig event, with `rx_ns` |
| `heartbeats.csv` | every heartbeat copy received |
| `plant.csv` | per plant cycle: altitude, thrust, owner, epoch, last accept age |
| `results.json` | per step and check: state, measured value, limit |
| `summary.md` | a human-readable table of results, ready to paste into the README |
| `commands.csv` | every command the plant arbitrated: node, epoch, result |

`events.jsonl` also holds the rig's own events, with `"node": "rig"`: `run_started`, `run_finished`, `reset_started`, `reset_done`, `step_started`, `step_passed`, `step_failed`, `inject` (every fault, with its target), `plant_reset`, `plant_crashed`, and `run_paused` / `run_resumed` (the dashboard's "Pause after this step").

A run's `state` in `results.json` is `passed`, `failed`, or `stopped` when the dashboard's "Stop and reset" ended it. A run that stops on a failure announces its verdict (`run_finished`) at once and writes `results.json` and `summary.md` once the extra recording ends. `results.json` and `summary.md` name the script by its path in the repository (`rig/scenarios/gauntlet.yaml`). In `summary.md`, a failed step's checks that never ran are marked "(not checked)". Expectations can name them: `{event: plant_crashed, node: rig, within_ms: 3000}`.

## Running

From `rig/`: `python -m rig local --run gauntlet suite` (Linux local mode: builds the nodes, starts them, runs the scripts), `python -m rig run gauntlet` (QEMU nodes already running), `python -m rig check scenarios/*.yaml` (validate only). Exit status 0 means every script passed. A script is a path or a name in `rig/scenarios/`.

With the dashboard (docs/05) on port 8080: `python -m rig local --serve` (Linux local mode) or `python -m rig serve` (QEMU nodes). Either takes `--run SCRIPT...` to start scripts through the dashboard server, `--port` and `--bind`, and keeps serving until Ctrl-C.

`--limit NAME=VALUE` (on `local`, `run` and `serve`) overrides a limit in every script, for example `--limit takeover_ms=10` to force the gauntlet to stop at step 7 and show the stopped-on-failure state (docs/07, M3). It only affects checks that use the script's `limits`; a check with its own `max` keeps it.

`runs/` is git-ignored. Six runs are committed as evidence under `docs/evidence/`: the M2 acceptance run the README quotes, the first video's take, and the gauntlets and baseline the final video's cuts quote (its README says which is which).
