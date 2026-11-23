# Evidence: a gauntlet run on QNX 8.0

[`20261123T054530Z-gauntlet/`](20261123T054530Z-gauntlet/) is one complete run record of the gauntlet (docs/04), produced on Nov 23, 2026 with both nodes running **QNX 8.0** in QEMU. All ten steps passed: [`summary.md`](20261123T054530Z-gauntlet/summary.md).

It is the last of the ten gauntlet runs in the M2 acceptance (docs/07). All ten passed, and so did three suite runs and the baseline demo run in the same session. docs/04 ("Limits used") lists the measured values over all of them.

## Where it ran

| Item | Value |
|---|---|
| Nodes | Two QEMU x86_64 virtual machines (KVM, 2 vCPUs, 1 GB each) on the host bridge `fobr0`: Node A 10.10.0.11, Node B 10.10.0.12 (docs/06) |
| Node OS | QNX 8.0.0 (`uname -a`: `QNX node-a 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64`), images built with `mkqnximage` |
| Toolchain | QNX SDP 8.0.0, `qcc -Vgcc_ntox86_64` (GCC 12.2.0) |
| Node software | `node/` and `target/` as at commit `b82b984`, built with `make -C node` and copied with `scripts/deploy.sh` |
| Rig | `rig/` as at commit `4f5fce4`, on the host (Ubuntu 24.04, Google Cloud `n2-standard-4`) |

Produced with:

```
scripts/start_nodes.sh
source ~/qnx800/qnxsdp-env.sh && make -C node && scripts/deploy.sh
cd rig && python -m rig run gauntlet
```

## Files

| File | Content |
|---|---|
| `summary.md` | The results table, step by step, with measured values |
| `results.json` | Every step and check: state, measured value, limit |
| `events.jsonl` | Every node event (sent by the QNX processes) and rig event, stamped with the rig's receive time `rx_ns` |
| `heartbeats.csv` | Every heartbeat copy the nodes sent the rig |
| `plant.csv` | The simulated drone, per plant cycle: altitude, thrust, owner, epoch, last accept age |
| `commands.csv` | Every command the plant arbitrated: node, epoch, result |

The files are as the rig wrote them, with one change: the script path in `results.json` and `summary.md` was absolute on the host and is given relative to the repository (`rig/scenarios/gauntlet.yaml`). Git also stores the CSV files with LF line endings; the rig writes CRLF.

## Highlights

| Step | Measured | Limit |
|---|---|---|
| 2: control task hangs, restarted | back in 26 ms; dip 0.073 m | 150 ms; 0.5 m |
| 3: control keeps crashing, planned handover A → B | longest gap between commands 61 ms | 160 ms |
| 7: primary goes silent, detected takeover B → A | first command under the new epoch 81 ms after the freeze | 100 ms |
| 8: stale primary wakes up | stands down 21 ms after it resumes | 200 ms |
| 9: link cut | no takeover; longest gap 20 ms | 40 ms |
