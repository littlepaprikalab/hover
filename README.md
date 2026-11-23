# hover

A failover kit for QNX 8.0 control applications. Two QNX computers fly a simulated drone; when the one in command fails, the other takes over.

**Status:** in development for the QNX Global Hackathon 2026. The full README (demo, results, build and run instructions, where QNX is used) is written in milestone M4; see `docs/08-submission.md`.

- Project brief: [`CLAUDE.md`](CLAUDE.md)
- Specs: [`docs/`](docs/), read in numbered order
- Dashboard mockups: [`docs/mockups/`](docs/mockups/)

## Development

Run every test that works without QNX (Linux build of the node logic, rig tests, lint):

```
make test
```

Build for QNX 8.0 (needs QNX SDP 8.0 installed and its environment sourced):

```
source ~/qnx800/qnxsdp-env.sh
make -C node
```

## License

MIT, see [`LICENSE`](LICENSE).
