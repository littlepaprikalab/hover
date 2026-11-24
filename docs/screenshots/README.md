# Dashboard screenshots

Taken on Nov 23, 2026 from the rig's dashboard, with both nodes running QNX 8.0 in QEMU on qnx-dev: headless Chromium, 1360 px wide at device scale factor 2, Chart skin.

| File | Shows | Run record |
|---|---|---|
| `gauntlet-passed.png` | Scenarios: the gauntlet passed, 10 of 10 steps and 34 of 34 checks, with the flight timeline and the step 7 handover close-up | `20261123T093152Z-gauntlet` |
| `gauntlet-stopped-on-failure.png` | Scenarios: the gauntlet stopped at step 7 by a forced failure (`--limit takeover_ms=10`), with Node A still flying the drone and the run record offered for download | `20261123T093239Z-gauntlet` |
| `console-primary-goes-silent.png` | Console: the run paused right after step 7, "Primary goes silent". Node B is frozen, Node A took command at +77 ms after 3 missed heartbeats, epoch 3 | `20261123T093152Z-gauntlet` |
| `readme-console.png` | The top of `console-primary-goes-silent.png` (the three cards: Node A in command, Node B failed, the drone), cropped and scaled to 1600 px wide for the README | `20261123T093152Z-gauntlet` |

The run was paused after step 7 for the Console screenshot ("Pause after step"), so Node B stayed frozen a few seconds longer than in an unpaused run.
