#!/bin/sh
# Create the host bridge the two QEMU nodes attach to (docs/06, "Networking target").
# Idempotent; the bridge does not survive a VM restart, so start_nodes.sh runs this each time.
#
#   sudo scripts/net_setup.sh          create fobr0 (10.10.0.1/24) and allow QEMU to use it
#   sudo scripts/net_setup.sh down     remove it
set -eu
BR=fobr0
HOST_ADDR=10.10.0.1/24
BRIDGE_CONF=/etc/qemu/bridge.conf

if [ "$(id -u)" != 0 ]; then
    echo "run as root: sudo $0 $*" >&2
    exit 1
fi

case "${1:-up}" in
up)
    if ! ip link show "$BR" >/dev/null 2>&1; then
        ip link add "$BR" type bridge
    fi
    ip addr show dev "$BR" | grep -q "inet ${HOST_ADDR%/*}/" || ip addr add "$HOST_ADDR" dev "$BR"
    ip link set "$BR" up
    # qemu-bridge-helper (setuid root, used by -netdev bridge) only attaches to listed bridges.
    mkdir -p "$(dirname "$BRIDGE_CONF")"
    grep -qs "^allow $BR\$" "$BRIDGE_CONF" || echo "allow $BR" >>"$BRIDGE_CONF"
    ;;
down)
    ip link del "$BR" 2>/dev/null || true
    ;;
*)
    echo "usage: $0 [up|down]" >&2
    exit 2
    ;;
esac
