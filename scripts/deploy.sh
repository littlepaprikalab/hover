#!/bin/bash
# Copy the QNX node software to the running nodes and (re)start it (docs/06, "Getting the node
# software onto the nodes", option 1).
#
#   scripts/deploy.sh [--no-start] [--stop] [a] [b]     default: both nodes
#
# Copies node/build/qnx/bin/* and target/node-<x>.conf (as node.conf) to /data/fo/ over scp,
# stops any running node processes, then starts `/data/fo/health /data/fo/node.conf` in the
# background; health spawns the rest. Its stderr goes to /data/fo/node.log on the node.
# --stop only stops the node software; --no-start copies without starting.
# Build first: source ~/qnx800/qnxsdp-env.sh && make -C node
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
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

for n in "${nodes[@]}"; do
    # health first, so it does not restart the others while they are being stopped. slay
    # exits non-zero when nothing matched; a fresh node has nothing running.
    "${SSH[@]}" "node-$n" "for p in $PROCS; do slay -f -Q \$p 2>/dev/null; done; true"
    if [ $copy = 1 ]; then
        "${SSH[@]}" "node-$n" "mkdir -p $DEST"
        scp -q -o BatchMode=yes "$BIN"/* "node-$n:$DEST/"
        scp -q -o BatchMode=yes "$ROOT/target/node-$n.conf" "node-$n:$DEST/node.conf"
        echo "node $n: copied $(cd "$BIN" && echo *) and node.conf to $DEST"
    fi
    if [ $start = 1 ]; then
        "${SSH[@]}" "node-$n" "cd $DEST && nohup ./health $DEST/node.conf >/dev/null 2>>$DEST/node.log </dev/null &"
        sleep 0.5
        "${SSH[@]}" "node-$n" "pidin -f an | grep -E '/data/fo/' || true"
        echo "node $n: started"
    elif [ $copy = 0 ]; then
        echo "node $n: stopped"
    fi
done
