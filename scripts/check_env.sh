#!/bin/bash
# M0 acceptance (docs/07): check every environment item and print PASS or FAIL for each.
# Exit status is the number of failures. Expects the nodes to be running (scripts/start_nodes.sh).
#
#   scripts/check_env.sh
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
ROOT=$(cd "$HERE/.." && pwd)
NODES_DIR=${NODES_DIR:-$HOME/nodes}
QNX_ENV=${QNX_ENV:-$HOME/qnx800/qnxsdp-env.sh}
HOST_IP=10.10.0.1 A_IP=10.10.0.11 B_IP=10.10.0.12
SSH=(ssh -o BatchMode=yes)
fails=0

result() {  # result <name> <command...>
    local name=$1; shift
    if "$@" >/dev/null 2>&1; then
        printf 'PASS  %s\n' "$name"
    else
        printf 'FAIL  %s\n' "$name"
        fails=$((fails + 1))
    fi
}

pinged() { ping -c1 -W1 "$1"; }
node_pings() { "${SSH[@]}" "node-$1" "ping -c1 $2"; }
node_cannot_ping() { ! "${SSH[@]}" "node-$1" "ping -c2 $2"; }

host_to_node() {  # host_to_node <a|b> <ip> <port>
    "${SSH[@]}" "node-$1" "/data/udpcheck recv $3 3000" >"$TMP/rx" &
    local pid=$!
    sleep 1
    python3 -c "import socket,sys; socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b'host-$1', (sys.argv[1], int(sys.argv[2])))" "$2" "$3"
    wait $pid && grep -qx "host-$1" "$TMP/rx"
}
node_to_host() {  # node_to_host <a|b> <port>
    python3 -c "
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(('$HOST_IP', int(sys.argv[1]))); s.settimeout(3)
sys.exit(0 if s.recv(100) == b'$1-host' else 1)" "$2" &
    local pid=$!
    sleep 0.5
    "${SSH[@]}" "node-$1" "/data/udpcheck send $HOST_IP $2 $1-host"
    wait $pid
}
node_to_node() {  # node_to_node <from> <to> <to_ip> <port>
    "${SSH[@]}" "node-$2" "/data/udpcheck recv $4 2000" >"$TMP/rx" &
    local pid=$!
    sleep 1
    "${SSH[@]}" "node-$1" "/data/udpcheck send $3 $4 $1-$2"
    wait $pid && grep -qx "$1-$2" "$TMP/rx"
}
node_not_to_node() { ! node_to_node "$@"; }

freeze_resume() {  # SIGSTOP stops the node answering; SIGCONT brings it back
    local pid
    pid=$(cat "$NODES_DIR/$1/qemu.pid") || return 1
    kill -STOP "$pid" || return 1
    if ping -c2 -W1 "$2"; then kill -CONT "$pid"; return 1; fi
    kill -CONT "$pid"
    for _ in 1 2 3 4 5; do pinged "$2" && return 0; done
    return 1
}

LINK=/usr/local/sbin/fo-link   # root-owned copy allowed by sudoers (scripts/install_fo_link.sh)

TMP=$(mktemp -d)
trap 'rm -rf "$TMP"; sudo -n "$LINK" restore >/dev/null 2>&1' EXIT

echo "== host"
result "nested virtualization (vmx in /proc/cpuinfo)" grep -qw vmx /proc/cpuinfo
result "/dev/kvm is usable by $USER" test -r /dev/kvm -a -w /dev/kvm
result "QEMU installed (qemu-system-x86_64)" which qemu-system-x86_64
result "nftables installed (nft)" test -x /usr/sbin/nft

echo "== QNX SDP 8.0"
result "SDP environment script ($QNX_ENV)" test -r "$QNX_ENV"
# shellcheck disable=SC1090
[ -r "$QNX_ENV" ] && source "$QNX_ENV" >/dev/null 2>&1
result "qcc on the path" which qcc
result "mkqnximage on the path" which mkqnximage
result "qcc has target gcc_ntox86_64" sh -c 'qcc -V 2>&1 | grep -q "gcc_ntox86_64"'
mkdir -p "$HERE/envcheck/build"   # git-ignored, so missing in a fresh clone
result "hello-world builds with qcc" qcc -Vgcc_ntox86_64 -std=c11 -Wall -Wextra -Werror \
    -o "$HERE/envcheck/build/udpcheck" "$HERE/envcheck/udpcheck.c" -l socket

echo "== nodes"
result "host bridge fobr0 has $HOST_IP/24" sh -c "ip -br addr show fobr0 | grep -q '$HOST_IP/24'"
for n in a b; do
    ip=$A_IP; [ $n = b ] && ip=$B_IP
    result "node $n: image built ($NODES_DIR/$n/output/ifs.bin)" test -f "$NODES_DIR/$n/output/ifs.bin"
    result "node $n: QEMU running (qemu.pid)" sh -c "kill -0 \$(cat '$NODES_DIR/$n/qemu.pid')"
    result "node $n: host pings $ip" pinged "$ip"
    result "node $n: runs QNX 8.0 (ssh uname)" sh -c "${SSH[*]} node-$n uname -sr | grep -qx 'QNX 8.0.0'"
    scp -q -o BatchMode=yes "$HERE/envcheck/build/udpcheck" "node-$n:/data/udpcheck" 2>/dev/null
    result "node $n: hello-world built with qcc runs" sh -c "${SSH[*]} node-$n /data/udpcheck hello | grep -q '^hello from QNX'"
done
result "node A pings node B" node_pings a $B_IP

echo "== UDP"
result "UDP host -> node A" host_to_node a $A_IP 47911
result "UDP host -> node B" host_to_node b $B_IP 47912
result "UDP node A -> host" node_to_host a 47913
result "UDP node B -> host" node_to_host b 47914
result "UDP node A -> node B" node_to_node a b $B_IP 47915
result "UDP node B -> node A" node_to_node b a $A_IP 47916

echo "== faults"
result "SIGSTOP/SIGCONT of QEMU freezes and resumes node A" freeze_resume a $A_IP
result "SIGSTOP/SIGCONT of QEMU freezes and resumes node B" freeze_resume b $B_IP
result "fo-link installed root-owned ($LINK)" sh -c "test \"\$(stat -c %U:%a '$LINK')\" = root:755"
result "installed fo-link matches scripts/fo-link.sh" cmp -s "$LINK" "$HERE/fo-link.sh"
result "sudo allows $LINK without a password (/etc/sudoers.d/fo-link)" sudo -n -l "$LINK"
result "link cut runs (sudo -n $LINK cut)" sudo -n "$LINK" cut
result "link cut: UDP node A -> node B blocked" node_not_to_node a b $B_IP 47917
result "link cut: node B cannot ping node A" node_cannot_ping b $A_IP
result "link cut: UDP node A -> host still flows" node_to_host a 47918
result "link cut: UDP host -> node B still flows" host_to_node b $B_IP 47919
result "link restore runs (sudo -n $LINK restore)" sudo -n "$LINK" restore
result "link restored: UDP node A -> node B" node_to_node a b $B_IP 47920

echo "== repository"
for f in LICENSE README.md CLAUDE.md Makefile docs/01-overview.md docs/08-submission.md \
         node/Makefile rig/requirements.txt dashboard scripts target; do
    result "repo has $f" test -e "$ROOT/$f"
done

echo
if [ $fails -eq 0 ]; then echo "M0: all checks passed"; else echo "M0: $fails check(s) failed"; fi
exit $fails
