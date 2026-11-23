# 06 · Environment

Steps marked **verify** are things nobody on the project has confirmed yet on QNX 8.0 or this VM. Do them early (milestone M0) and record what actually worked in this file.

## Where things run

| Piece | Runs on |
|---|---|
| QNX SDP 8.0 (compiler `qcc`, `mkqnximage`) | Google Cloud VM `qnx-dev` (Ubuntu 24.04, x86_64) |
| Node A, Node B | Two QEMU virtual machines on that VM, running QNX 8.0 x86_64 |
| Rig and dashboard | The same VM (Python 3.11+) |
| The coding session | Best run **on `qnx-dev` itself**, so it can build with `qcc` and start the nodes. A session elsewhere can still develop and test logic, rig and dashboard in Linux local mode |

QNX SDP 8.0 supports Windows and Ubuntu 22.04/24.04 hosts, not macOS or ARM hosts. That is why development happens on the cloud VM.

## The VM

Created in the owner's Google Cloud project:

```
gcloud compute instances create qnx-dev \
  --zone=us-west1-b \
  --machine-type=n2-standard-4 \
  --enable-nested-virtualization \
  --image-family=ubuntu-2404-lts-amd64 \
  --image-project=ubuntu-os-cloud \
  --boot-disk-size=50GB
```

(Do not add `--min-cpu-platform="Intel Haswell"`: n2 machines require Cascade Lake or newer and the flag conflicts.)

Check nested virtualization inside the VM: `grep -cw vmx /proc/cpuinfo` must print a number above 0, and `/dev/kvm` must exist.

**Cost control:** stop the VM at the end of every session (`gcloud compute instances stop qnx-dev --zone=us-west1-b`). Never leave a long-running job that needs the VM up overnight without the owner's agreement.

## QNX SDP 8.0

1. The owner obtains the free non-commercial QNX license (qnx.com/getqnx) and signs in to QNX Software Center. These steps involve accepting license terms and are the owner's, not the coding session's.
2. Install QNX Software Development Platform 8.0 to `~/qnx800` (the installer is graphical; the owner uses a remote desktop session for it).
3. In a shell: `source ~/qnx800/qnxsdp-env.sh`. Check `qcc --version` and `which mkqnximage`.

## QEMU and the two nodes

```
sudo apt install qemu-system qemu-utils bridge-utils
sudo usermod -aG kvm $USER     # then log out and in
```

QNX's own getting-started page lists additional packages; install those too.

Build one image directory per node:

```
source ~/qnx800/qnxsdp-env.sh
mkdir -p ~/nodes/a ~/nodes/b
cd ~/nodes/a && mkqnximage --type=qemu --arch=x86_64 --build
cd ~/nodes/b && mkqnximage --type=qemu --arch=x86_64 --build
```

Then `mkqnximage --run` in each directory starts that node; `mkqnximage --getip` (from another shell, same directory) prints its address; `mkqnximage --stop` stops it. Give each node 2 virtual CPUs if the options allow it.

### Networking target (verify)

Goal: both nodes and the host on one bridge, fixed addresses:

| Interface | Address |
|---|---|
| host bridge `fobr0` | 10.10.0.1/24 |
| Node A | 10.10.0.11 |
| Node B | 10.10.0.12 |

1. Read `mkqnximage --help` and the mkqnximage page in the QNX 8.0 utilities reference for network options (an `--assumed-ip` option exists; check what else).
2. If mkqnximage can attach each node to a tap device on `fobr0` with a fixed address, use that.
3. If not: let mkqnximage build the images, then start QEMU directly from `scripts/start_nodes.sh` with the generated disk image and `-netdev tap,ifname=fo-a,script=no` (and `fo-b`) on `fobr0`, and set the node address in its startup. Record the exact command line here.
4. Test: from the host, ping both nodes; from Node A, ping Node B; send a UDP datagram each way with `nc` or a 10-line test program.

QNX 8.0 uses the `io-sock` network stack; standard BSD sockets work.

### Freezing a node (for faults)

`freeze_node` sends `SIGSTOP` to that node's QEMU process; `resume_node` sends `SIGCONT`. The start script writes each QEMU PID to `~/nodes/<a|b>/qemu.pid`. After a resume, the guest's monotonic clock will likely jump forward by the frozen time; this is realistic for a stale primary and the logic must handle it (it should simply see the higher epoch and stand down).

