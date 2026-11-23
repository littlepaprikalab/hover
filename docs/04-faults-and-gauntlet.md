# 04 · Faults, scenarios and the gauntlet

## Two ways to run

| Mode | What it does | On a failed check | Purpose |
|---|---|---|---|
| **Suite** | Runs each scenario on its own, resetting between them | Records the failure, continues with the next scenario | Correctness evidence: a full pass/fail table |
| **Gauntlet** | Ten steps in one continuous flight, no resets | **Stops.** Injects nothing more, does not reset, keeps flying, saves the last 10 s of data | The demo, and proof that recovery leaves the system fit for the next failure |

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
| `{epoch: E}` | The plant's current epoch equals E when the step's other checks finish |
| `{metric: M, max: V}` | The measured value is at most V |
| `{final_state: {primary: A, standby: B, epoch: E, all_healthy: true}, by_ms: X}` | All of it holds by X ms |

`node` may be `A`, `B`, `primary`, `standby` (resolved at injection) or `any`.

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
| 3 | Control task keeps crashing | A primary, B standby | `crash_loop` control on primary | A yields; B takes over (`planned`) within 3 s; B PRIMARY, A HALTED; epoch 2; command gap ≤ 100 ms |
| 4 | Recover Node A | B primary | `recover` A | A STANDBY within 1 s; A does not take command for 2 s; B clears `no_standby` |
| 5 | Standby goes silent | B primary, A standby | `freeze_node` standby (A) | B raises `no_standby` within 100 ms; no role change for 1 s; altitude within 0.1 m |
| 6 | Recover Node A | B primary | `resume_node` A | A STANDBY within 1 s; B clears `no_standby` |
| 7 | Primary goes silent | B primary, A standby | `freeze_node` primary (B) | A counts 3 misses and takes over (`detected`); `takeover_ms` ≤ 100; epoch 3 |
| 8 | Stale primary wakes up | A primary | `resume_node` B | B `stand_down` within 200 ms; A PRIMARY, B STANDBY within 500 ms; epoch still 3 |
| 9 | Cut the link | A primary, B standby | `cut_link` | B raises `peer_link_lost` within 200 ms; no takeover for 2 s; epoch still 3; command gap ≤ 30 ms |
| 10 | Restore the link | A primary, B standby | `restore_link` | B clears `peer_link_lost`; final state A primary, B standby, epoch 3, all healthy |

Write `rig/scenarios/gauntlet.yaml` from this table, and `rig/scenarios/suite.yaml` with one entry per catalogue scenario except `baseline_no_failover` (which gets its own `demo_baseline.yaml`).

### Changes from the dashboard mockups

The mockups (made before this spec) show nine steps. This spec has ten: step 8 (resume the frozen node) was missing, so step 9 would have run with Node B still frozen. The mockups also expected the link cut to cause a takeover; with the plant-witness rule (docs/02) the correct outcome is **no takeover**, which avoids ping-pong between the nodes. The dashboard must follow this spec, not the mockups.

## Suite reset between scenarios

1. `restore_link`; `resume_node` both nodes.
2. Reset the plant: altitude 10.0 m, speed 0, epoch 0, no owner.
3. `soft_reset` both nodes. Node A boots as initial primary at epoch 1; B as standby.
4. Wait until A is PRIMARY, B is STANDBY and the altitude has settled, then start the scenario.

## Run records

Every run writes `runs/<UTC timestamp>-<script name>/`:

| File | Content |
|---|---|
| `events.jsonl` | every node and rig event, with `rx_ns` |
| `heartbeats.csv` | every heartbeat copy received |
| `plant.csv` | per plant cycle: altitude, thrust, owner, epoch, last accept age |
| `results.json` | per step and check: state, measured value, limit |
| `summary.md` | a human-readable table of results, ready to paste into the README |

`runs/` is git-ignored except for one committed example run used as evidence in the README.
