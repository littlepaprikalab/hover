# gauntlet: PASSED (10/10 steps passed)

Run 2026-11-26T03:17:30Z, qemu nodes, script `rig/scenarios/gauntlet.yaml`.

| Step | Name | Result | Checks |
|---|---|---|---|
| 1 | One missed deadline | passed | ✓ deadline_missed on A within 100 ms (at 37 ms)<br>✓ no role_change on A/B for 1000 ms<br>✓ altitude_dev_m ≤ 0.1 (measured 0.019 m) |
| 2 | Control task hangs | passed | ✓ process_restart on A, process="control", reason="hang" within 100 ms (at 75 ms)<br>✓ process_started on A, process="control" within 300 ms (at 98 ms)<br>✓ restart_ms ≤ 150 (measured 26 ms)<br>✓ no role_change on A/B for 1000 ms<br>✓ altitude_dev_m ≤ 0.5 (measured 0.066 m) |
| 3 | Control task keeps crashing | passed | ✓ yield_requested on A within 3000 ms (at 48 ms)<br>✓ takeover on B, kind="planned" within 3000 ms (at 79 ms)<br>✓ A HALTED, B PRIMARY by 3000 ms (at 88 ms)<br>✓ plant epoch 2<br>✓ command_gap_ms ≤ 160 (measured 101 ms) |
| 4 | Recover Node A | passed | ✓ A STANDBY by 1000 ms (at 215 ms)<br>✓ no takeover on A for 2000 ms<br>✓ no_standby on B, on=false within 1000 ms (at 226 ms) |
| 5 | Standby goes silent | passed | ✓ no_standby on B, on=true within 100 ms (at 69 ms)<br>✓ no role_change on A/B for 1000 ms<br>✓ altitude_dev_m ≤ 0.1 (measured 0.003 m) |
| 6 | Recover Node A | passed | ✓ A STANDBY by 1000 ms (at 25 ms)<br>✓ no_standby on B, on=false within 1000 ms (at 41 ms) |
| 7 | Primary goes silent | passed | ✓ takeover on A, kind="detected", peer_misses=3 within 500 ms (at 55 ms)<br>✓ takeover_ms ≤ 100 (measured 74 ms)<br>✓ A PRIMARY by 1000 ms (at 57 ms)<br>✓ plant epoch 3 |
| 8 | Stale primary wakes up | passed | ✓ stand_down on B within 200 ms (at 23 ms)<br>✓ A PRIMARY, B STANDBY by 500 ms (at 25 ms)<br>✓ plant epoch 3 |
| 9 | Cut the link | passed | ✓ peer_link_lost on B, on=true within 200 ms (at 93 ms)<br>✓ no takeover on A/B for 2000 ms<br>✓ plant epoch 3<br>✓ command_gap_ms ≤ 40 (measured 25 ms) |
| 10 | Restore the link | passed | ✓ peer_link_lost on B, on=false within 500 ms (at 41 ms)<br>✓ final state: A primary, B standby, epoch 3, all healthy by 1000 ms (at 34 ms) |
