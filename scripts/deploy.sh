#!/bin/bash
# Copy the QNX node software to the running nodes and (re)start it (docs/06, "Getting the node
# software onto the nodes", option 1).
#
#   scripts/deploy.sh [--no-start] [--stop] [a] [b]     default: both nodes
#
# Copies node/build/qnx/bin/* and target/node-<x>.conf (as node.conf) to /data/fo/ over scp,
# stops any running node processes, then starts `/data/fo/health /data/fo/node.conf` detached
# with `on -d`; health spawns the rest. Its stderr goes to /data/fo/node.log on the node.
# --stop only stops the node software; --no-start copies without starting.
# Build first: source ~/qnx800/qnxsdp-env.sh && make -C node
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
NODES_DIR=${NODES_DIR:-$HOME/nodes}
BIN=$ROOT/node/build/qnx/bin
DEST=/data/fo
PROCS="health control redundancy iogw faultd"
SSH=(ssh -o BatchMode=yes)

start=1 copy=1 nodes=()
for arg in "$@"; do
    case "$arg" in
    --no-start) start=0 ;;
    --stop) start=0 copy=0 ;;
    a|b) nodes+=("$arg") ;;
    *) echo "usage: $0 [--no-start] [--stop] [a] [b]" >&2; exit 2 ;;
    esac
done
[ ${#nodes[@]} -gt 0 ] || nodes=(a b)

if [ $copy = 1 ]; then
    for p in $PROCS; do
        [ -x "$BIN/$p" ] || { echo "missing $BIN/$p: run make -C node first" >&2; exit 1; }
    done
fi

opt() {  # opt <node> <OPTION>: a value from that node's mkqnximage options
    sed -n "s/^OPT_$2='\(.*\)'/\1/p" "$NODES_DIR/$1/local/options"
}

for n in "${nodes[@]}"; do
    # SIGKILL, health first, so it does not restart the others while they are being stopped
    # and nothing can ignore it. slay exits non-zero when nothing matched.
    "${SSH[@]}" "node-$n" "for i in 1 2 3 4 5 6 7 8 9 10; do
            for p in $PROCS; do slay -9 -f -Q \$p 2>/dev/null; done
            pidin -f an | grep -q 'data/fo/' || exit 0
            sleep 0.2
        done; echo 'node software still running' >&2; exit 1"
    if [ $copy = 1 ]; then
        # Remove first: a running binary cannot be overwritten in place.
        "${SSH[@]}" "node-$n" "mkdir -p $DEST && cd $DEST && rm -f $PROCS"
        scp -q -o BatchMode=yes "$BIN"/* "node-$n:$DEST/"
        scp -q -o BatchMode=yes "$ROOT/target/node-$n.conf" "node-$n:$DEST/node.conf"
        echo "node $n: copied $(cd "$BIN" && echo *) and node.conf to $DEST"
    fi
    if [ $start = 1 ]; then
        # A permanent ARP entry for the peer, so heartbeats reach it as soon as it resumes
        # from a freeze (docs/06, "Freezing a node"). Lost when the node reboots; set again
        # on every start.
        # `arp -S` deletes the old entry first. Just after a reboot there is none: it prints
        # "writing to routing socket: No such file or directory" but sets the entry all the
        # same, so check the entry rather than its output.
        peer=b; [ "$n" = b ] && peer=a
        peer_ip=$(opt $peer IP)
        "${SSH[@]}" "node-$n" "arp -S $peer_ip $(opt $peer MACADDR) >/dev/null 2>&1; arp -n $peer_ip | grep -q permanent" ||
            { echo "node $n: no permanent ARP entry for node $peer ($peer_ip)" >&2; exit 1; }
        # `on -d` (QNX: spawn detached) returns at once and outlives the ssh session. Do not
        # write `cd ... && nohup ... &`: the `&` backgrounds the whole list in a subshell that
        # keeps the ssh session's output open, and ssh never returns (docs/06).
        "${SSH[@]}" "node-$n" "cd $DEST; on -d ./health $DEST/node.conf >/dev/null 2>>$DEST/node.log </dev/null"
        sleep 1
        "${SSH[@]}" "node-$n" "pidin -f an | grep -E 'data/fo/' || true"
        echo "node $n: started"
    elif [ $copy = 0 ]; then
        echo "node $n: stopped"
    fi
done
