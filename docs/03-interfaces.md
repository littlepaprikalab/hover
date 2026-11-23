# 03 · Interfaces

Everything that crosses a process or machine boundary. Change these only with the owner's agreement; the rig, nodes and dashboard all depend on them.

## Addresses and ports

All addresses are config values. Defaults assume a host bridge (see docs/06):

| Who | Address |
|---|---|
| Host (rig) | 10.10.0.1 |
| Node A | 10.10.0.11 |
| Node B | 10.10.0.12 |

| Port | Listener | Traffic | Format |
|---|---|---|---|
| 47001/udp | each node (redundancy) | heartbeats from the peer | binary `HEARTBEAT` |
| 47002/udp | each node (iogw) | sensor readings and command results from the plant | binary `SENSOR`, `COMMAND_RESULT` |
| 47003/udp | rig (plant) | commands from nodes | binary `COMMAND` |
| 47004/udp | each node (faultd) | fault commands from the rig | JSON |
| 47005/udp | rig (monitor) | a copy of every heartbeat each node sends | binary `HEARTBEAT` |
| 47006/udp | rig (monitor) | node events | JSON, one object per datagram |
| 8080/tcp | rig (server) | dashboard HTTP and WebSocket at `/ws` | JSON |

## Binary packets

Little-endian, packed, fixed size. In C, define each as a `struct` with `__attribute__((packed))` and a `_Static_assert` on its size. In Python, use the `struct` formats given.

### Common header: 24 bytes, `<2sBBBBHIIQ`

| Offset | Field | Type | Notes |
|---|---|---|---|
| 0 | magic | 2 bytes | ASCII `FO` |
| 2 | version | u8 | 1 |
| 3 | type | u8 | 1 HEARTBEAT, 2 SENSOR, 3 COMMAND, 4 COMMAND_RESULT |
| 4 | sender | u8 | 0 rig/plant, 1 Node A, 2 Node B |
| 5 | flags | u8 | reserved, 0 |
| 6 | reserved | u16 | 0 |
| 8 | seq | u32 | per sender, per type, starts at 0 |
| 12 | epoch | u32 | see each type |
| 16 | t_mono_ns | u64 | sender's `CLOCK_MONOTONIC` at send |

