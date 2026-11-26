# Evidence: run records on QNX 8.0

Six complete run records, all produced with both nodes running **QNX 8.0** in QEMU. Five are gauntlets (docs/04) in which all ten steps passed. The sixth is the no-failover baseline the video shows.

| Run | What it is | Software |
|---|---|---|
| [`20261123T054530Z-gauntlet/`](20261123T054530Z-gauntlet/) ([summary](20261123T054530Z-gauntlet/summary.md)) | The M2 acceptance run (docs/07): the last of ten gauntlets in a row. The README's Results table quotes it. | node and target at `b82b984`, rig at `4f5fce4` |
| [`20261123T222935Z-gauntlet/`](20261123T222935Z-gauntlet/) ([summary](20261123T222935Z-gauntlet/summary.md)) | The first demo video's take (Nov 23): run from the dashboard and paused after each narrated step (2, 3, 7, 8 and 9) for the narration. That video's captions quoted it. | node, target and rig at `b87fc8f` |
| [`20261126T031730Z-gauntlet/`](20261126T031730Z-gauntlet/) ([summary](20261126T031730Z-gauntlet/summary.md)) | **The submitted video's run**: the Logbook cut (Nov 26), paused the same way. | node and target at `b87fc8f`, rig at `3009257` |
| [`20261126T051112Z-demo_baseline/`](20261126T051112Z-demo_baseline/) ([summary](20261126T051112Z-demo_baseline/summary.md)) | **The submitted video's baseline**: what happens without failover, from the Logbook cut (Nov 26). | node and target at `b87fc8f`, rig at `38f4333` |
| [`20261126T015947Z-gauntlet/`](20261126T015947Z-gauntlet/) ([summary](20261126T015947Z-gauntlet/summary.md)) | The Chart cut's run (Nov 26), paused the same way. | node and target at `b87fc8f`, rig at `b49533d` |
| [`20261126T022245Z-gauntlet/`](20261126T022245Z-gauntlet/) ([summary](20261126T022245Z-gauntlet/summary.md)) | The Placard cut's run (Nov 26), paused the same way. | node and target at `b87fc8f`, rig at `b49533d` |

## The M2 acceptance run

`20261123T054530Z-gauntlet` is the last of the ten gauntlet runs in the M2 acceptance (docs/07). All ten passed, and so did three suite runs and the baseline demo run in the same session. docs/04 ("Limits used") lists the measured values over all of them.

### Where it ran

| Item | Value |
|---|---|
| Nodes | Two QEMU x86_64 virtual machines (KVM, 2 vCPUs, 1 GB each) on the host bridge `fobr0`: Node A 10.10.0.11, Node B 10.10.0.12 (docs/06) |
| Node OS | QNX 8.0.0 (`uname -a`: `QNX node-a 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64`), images built with `mkqnximage` |
| Toolchain | QNX SDP 8.0.0, `qcc -Vgcc_ntox86_64` (GCC 12.2.0) |
| Node software | `node/` and `target/` as at commit `b82b984`, built with `make -C node` and copied with `scripts/deploy.sh` |
| Rig | `rig/` as at commit `4f5fce4`, on the host (Ubuntu 24.04, Google Cloud `n2-standard-4`) |

`20261123T054530Z-gauntlet` was produced with:

```
scripts/start_nodes.sh
source ~/qnx800/qnxsdp-env.sh && make -C node && scripts/deploy.sh
cd rig && python -m rig run gauntlet
```

### Highlights

| Step | Measured | Limit |
|---|---|---|
| 2: control task hangs, restarted | back in 26 ms; dip 0.073 m | 150 ms; 0.5 m |
| 3: control keeps crashing, planned handover A → B | longest gap between commands 61 ms | 160 ms |
| 7: primary goes silent, detected takeover B → A | first command under the new epoch 81 ms after the freeze | 100 ms |
| 8: stale primary wakes up | stands down 21 ms after it resumes | 200 ms |
| 9: link cut | no takeover; longest gap 20 ms | 40 ms |

## The first video's take

`20261123T222935Z-gauntlet` ran on the same two nodes and host as the M2 acceptance run, after the process priorities (docs/02) went in. The node software was built with `make -C node` and copied with `scripts/deploy.sh` from a checkout at `b87fc8f`, and the rig (`python -m rig serve`) was started from the same checkout at 22:00 UTC. `scripts/video/record.py` drove the dashboard in a headless browser and ran the gauntlet through it, at `6e6bb96`; main had moved there by 22:28 UTC, changing nothing in the rig but a test, and the rig kept running the code it had loaded.

The dashboard's "pause after step" was on for the steps the narration explains: the rig holds before the next step starts while the flight carries on, and resumes when the narration moves on (`run_paused` and `run_resumed` in `events.jsonl`). Every fault and check runs as in an unpaused run; only the time between steps is longer.

### Highlights

| Step | Measured | Limit |
|---|---|---|
| 2: control task hangs, restarted | back in 28 ms; dip 0.066 m | 150 ms; 0.5 m |
| 3: control keeps crashing, planned handover A → B | longest gap between commands 103 ms | 160 ms |
| 7: primary goes silent, detected takeover B → A | first command under the new epoch 95.5 ms after the freeze | 100 ms |
| 8: stale primary wakes up | stands down 23 ms after it resumes | 200 ms |
| 9: link cut | no takeover; longest gap 22 ms | 40 ms |