### Cutting the link (verify)

With both nodes on `fobr0`, drop traffic between them on the host with an nftables bridge-family rule, both directions:

```
sudo nft add table bridge fo
sudo nft add chain bridge fo fwd '{ type filter hook forward priority 0; }'
sudo nft add rule bridge fo fwd ip saddr 10.10.0.11 ip daddr 10.10.0.12 drop
sudo nft add rule bridge fo fwd ip saddr 10.10.0.12 ip daddr 10.10.0.11 drop
# restore:
sudo nft delete table bridge fo
```

Verify that node-to-node pings stop while node-to-host traffic (plant, rig) continues. The rig needs permission to run these: use a small root-owned helper script allowed through `sudoers` for exactly these commands, not a general sudo grant.

The rig calls `sudo -n scripts/fo-link.sh cut` and `sudo -n scripts/fo-link.sh restore` (`rig/rig/hosts.py`, `QemuHost`). Install it root-owned and allow only it, for example in `/etc/sudoers.d/fo-link`: `<user> ALL=(root) NOPASSWD: /home/<user>/hover/scripts/fo-link.sh`. The script and its rules are unverified until M0 checks them.

## Getting the node software onto the nodes

Two options; pick the first that works and record it here.

1. **Copy over the network** (simplest during development): `scripts/deploy.sh` copies `node/build/qnx/*` and the node's config to `/data/fo/` on each node with `scp`, then starts `/data/fo/health /data/fo/node.conf` over `ssh` (health takes the config path as its only argument). Check that the generated image includes an SSH server and which user to log in as (verify).
2. **Bake into the image**: stage binaries and a startup script in a directory and pass it to mkqnximage through `--repos` so the node starts the software at boot (verify the mechanism for adding a startup command).

Node config file (`target/node-a.conf`, `target/node-b.conf`): `node_id`, `initial_primary`, own address, peer address, rig address, ports, and every timing parameter from docs/02.

## First QNX build

`make -C node` (after `source ~/qnx800/qnxsdp-env.sh`) builds every node process with `node/qnx/glue.c`. That file was written without a QNX toolchain: every call was checked against the QNX SDP 8.0 C Library Reference, and what could not be confirmed is marked `TODO(verify-qnx)`. Expect the first build to need small fixes. Then check each TODO on a running node:

| TODO | How to check |
|---|---|
| Public channel ability (`name_attach`) | The processes start and `ls /dev/name/local` shows `hover-A-health` and the others |
| `SIGEV_MAKE_UPDATEABLE` for `ionotify` on io-sock sockets | iogw receives sensor packets (the rig sees commands); try without the macro |
| `struct _pulse` value member | `deadline_missed` events carry the right cycle (CHECKIN pulse values decode correctly) |
| `_IO_CONNECT` from `name_open()` | `fo_conn_open()` succeeds; if it fails with ENOSYS, the reply branch is wrong |

The Linux glue (`node/posix/glue.c`) implements the same interface and is what the end-to-end tests run, so it is the reference for expected behaviour.

## Linux local mode (no QNX)

For logic and rig work where QNX is not available:

```
make -C node HOST=linux            # builds node processes with node/posix glue
python -m rig local                 # starts plant, rig, and two local nodes on 127.0.0.x
```

Local mode uses the config files `target/node-a.local.conf` and `target/node-b.local.conf`: loopback addresses (Node A 127.0.0.11, Node B 127.0.0.12, host 127.0.0.1), freezes nodes with `SIGSTOP` on their process group (health and everything it spawned), and simulates the link cut by dropping heartbeats in a small relay. Each node sends its heartbeats to the relay's address for its peer (127.0.0.112 for B, 127.0.0.111 for A), and the rig forwards them unless the link is cut. **It is for testing only;** the README and video show the QNX build.

## Host toolchain summary (for the README)

| Item | Value |
|---|---|
| QNX version | QNX SDP 8.0 (record the exact update level, e.g. 8.0.x) |
| Target | QEMU, x86_64, two instances |
| Toolchain | `qcc` from QNX SDP 8.0, target `gcc_ntox86_64` (verify the exact `-V` string) |
| Host | Ubuntu 24.04 on Google Cloud `n2-standard-4` with nested virtualization |
| Rig | Python 3.11+ |
