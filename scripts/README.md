# scripts/

Host scripts for the Google Cloud VM `qnx-dev` (docs/06-environment.md).

| Script | What it does |
|---|---|
| `net_setup.sh` | (root) create the host bridge `fobr0`, 10.10.0.1/24, and allow QEMU's bridge helper to use it |
| `start_nodes.sh [a] [b]` | start the QEMU nodes headless on `fobr0`; PID in `~/nodes/<x>/qemu.pid`, console in `~/nodes/<x>/console.log` |
| `stop_nodes.sh [a] [b]` | stop them |
| `deploy.sh [--no-start] [--stop] [a] [b]` | copy `node/build/qnx/bin/*` and the node config to `/data/fo/` and (re)start `health` |
| `fo-link.sh cut\|restore` | (root) cut or restore the link between the nodes with an nftables bridge rule |
| `install_fo_link.sh [user]` | (root) install `fo-link.sh` as root-owned `/usr/local/sbin/fo-link` and a sudoers rule allowing only it; rerun after changing `fo-link.sh` |
| `check_env.sh` | M0 acceptance: PASS or FAIL for every environment item (docs/07) |
| `envcheck/udpcheck.c` | hello-world and UDP tool for `check_env.sh` (the QNX image has no `nc`) |
| `tutorial_check.sh [node] [save-log-to]` | build the tutorial's programs (`docs/tutorial/code/`) with qcc, run every stage of the codelab on a node (default `node-a`) with the page's own commands, print the real output with PASS or FAIL for each behaviour the page describes, and optionally save the run log (`docs/tutorial/run.log` is the one the page quotes); exits 0 only if all pass |
| `video/` | record the demo video from the running rig and cut it to the narration (`video/README.md`) |
| `export_architecture_pdf.py [--chromium PATH]` | export `docs/architecture.html` to `docs/architecture.pdf` and record what it was exported from (`docs/architecture.sources.sha256`, checked by `make test`); run after changing the page or `docs/diagrams/`. Needs Playwright for Python, the version `video/` pins |

Freezing and resuming a node is `SIGSTOP`/`SIGCONT` to the PID in `qemu.pid`; the rig does it itself (`rig/rig/hosts.py`).
