#!/bin/bash
# Stop the QEMU nodes started by start_nodes.sh.
#
#   scripts/stop_nodes.sh [a] [b]        default: both
set -uo pipefail
NODES_DIR=${NODES_DIR:-$HOME/nodes}

nodes=("$@")
[ ${#nodes[@]} -gt 0 ] || nodes=(a b)

for n in "${nodes[@]}"; do
    pidfile=$NODES_DIR/$n/qemu.pid
    if [ ! -s "$pidfile" ] || ! kill -0 "$(cat "$pidfile")" 2>/dev/null; then
        echo "node $n not running"
        rm -f "$pidfile"
        continue
    fi
    pid=$(cat "$pidfile")
    kill -CONT "$pid" 2>/dev/null   # a frozen node cannot act on SIGTERM
    kill -TERM "$pid"
    for _ in $(seq 50); do kill -0 "$pid" 2>/dev/null || break; sleep 0.1; done
    kill -0 "$pid" 2>/dev/null && kill -KILL "$pid"
    rm -f "$pidfile"
    echo "node $n stopped"
done
