# node/

C11 software for the two QNX nodes. See `docs/02-architecture.md` for what each process does.

| Directory | Contents |
|---|---|
| `common/` | Wire protocol (`protocol.h`), config, logging, time helpers |
| `logic/` | Pure state machines: control law, recovery ladder, roles and epochs. No OS calls |
| `qnx/` | QNX glue: channels, pulses, timers, process spawning. **The QNX-specific code** |
| `posix/` | Linux glue implementing the same interface, for local testing only |
| `control/`, `health/`, `redundancy/`, `iogw/`, `faultd/` | One directory per node process |
| `tests/` | Unit tests for `common/` and `logic/`, run on Linux |

Build:

```
make                    # QNX 8.0 x86_64 with qcc (source ~/qnx800/qnxsdp-env.sh first)
make HOST=linux         # Linux, for local testing
make HOST=linux test    # unit tests
```
