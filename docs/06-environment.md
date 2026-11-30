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

**Recorded on `qnx-dev`, Nov 23, 2026** (from `qnxsoftwarecenter_clt -listInstalled` and `use -i` on a node):

| Item | Value |
|---|---|
| SDP | `com.qnx.qnx800` 8.0.0.00141 (QNX SDP 8.0.0), installed in `~/qnx800` |
| qcc | package 8.0.0.00121; GCC 12.2.0; default target `12.2.0,gcc_ntox86_64` (`qcc -V` lists it) |
| Microkernel on the nodes | `procnto-smp-instr` 8.0.0, package `microkernel.core` 2.8.0.00047 (Oct 30, 2026) |
| `uname -a` on a node | `QNX node-a 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64` |

## QEMU and the two nodes

```
sudo apt install qemu-system qemu-utils bridge-utils
sudo usermod -aG kvm $USER     # then log out and in
```

QNX's own getting-started page lists additional packages; install those too. On `qnx-dev` (Nov 23) these were already present: QEMU 8.2.2, bridge-utils 1.7.1, nftables 1.0.9, the user in group `kvm`, and `/usr/lib/qemu/qemu-bridge-helper` setuid root.

Build one image directory per node. **As built on Nov 23** (static address, hostname, SSH key for root login, 2 CPUs, 1 GB RAM; mkqnximage picks a random MAC per directory, so the two nodes differ):

```
source ~/qnx800/qnxsdp-env.sh
ssh-keygen -q -t ed25519 -N '' -C hover-nodes -f ~/.ssh/hover_nodes   # node-only key, never in the repo
mkdir -p ~/nodes/a ~/nodes/b
cd ~/nodes/a && mkqnximage --noprompt --type=qemu --arch=x86_64 --cpu=2 --ip=10.10.0.11 \
    --hostname=node-a --ssh-ident=$HOME/.ssh/hover_nodes.pub --build
cd ~/nodes/b && mkqnximage --noprompt --type=qemu --arch=x86_64 --cpu=2 --ip=10.10.0.12 \
    --hostname=node-b --ssh-ident=$HOME/.ssh/hover_nodes.pub --build
```

Each build takes about 13 s. `mkqnximage --run` would start the node in a console on NAT (`virbr0`); this project starts QEMU itself instead (below), so `--run`, `--getip` and `--stop` are not used.

SSH: add to `~/.ssh/config` (not in the repo):

```
Host node-a
    HostName 10.10.0.11
Host node-b
    HostName 10.10.0.12
Host node-a node-b
    User root
    IdentityFile ~/.ssh/hover_nodes
    IdentitiesOnly yes
    StrictHostKeyChecking accept-new
    UserKnownHostsFile ~/.ssh/known_hosts_hover
    ConnectTimeout 5
```

The scripts use the names `node-a` and `node-b`. The image has `sshd`, `scp` and `sftp-server`, and allows root login with the key given by `--ssh-ident`. It has no `nc`, so the UDP checks use `scripts/envcheck/udpcheck.c`, built with qcc.

### Networking (verified Nov 23)

Goal: both nodes and the host on one bridge, fixed addresses:

| Interface | Address |
|---|---|
| host bridge `fobr0` | 10.10.0.1/24 |
| Node A | 10.10.0.11 |
| Node B | 10.10.0.12 |

What worked:

1. **Fixed address:** mkqnximage `--ip=<address>` writes `IP_ADDR` to the image's `/data/var/etc/settings/network`, and its `start_net.sh` runs `ifconfig vtnet0 <address>` at boot. There is no netmask option, so the node gets the classful default, `10.10.0.11 netmask 0xff000000` (/8). That is harmless here: everything the nodes talk to is on 10.10.0.0/24, and the guest has no other interface. (`--assumed-ip` only tells mkqnximage's `--getip` what address to report.)
2. **Bridge:** mkqnximage's QEMU runner always uses `-netdev bridge` (through `qemu-bridge-helper`) on `virbr0` (NAT) or a named bridge; it has no tap option. So the step 3 fallback is used with the bridge helper instead of tap devices: `scripts/net_setup.sh` (run as root) creates `fobr0` with 10.10.0.1/24 and adds `allow fobr0` to `/etc/qemu/bridge.conf`. The bridge does not survive a VM restart; `scripts/start_nodes.sh` runs `sudo scripts/net_setup.sh` when `fobr0` is missing.
3. **Start command:** `scripts/start_nodes.sh` starts each node headless with the arguments mkqnximage's `qemu/runimage` uses for x86_64, plus a pidfile and a serial console on a socket. Node A's exact command line (also written to `~/nodes/a/qemu.cmdline` on every start):

   ```
   qemu-system-x86_64 -name hover-node-a -smp 2 -enable-kvm -cpu host -m 1G
     -kernel ~/nodes/a/output/ifs.bin
     -drive file=~/nodes/a/output/disk-qemu.vmdk,if=ide,id=drv0
     -netdev bridge,br=fobr0,id=net0 -device virtio-net-pci,netdev=net0,mac=52:54:00:ff:56:ea
     -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0
     -display none
     -chardev socket,id=ser0,path=~/nodes/a/console.sock,server=on,wait=off,logfile=~/nodes/a/console.log
     -serial chardev:ser0 -pidfile ~/nodes/a/qemu.pid -daemonize
   ```

   Node B is the same with `b`, its own MAC (`52:54:00:e3:87:0c`) and directory. A node answers ping about 6 s after start. `scripts/stop_nodes.sh` stops them (it sends `SIGCONT` first, so a frozen node can be stopped).
4. **Tested** by `scripts/check_env.sh`: the host pings both nodes, Node A pings Node B (about 1 ms), and UDP datagrams go host to each node, each node to the host, and each node to the other.

QNX 8.0 uses the `io-sock` network stack; standard BSD sockets work.

### Freezing a node (for faults)

`freeze_node` sends `SIGSTOP` to that node's QEMU process; `resume_node` sends `SIGCONT`. The start script writes each QEMU PID to `~/nodes/<a|b>/qemu.pid` (with `-daemonize`, that is the PID of the running QEMU). Verified Nov 23: a stopped node stops answering ping, and answers again right after `SIGCONT`. After a resume, the guest's monotonic clock will likely jump forward by the frozen time; this is realistic for a stale primary and the logic must handle it (it should simply see the higher epoch and stand down).

**Permanent ARP entries (added Nov 23).** A frozen node does not answer ARP, while the plant keeps sending to it every 20 ms and its peer keeps sending heartbeats. The sender's ARP entry for it goes stale and then fails. After the resume, packets to the node wait for the next ARP retry. Measured on the host after a 45 s freeze, the entry went INCOMPLETE → FAILED → REACHABLE, and the first datagram reached the node 640 ms after `SIGCONT`. A 60 s freeze made a `soft_reset` arrive 520 ms late, past the rig's 500 ms reply timeout. Shorter freezes hit the same thing whenever the entry happens to be re-probing. On the nodes (io-sock, FreeBSD-style), 5 failed tries hold the entry down for 20 s. This is a property of the test network, not of the failover logic, and a fixed control network would use static entries anyway. So:

- `scripts/start_nodes.sh` adds permanent entries for both nodes on `fobr0` (`sudo scripts/net_setup.sh neigh 10.10.0.11=<mac> 10.10.0.12=<mac>`, i.e. `ip neigh replace … nud permanent`), with the MACs from `~/nodes/<x>/local/options`.
- `scripts/deploy.sh` sets a permanent entry for the peer on each node before starting health (`arp -S <peer ip> <peer mac>`). It is lost when the node reboots, and set again on every deploy. `arp -S` deletes the old entry first; just after a reboot there is none, and it prints `arp: writing to routing socket: No such file or directory` but still sets the entry (exit status 0; checked Nov 24). deploy.sh therefore discards its output and checks the entry with `arp -n <peer ip>` instead.

With them, the same 45 s freeze test delivers the first datagram 20 ms after `SIGCONT`.

### Cutting the link (verified Nov 23)

With both nodes on `fobr0`, drop traffic between them on the host with an nftables bridge-family rule, both directions:

```
sudo nft add table bridge fo
sudo nft add chain bridge fo link '{ type filter hook forward priority 0; }'
sudo nft add rule bridge fo link ip saddr 10.10.0.11 ip daddr 10.10.0.12 drop
sudo nft add rule bridge fo link ip saddr 10.10.0.12 ip daddr 10.10.0.11 drop
# restore:
sudo nft delete table bridge fo
```

