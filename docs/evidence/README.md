# Evidence: gauntlet runs on QNX 8.0

Two complete run records of the gauntlet (docs/04), both produced on Nov 23, 2026 with both nodes running **QNX 8.0** in QEMU. All ten steps passed in each.

| Run | What it is | Software |
|---|---|---|
| [`20261123T054530Z-gauntlet/`](20261123T054530Z-gauntlet/) ([summary](20261123T054530Z-gauntlet/summary.md)) | The M2 acceptance run (docs/07): the last of ten gauntlets in a row. The README's Results table quotes it. | node and target at `b82b984`, rig at `4f5fce4` |
| [`20261123T222935Z-gauntlet/`](20261123T222935Z-gauntlet/) ([summary](20261123T222935Z-gauntlet/summary.md)) | The demo video's take: run from the dashboard and paused after each narrated step (2, 3, 7, 8 and 9) for the narration. The video's captions quote it. | node, target and rig at `b87fc8f` |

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

## The video's take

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

The takeover in step 7 has the highest `takeover_ms` measured on QNX so far for a takeover at the third missed heartbeat: where the freeze fell in the heartbeat cycle put A's third-miss tick 74.5 ms after the freeze (49.5–74.5 ms over the QNX records), and its first command followed one control cycle later (docs/04, "Limits used").

## Files

| File | Content |
|---|---|
| `summary.md` | The results table, step by step, with measured values |
| `results.json` | Every step and check: state, measured value, limit |
| `events.jsonl` | Every node event (sent by the QNX processes) and rig event, stamped with the rig's receive time `rx_ns` |
| `heartbeats.csv` | Every heartbeat copy the nodes sent the rig |
| `plant.csv` | The simulated drone, per plant cycle: altitude, thrust, owner, epoch, last accept age |
| `commands.csv` | Every command the plant arbitrated: node, epoch, result |

Each run has the same files. They are as the rig wrote them, with these changes. In `20261123T054530Z-gauntlet`, the script path in `results.json` and `summary.md` was absolute on the host and is given relative to the repository (`rig/scenarios/gauntlet.yaml`); the rig writes it relative since `09bf73f`, so `20261123T222935Z-gauntlet` needed no change there. In both, Git stores the CSV files with LF line endings; the rig writes CRLF.

