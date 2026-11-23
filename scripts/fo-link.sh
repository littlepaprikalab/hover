#!/bin/sh
# Cut or restore the link between the two QEMU nodes on the host bridge (docs/06,
# "Cutting the link"). Node-to-host traffic (plant, rig) is not touched.
#
#   sudo -n scripts/fo-link.sh cut|restore
#
# Run as root through a sudoers rule that allows only this script. TODO(verify): the
# bridge-family rule and the addresses must be checked on the VM in M0.
set -eu
A=10.10.0.11
B=10.10.0.12
case "${1:-}" in
cut)
    nft delete table bridge fo 2>/dev/null || true
    nft add table bridge fo
    nft add chain bridge fo fwd '{ type filter hook forward priority 0; }'
    nft add rule bridge fo fwd ip saddr "$A" ip daddr "$B" drop
    nft add rule bridge fo fwd ip saddr "$B" ip daddr "$A" drop
    ;;
restore)
    nft delete table bridge fo 2>/dev/null || true
    ;;
*)
    echo "usage: $0 cut|restore" >&2
    exit 2
    ;;
esac
