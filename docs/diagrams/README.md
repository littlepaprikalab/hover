# Diagrams

Architecture diagrams for the README and the submission (docs/08). Each is a hand-drawn SVG with its own light and dark colours, so it reads on GitHub in either theme. In every diagram, kit components are blue and drone-specific ones amber; red marks fault injection, which is used only in tests.

| File | Shows |
|---|---|
| [`deployment.svg`](deployment.svg) | The whole system on one host: two QNX 8.0 nodes in QEMU, the Python rig between them, every UDP flow with its port, and where faults are injected |
| [`node-ipc.svg`](node-ipc.svg) | The five processes on one node, how they talk (MsgSend, pulses, UDP, fault pulses) and each one's `SCHED_FIFO` priority |
| [`code-layers.svg`](code-layers.svg) | How `node/` is layered: the app slot, thin process mains, pure logic, the glue interface, and its QNX and Linux implementations |
| [`roles.svg`](roles.svg) | The role state machine that redundancy runs: BOOT, STANDBY, PRIMARY, YIELDING, HALTED |
| [`takeover-timeline.svg`](takeover-timeline.svg) | A detected takeover cycle by cycle, then a stale primary standing down. Drawn from the spec's timing; measured values are in docs/04, "Limits used" |

There is no generator: these SVG files are the source, so edit them directly. Each file carries its own copy of the colours and styles, so a palette change is the same edit in all five.

The architecture explainer, [`../architecture.html`](../architecture.html), shows them, and [`../architecture.pdf`](../architecture.pdf) is exported from it. After changing a diagram or the page, run `scripts/export_architecture_pdf.py` and commit the new PDF with the change; `make test` fails until you do.

They are drawn from docs/02–04 and the code at commit `ccd6c2f`. When a change to the design alters what one shows, update it in the same commit, as for the docs. An SVG shown as an image cannot load web fonts, so the text falls back to system faces; keep labels short enough to fit with a wider fallback font.

![Deployment](deployment.svg)

![Inside one node](node-ipc.svg)

![Code layers](code-layers.svg)

![Roles and epochs](roles.svg)

![A detected takeover, cycle by cycle](takeover-timeline.svg)
