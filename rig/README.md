# rig/

Python test rig that runs on the Linux host: drone simulator and command arbiter, monitor, fault injector, scenario runner and dashboard server. See `docs/02-architecture.md` to `docs/05-dashboard.md`.

```
cd rig
python3 -m pip install -r requirements.txt
python3 -m rig --help
python3 -m pytest
```

Scenario scripts live in `scenarios/` (format in `docs/04-faults-and-gauntlet.md`).

## Dashboard

```
cd rig
python3 -m rig local --serve        # local nodes, dashboard at http://localhost:8080/
python3 -m rig serve                # QEMU nodes already running
```

The server (`rig/server.py`) serves `dashboard/` and the WebSocket at `/ws` (docs/03) on one port. It binds to `127.0.0.1`; from another machine use an SSH tunnel (`ssh -L 8080:localhost:8080 <vm>`), or `--bind 0.0.0.0` on a trusted network only, since the dashboard can inject faults. To see the stopped-on-failure state, force a failure with `--limit takeover_ms=10`.