Receivers drop invalid packets and count them per reason. Checks run in this order, in both the C and Python decoders: `short` (smaller than a header), `magic`, `version`, `type` (unknown, or not the type expected), `size` (not the type's fixed size), `field` (an unknown value in an enumerated field: sender, role, health, owner, crashed, result), `app_len` (over 64).

Golden byte sequences for one packet of each type live in `node/tests/protocol_vectors.txt`. Both test suites encode and decode against that file, so the C and Python sides cannot drift apart. Never regenerate it to make a test pass.

### HEARTBEAT (type 1): header + 32 bytes = 56, payload `<BBBBIIHHQQ`

Sent by redundancy every cycle to the peer (47001) and to the rig (47005), only while the health-gated watchdog allows it (docs/02). `header.epoch` = the sender's current epoch (0 if it has never held one).

| Field | Type | Notes |
|---|---|---|
| role | u8 | 0 BOOT, 1 STANDBY, 2 PRIMARY, 3 YIELDING, 4 HALTED |
| health | u8 | 0 OK, 1 DEGRADED, 2 reserved (unused), 3 YIELD |
| flags | u8 | bit 0 `no_standby`, bit 1 `peer_link_lost`, bit 2 `output_enabled` |
| reserved | u8 | 0 |
| cycle | u32 | sender's control cycle count |
| missed_deadlines | u32 | cumulative since boot. Currently always 0: deadline misses are reported as `deadline_missed` events instead |
| restarts | u16 | cumulative process restarts since boot. Currently always 0: restarts are reported as `process_restart` events instead |
| reserved | u16 | 0 |
| echo_t_ns | u64 | `t_mono_ns` of the last peer heartbeat received (0 if none); for the clock-offset stretch goal |
| echo_rx_ns | u64 | own monotonic time when that peer heartbeat arrived |

### SENSOR (type 2): header + 76 bytes = 100, payload `<IBBHI64s`

Sent by the plant every 20 ms to both nodes (47002). `header.epoch` = the plant's `current_epoch`.

| Field | Type | Notes |
|---|---|---|
| plant_cycle | u32 | |
| owner | u8 | 0 none, 1 A, 2 B |
| crashed | u8 | 1 once the drone has hit the ground |
| app_len | u16 | bytes used in `app` |
| last_accept_age_ms | u32 | age of the last accepted command; `0xFFFFFFFF` if none yet. The plant "witness" |
| app | 64 bytes | application input, opaque to the kit |

Drone input (`app_len` = 8): `altitude_mm` i32, `vspeed_mm_s` i32.

### COMMAND (type 3): header + 76 bytes = 100, payload `<IIHH64s`

Sent by iogw to the plant (47003) once per cycle while output is enabled. `header.epoch` = the sender's epoch.

| Field | Type | Notes |
|---|---|---|
| cycle | u32 | sender's control cycle |
| for_plant_cycle | u32 | `plant_cycle` of the sensor reading this command was computed from |
| app_len | u16 | |
| reserved | u16 | 0 |
| app | 64 bytes | application output, opaque to the kit |

Drone output (`app_len` = 4): `thrust_mN` u32, 0 to 30000.

### COMMAND_RESULT (type 4): header + 12 bytes = 36, payload `<BBHII`

Sent by the plant to the sender of every command (47002). `header.epoch` = the plant's `current_epoch`.

| Field | Type | Notes |
|---|---|---|
| result | u8 | 0 accepted, 1 rejected: stale epoch, 2 rejected: not the owner, 3 rejected: crashed |
| owner | u8 | current owner after this command |
| reserved | u16 | 0 |
| current_epoch | u32 | |
| cmd_seq | u32 | `header.seq` of the command this answers |

## Arbiter rule (plant)

```
on COMMAND c from node n with epoch e:
    if crashed:                       reject(3)
    elif e > current_epoch:           current_epoch = e; owner = n; accept
    elif e == current_epoch and n == owner: accept
    elif e == current_epoch:          reject(2)
    else:                             reject(1)
```

An accepted command is applied for `plant_hold_ms` after arrival; then thrust falls to 0 until the next accepted command.

## JSON: fault commands (rig → node faultd, 47004)

Request:

```json
{"id": "f-0007", "op": "hang", "process": "control"}
```

| op | Fields | Effect on the node |
|---|---|---|
| `delay_cycle` | `ms` | Control sleeps `ms` extra during its next cycle only |
| `hang` | `process` | That process blocks forever (waits on something that never comes). It does **not** spin, so it cannot starve other processes |
| `crash_loop` | `process` | That process exits with an error at startup and on every restart, until cleared |
| `clear` | none | Removes all active faults on this node |
| `recover` | none | `clear`, then return a HALTED node to BOOT so it rejoins as standby |
| `soft_reset` | none | `clear`, restart every node process and return to BOOT from any role. Used by the suite between scenarios, together with a plant reset |
| `skew_clock` | `ppm` | Stretch goal: adds an artificial drift to the times this node reports |

Reply (to the sender's address): `{"id": "f-0007", "ok": true, "error": null}`.

The crash-loop flag must survive the process restart, so faultd keeps it in a file under `/tmp` (or another RAM-backed path, verify on QNX 8.0) that `control` checks at startup.

Faults the rig applies on the host, not through faultd:

| Action | How (QEMU) | How (Linux local mode) |
|---|---|---|
| `freeze_node` | `SIGSTOP` to that node's QEMU process | `SIGSTOP` to all that node's processes |
| `resume_node` | `SIGCONT` | `SIGCONT` |
| `cut_link` | drop traffic between the two node addresses on the host bridge (docs/06) | drop heartbeats in a local relay |
| `restore_link` | remove that rule | stop dropping |

## JSON: node events (node → rig, 47006)

One object per datagram:

```json
{"node": "A", "src": "redundancy", "seq": 412, "t_ns": 8812345678901, "type": "takeover", "epoch": 3, "kind": "detected", "peer_misses": 3}
```

`src` is the process that sent the event; `seq` counts per process. Role names are upper case (`PRIMARY`), health names lower case (`ok`, `degraded`, `yield`).

| type | Extra fields |
|---|---|
| `boot` | `initial_primary` |
| `role_change` | `from`, `to`, `epoch`, `reason` |
| `health_change` | `from`, `to` |
| `deadline_missed` | `process`, `cycle`, `late_ms` |
| `process_restart` | `process`, `attempt`, `reason` (`hang`, `exit`) |
| `process_started` | `process`, `ms_to_checkin` |
| `yield_requested` | `reason` |
| `takeover` | `epoch`, `kind` (`detected`, `planned`), `peer_misses` |
| `stand_down` | `epoch_seen`, `reason` (`plant_reject`, `peer_higher_epoch`) |
| `peer_miss` | `count` (1, 2, 3 ...) |
| `no_standby` | `on` (true or false) |
| `peer_link_lost` | `on` |
| `fault_applied`, `fault_cleared` | `op`, plus the op's fields |
| `clock_offset` | `offset_us`, `drift_ppm` (stretch) |
| `spawn_failed` | `process` (health could not start it) |
| `events_dropped` | `count` (more events in one cycle than the fixed list holds) |

The rig stamps every event and heartbeat with its own receive time (`rx_ns`, host monotonic). **All measurements use `rx_ns`.**

## JSON: dashboard WebSocket (`/ws`)

### Rig → browser

| type | When | Content |
|---|---|---|
| `snapshot` | 10 times a second | `nodes`: per node `role`, `epoch`, `health`, `last_hb_age_ms`, `flags`, per-process `state`, `missed`, `restarts`; `plant`: `altitude_m`, `target_m`, `vspeed_m_s`, `owner`, `epoch`, `last_accept_age_ms`, `crashed`; `run`: mode, script, current step, status |
| `event` | as they arrive | one event, with `rx_ns` |
| `altitude` | 10 times a second | recent altitude samples for the sparkline |
| `run_update` | on any step or check change | per step: state (`pending`, `running`, `passed`, `failed`), and per check: text, limit, measured, state |
| `cycle_record` | when a step that involves a handover finishes | the cycle grid data (below) |

`cycle_record`: bins of `cycle_ms` aligned to the fault time `t0`, from −3 to +7 bins (11 bins):

```json
{"step": 7, "t0_rx_ns": 0, "bins": [
  {"k": -3, "hb": {"A": true, "B": true}, "cmd_from": "B", "owner": "B", "peer_miss": null, "marks": []},
  {"k":  1, "hb": {"A": true, "B": false}, "cmd_from": null, "owner": "B", "peer_miss": 1, "marks": []}
], "summary": {"takeover_ms": 62, "gap_ms": 66, "dip_m": 0.03}}
```

`marks` may contain `crash`, `restart`, `yield` for the planned-handover view.

### Browser → rig

| type | Fields |
|---|---|
| `run` | `script` (`gauntlet` or `suite`) |
| `run_scenario` | `scenario` id (suite mode) |
| `pause_after_step` | none |
| `stop_and_reset` | none |
| `recover` | `node` |
