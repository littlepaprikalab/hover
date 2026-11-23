#!/bin/bash
# Start the QEMU nodes headless on the host bridge fobr0 (docs/06).
#
#   scripts/start_nodes.sh [a] [b]       default: both
#
# The images are built once with mkqnximage in ~/nodes/a and ~/nodes/b (docs/06). QEMU is
# started here rather than with `mkqnximage --run` so that the node is headless, attaches to
# fobr0 and writes its PID to ~/nodes/<x>/qemu.pid, where the rig's QemuHost freezes it.
# The arguments are the ones mkqnximage's qemu/runimage uses for x86_64.
#
# Console: ~/nodes/<x>/console.log (everything), or attach interactively with
#   socat -,raw,echo=0 UNIX-CONNECT:$HOME/nodes/<x>/console.sock
set -euo pipefail
NODES_DIR=${NODES_DIR:-$HOME/nodes}
HERE=$(cd "$(dirname "$0")" && pwd)
BR=fobr0

ip link show "$BR" >/dev/null 2>&1 || sudo "$HERE/net_setup.sh" up

nodes=("$@")
[ ${#nodes[@]} -gt 0 ] || nodes=(a b)

for n in "${nodes[@]}"; do
    dir=$NODES_DIR/$n
    pidfile=$dir/qemu.pid
    if [ -s "$pidfile" ] && kill -0 "$(cat "$pidfile")" 2>/dev/null; then
        echo "node $n already running (pid $(cat "$pidfile"))"
        continue
    fi
    [ -f "$dir/output/ifs.bin" ] || { echo "no image in $dir (build it with mkqnximage, docs/06)" >&2; exit 1; }
    mac=$(sed -n "s/^OPT_MACADDR='\(.*\)'/\1/p" "$dir/local/options")
    ram=$(sed -n "s/^OPT_RAM='\(.*\)'/\1/p" "$dir/local/options")
    cpu=$(sed -n "s/^OPT_CPU='\(.*\)'/\1/p" "$dir/local/options")
    rm -f "$dir/console.sock"
    : >"$dir/console.log"
    cmd=(qemu-system-x86_64
        -name "hover-node-$n"
        -smp "$cpu" -enable-kvm -cpu host -m "$ram"
        -kernel "$dir/output/ifs.bin"
        -drive "file=$dir/output/disk-qemu.vmdk,if=ide,id=drv0"
        -netdev "bridge,br=$BR,id=net0" -device "virtio-net-pci,netdev=net0,mac=$mac"
        -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0
        -display none
        -chardev "socket,id=ser0,path=$dir/console.sock,server=on,wait=off,logfile=$dir/console.log"
        -serial chardev:ser0
        -pidfile "$pidfile" -daemonize)
    echo "${cmd[*]}" >"$dir/qemu.cmdline"
    "${cmd[@]}"
    echo "node $n started (pid $(cat "$pidfile"))"
done

# Permanent ARP entries on the host for both nodes (see net_setup.sh).
neigh=()
for n in a b; do
    ip=$(sed -n "s/^OPT_IP='\(.*\)'/\1/p" "$NODES_DIR/$n/local/options" 2>/dev/null)
    mac=$(sed -n "s/^OPT_MACADDR='\(.*\)'/\1/p" "$NODES_DIR/$n/local/options" 2>/dev/null)
    [ -n "$ip" ] && [ -n "$mac" ] && neigh+=("$ip=$mac")
done
[ ${#neigh[@]} -eq 0 ] || sudo "$HERE/net_setup.sh" neigh "${neigh[@]}"