When it ran, the takeover in step 7 had the highest `takeover_ms` measured on QNX for a takeover at the third missed heartbeat: where the freeze fell in the heartbeat cycle put A's third-miss tick 74.5 ms after the freeze (49.5–74.5 ms over the QNX records then), and its first command followed one control cycle later (docs/04, "Limits used"). A later gauntlet, `20261124T053708Z` (not committed), measured 95.8 ms.

## The final videos' runs

The final video was cut in three dashboard skins (docs/05), each from its own gauntlet take. The submitted video is the **Logbook** cut. The run each cut shows is the one its on-screen labels quote:

- "Step 2 · … back in N ms" and the node card's "restarted in N ms" are `restart_ms` from step 2.
- "Step 7 · … A takes over in N ms" is `takeover_ms` from step 7.
- "Ground hit N s after the main computer froze" and the results card's crash tile are the baseline's `plant_crashed` time in step 2, in seconds to one decimal.

| Cut | Gauntlet run | Restart (step 2) | Takeover (step 7) | Baseline run | Time to the ground |
|---|---|---|---|---|---|
| **Logbook (submitted)** | `20261126T031730Z-gauntlet` | 26 ms | 74 ms (73.9) | `20261126T051112Z-demo_baseline` | 1.6 s (1569 ms) |
| Chart | `20261126T015947Z-gauntlet` | 25 ms | 76 ms (76.1) | `20261126T050211Z-demo_baseline`, not committed | 1.6 s (1573 ms) |
| Placard | `20261126T022245Z-gauntlet` | 26 ms | 75 ms (74.9) | `20261126T052010Z-demo_baseline`, not committed | 1.6 s (1568 ms) |

### Where they ran

They ran on the same two nodes and host as the runs above.

- **Node software.** It was built with `make -C node` at `b87fc8f` (Nov 23, 21:59 UTC). Since then `node/` and `target/` have changed only in `target/README.md`. Before each cut, `scripts/deploy.sh` copied the binaries to the nodes and restarted them.
- **Rig and recorder.** Each time, the rig (`python -m rig serve`) and `scripts/video/record.py` started from the checkout as it was then:
  - `b49533d` for the Chart and Placard gauntlets;
  - `3009257` for the Logbook gauntlet;
  - `38f4333` for the baselines.

  `rig/` and `dashboard/` are the same in all three commits.
- **Reset.** Each run starts with the rig's own reset (docs/04, "Suite reset between scenarios"), so Node A starts as primary at epoch 1.
- **Running the takes.** The recorder ran each gauntlet through the dashboard with "pause after step" on for steps 2, 3, 7, 8 and 9, as for the first video's take.
- **The Chart cut's first take.** It was `20261126T015859Z-gauntlet` and failed step 7 on the known late takeover (`peer_misses` 4, `takeover_ms` 94 ms; docs/04, "A late takeover"). The recorder ran it again, which gave `20261126T015947Z`.

### Highlights

| Step | Logbook (submitted) | Chart | Placard | Limit |
|---|---|---|---|---|
| 2: control task hangs, restarted | back in 26 ms; dip 0.066 m | 25 ms; 0.055 m | 26 ms; 0.074 m | 150 ms; 0.5 m |
| 3: control keeps crashing, planned handover A → B | longest gap between commands 101 ms | 75 ms | 98 ms | 160 ms |
| 7: primary goes silent, detected takeover B → A | first command under the new epoch 73.9 ms after the freeze | 76.1 ms | 74.9 ms | 100 ms |
| 8: stale primary wakes up | stands down 23 ms after it resumes | 23 ms | 23 ms | 200 ms |
| 9: link cut | no takeover; longest gap 25 ms | 21 ms | 23 ms | 40 ms |

In the baseline (`demo_baseline`, docs/04 "baseline_no_failover"), the rig freezes the standby, then the primary. With no node left to take over, the drone hit the ground 1569 ms after the primary froze, and no takeover followed.

## Files

| File | Content |
|---|---|
| `summary.md` | The results table, step by step, with measured values |
| `results.json` | Every step and check: state, measured value, limit |
| `events.jsonl` | Every node event (sent by the QNX processes) and rig event, stamped with the rig's receive time `rx_ns` |
| `heartbeats.csv` | Every heartbeat copy the nodes sent the rig |
| `plant.csv` | The simulated drone, per plant cycle: altitude, thrust, owner, epoch, last accept age |
| `commands.csv` | Every command the plant arbitrated: node, epoch, result |

Each run has the same files. They are as the rig wrote them, with two changes:

- **Script path.** In `20261123T054530Z-gauntlet`, the script path in `results.json` and `summary.md` was absolute on the host. It is given here relative to the repository (`rig/scenarios/gauntlet.yaml`). The rig has written it relative since `09bf73f`, so the later runs needed no change.
- **Line endings.** The rig writes the CSV files with CRLF line endings. In every run, Git stores them with LF.
