# target/

Files that go onto the QNX nodes: the node configuration, one file per node. `scripts/deploy.sh` copies a node's file to `/data/fo/node.conf` on that node, and `health` reads it at start. See `docs/06-environment.md`.

| File | For |
|---|---|
| `node-a.conf`, `node-b.conf` | Node A and Node B on QNX in QEMU (10.10.0.11, 10.10.0.12) |
| `node-a.local.conf`, `node-b.local.conf` | Linux local mode (127.0.0.11, 127.0.0.12), used by `python -m rig local` |

The node images are plain `mkqnximage` images with nothing added (docs/06, "QEMU and the two nodes"); the software is copied over SSH rather than baked in.
