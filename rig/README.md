# rig/

Python test rig that runs on the Linux host: drone simulator and command arbiter, monitor, fault injector, scenario runner and dashboard server. See `docs/02-architecture.md` to `docs/05-dashboard.md`.

```
cd rig
python3 -m pip install -r requirements.txt
python3 -m rig --help
python3 -m pytest
```

Scenario scripts live in `scenarios/` (format in `docs/04-faults-and-gauntlet.md`).