The first draft named the chain `fwd`, which nftables 1.0.9 rejects (`syntax error, unexpected fwd`: it is a keyword); the chain is now `link`. Verified: with the rule in place, node-to-node ping and UDP stop in both directions while node-to-host and host-to-node UDP continue; after restore, node-to-node UDP flows again. The rig needs permission to run these: use a small root-owned helper script allowed through `sudoers` for exactly these commands, not a general sudo grant.

The rig cuts and restores the link with `sudo -n /usr/local/sbin/fo-link cut|restore` (`rig/rig/hosts.py`, `QemuHost`). That is a root-owned copy of `scripts/fo-link.sh`, and a sudoers rule allows exactly that path, installed with:

```
sudo scripts/install_fo_link.sh          # copies to /usr/local/sbin/fo-link (root:root 0755)
                                         # and writes /etc/sudoers.d/fo-link (0440, checked by visudo):
                                         # <user> ALL=(root) NOPASSWD: /usr/local/sbin/fo-link
```

The rule names the copy, not `scripts/fo-link.sh` in the checkout: anything that can edit the checkout (or a `git pull`) could otherwise run as root. Rerun the installer after changing `fo-link.sh`; `check_env.sh` reports a stale copy. If the copy is not installed, `QemuHost` falls back to `scripts/fo-link.sh`, which then needs wider sudo rights. Installed on `qnx-dev` on Nov 23 with the owner's agreement.

## Getting the node software onto the nodes

Two options; pick the first that works and record it here.

