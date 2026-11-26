# demo_baseline: PASSED (2/2 steps passed)

Run 2026-11-26T05:11:12Z, qemu nodes, script `rig/scenarios/demo_baseline.yaml`.

## baseline_no_failover: What happens without failover (demo only) (passed)

| Step | Name | Result | Checks |
|---|---|---|---|
| 1 | Standby goes silent | passed | ✓ no_standby on A, on=true within 200 ms (at 59 ms) |
| 2 | Primary goes silent, with no standby left | passed | ✓ plant_crashed on rig within 3000 ms (at 1569 ms)<br>✓ no takeover on A/B for 2500 ms |
