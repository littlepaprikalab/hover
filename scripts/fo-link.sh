#!/bin/sh
# Cut or restore the link between the two QEMU nodes on the host bridge (docs/06,
# "Cutting the link"). Node-to-host traffic (plant, rig) is not touched.
#
#   sudo -n /usr/local/sbin/fo-link cut|restore
#
# Installed root-owned as /usr/local/sbin/fo-link by scripts/install_fo_link.sh, which adds a
# sudoers rule allowing only that copy. Verified on qnx-dev in M0
# (docs/06): node-to-node traffic stops, node-to-host traffic continues.
set -eu
A=10.10.0.11
B=10.10.0.12
case "${1:-}" in
cut)
    nft delete table bridge fo 2>/dev/null || true
    nft add table bridge fo
    nft add chain bridge fo link '{ type filter hook forward priority 0; }'
    nft add rule bridge fo link ip saddr "$A" ip daddr "$B" drop
    nft add rule bridge fo link ip saddr "$B" ip daddr "$A" drop
    ;;
restore)
    nft delete table bridge fo 2>/dev/null || true
    ;;
*)
    echo "usage: $0 cut|restore" >&2
    exit 2
    ;;
esac