1. **Copy over the network** (chosen): `scripts/deploy.sh` copies `node/build/qnx/bin/*` and the node's config (as `node.conf`) to `/data/fo/` on each node with `scp`, stops any running node processes with `slay -9`, then starts `/data/fo/health /data/fo/node.conf` over `ssh` with `on -d` (health takes the config path as its only argument; its stderr goes to `/data/fo/node.log`, opened for appending, and every node process inherits it). Each process writes one JSON object per line there, each line with a single `write()` (`fo_emit()` in `node/common/emit.c`): QNX 8.0's libc writes `fprintf(stderr, "%s\n", …)` as two writes, the object and then the newline, so when lines were written that way, a process killed between them, or another process writing in between, left two objects on one line (4 lines on node-a and 7 on node-b over the log's history, found Nov 30). Checked on node-a with two processes appending to one file and killed at random, 300 times: `fprintf()` glued about a quarter of all lines, one `write()` per line none in over 800,000. Verified Nov 23; see "First QNX build" for why `on -d`. The image has `sshd`; log in as `root` with the key from `--ssh-ident` (see "QEMU and the two nodes"). `/data` is a persistent qnx6 partition (63 MB), so the software stays on the node across reboots.
2. **Bake into the image**: stage binaries and a startup script in a directory and pass it to mkqnximage through `--repos` so the node starts the software at boot (verify the mechanism for adding a startup command).

Node config file (`target/node-a.conf`, `target/node-b.conf`): `node_id`, `initial_primary`, own address, peer address, rig address, ports, and every timing parameter from docs/02.

**`/tmp` on the image is on disk:** it is a symlink to `/data/var/tmp` on the qnx6 data partition, so it is not RAM-backed and survives a reboot. The RAM-backed filesystem is `/dev/shmem`. The node configs therefore put the crash-loop flags (`state_dir`) in `/dev/shmem` ("First QNX build").

## M0 record

`scripts/check_env.sh` checks every M0 item (docs/07) and prints PASS or FAIL per line; its exit status is the number of failures. It expects the nodes to be running (`scripts/start_nodes.sh`). First full pass: Nov 23, 2026, 46 of 46 in 28 s.

## First QNX build

`make -C node` (after `source ~/qnx800/qnxsdp-env.sh`) builds every node process with `node/qnx/glue.c`. That file was written without a QNX toolchain: every call was checked against the QNX SDP 8.0 C Library Reference, and what could not be confirmed was marked `TODO(verify-qnx)`. Each TODO was then checked on a running node:

| TODO | How to check |
|---|---|
| Public channel ability (`name_attach`) | The processes start and `ls /dev/name/local` shows `hover-A-health` and the others |
| `SIGEV_MAKE_UPDATEABLE` for `ionotify` on io-sock sockets | iogw receives sensor packets (the rig sees commands); try without the macro |
| `struct _pulse` value member | `deadline_missed` events carry the right cycle (CHECKIN pulse values decode correctly) |
| `_IO_CONNECT` from `name_open()` | `fo_conn_open()` succeeds; if it fails with ENOSYS, the reply branch is wrong |

**Results (Nov 23, 2026, SDP 8.0.0, both QEMU nodes):**

The first build failed on one line, a `_Static_assert` comparing `enum fo_msg_type` with `enum _msg_bases` (`-Werror=enum-compare`); both are now cast to `int`. After that, `make -C node` and `make -C node HOST=linux` build with no warnings, and the suite passed on the first run.

| TODO | Result | Change |
|---|---|---|
| Public channel ability | **Resolved.** Every process attaches; `/dev/name/local` lists `hover-A-control`, `-faultd`, `-health`, `-iogw`, `-redundancy`. `sys/procmgr.h` lists `PROCMGR_AID_PUBLIC_CHANNEL` as allowed to root and non-root by default; the processes run as root | Comment only |
| `SIGEV_MAKE_UPDATEABLE` | **Resolved: not needed.** A diagnostic build logged the value of each socket pulse: io-sock delivers the registered value (the fd) unchanged with the macro and without it, and the full suite passes without it. The QNX 8.0 `ionotify()` page requires `MsgRegisterEvent()` but does not mention updateable events; `sigevent` says the flag only lets a server change `sigev_value`, which the glue does not use (it tells sockets apart by pulse code) | Macro removed |
| `struct _pulse` value | **Resolved.** `sys/neutrino.h` declares `union sigval value`. On the node, a `deadline_missed` event reported cycle 114, 2291 ms (114.5 cycles) after control started, with `late_ms` 16 for a 30 ms delay against the 15 ms deadline, so both halves of the CHECKIN value decode correctly | Comment only |
| `_IO_CONNECT` from `name_open()` | **Resolved: not sent.** The diagnostic build logged every system message a channel received and every `name_open()` result. Over two full suites, including reopens after every restart, every `name_open()` succeeded and no channel received any system message. The special case that answered `_IO_CONNECT` with `EOK` is removed; all system messages are refused with `ENOSYS`, as in the QNX 8.0 `name_attach()` example | Branch removed |

Also found on the node:

- **Starting the software over ssh:** `cd /data/fo && nohup ./health … &` makes ssh hang: the `&` backgrounds the whole `&&` list in a subshell that keeps the session's output open. `deploy.sh` runs `cd /data/fo; on -d ./health /data/fo/node.conf` instead (QNX's `on -d` spawns the command detached). `pidin` then lists health as `./health` and its children as `data/fo/<name>`.
- **Stopping it:** `slay` sends `SIGTERM` by default; `deploy.sh` uses `slay -9`, health first so it cannot restart the others, and removes the old binaries before copying (a running binary cannot be overwritten).
- **Crash-loop flags:** `/tmp` is on disk on this image, so a flag left there would survive a reboot. `target/node-a.conf` and `node-b.conf` set `state_dir = /dev/shmem` (RAM-backed; create, test and unlink work there). The crash-loop scenario passes with it.
- **Process priorities (verified Nov 23):** health runs at `SCHED_FIFO` 50 and starts the others at their own priorities (docs/02, "Node processes"; `node/qnx/spawn.c`). Before, every process ran at the shell's default, 10 round robin. `pidin -F "%N %p %J"` on node A, sampled five times 130 ms apart, shows `control 45f`, `redundancy 40f`, `iogw 40f`, `faultd 10f`, and health at `50f` or `40f`. A blocked process shows the priority of the last pulse it received: health's own tick is 50, and the ALIVE pulses from redundancy and iogw are 40. Once, `iogw 45f REPLY` showed iogw at control's 45 while it served control's request, blocked on a socket call to io-sock. io-sock itself runs at `21r`, so every node process except faultd runs above the network stack. With the priorities in, 3 suites and 4 gauntlets ran on QNX. The 3 suites and 3 gauntlets passed with timing inside the earlier ranges, and one gauntlet failed at step 7 on a witness timing race that predates the change (docs/04, "A late takeover").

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
