#!/bin/bash
# Build the tutorial's monitor and worker (docs/tutorial/) with qcc, run every test in the
# page's step 9 on a QEMU node, check that the monitor behaves as the page says, and print
# what the two programs wrote: the real outputs for the page.
#
#   scripts/tutorial_check.sh [node]       default: node-a (a host from ~/.ssh/config, docs/06)
#
# Runs on qnx-dev. Copies both programs to /data/selfheal/ on the node (not hover's /data/fo),
# starts the monitor there detached, then injects the faults of step 9 one at a time with the
# page's own commands: a hang (kill -USR1), a spin (kill -USR2), a crash (kill -SEGV), a crash
# with no core file (kill -KILL) and a crash loop (touch the flag file, then kill -SEGV). After
# each fault it waits for the new worker's first check-in. Before the last two it waits for the
# restart window (2 s) to forget the earlier restarts, so the crash loop shows restarts 1, 2 and
# 3 of 3, then the escalation. It also samples `pidin` for step 8 and records whether `dumper`
# runs on the node: it holds a process that crashes with SIGSEGV while it writes the core file,
# so the monitor sees that crash as silence, not as an exit (the page's step 9). Lines starting
# with ### are this script's; the rest is the programs' own output. Exits 0 only if every check
# passes. Leaves no flag file and no monitor or worker running; with dumper running, the node
# keeps the last worker.core in dumper's directory.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
CODE=$ROOT/docs/tutorial/code
NODE=${1:-node-a}
DEST=/data/selfheal
LOG=$DEST/run.log
FLAG=/dev/shmem/selfheal-crash
SSH=(ssh -o BatchMode=yes "$NODE")

remote() { "${SSH[@]}" "$1"; }
mark() { remote "echo '### $1' >> $LOG"; }
log() { remote "cat $LOG"; }
count() { log | grep -c -- "$1" || true; }
last_pid() { log | sed -n 's/^monitor: started worker, pid \([0-9][0-9]*\)$/\1/p' | tail -n 1; }
cleanup() {
    remote "for p in monitor worker; do slay -9 -f -Q \$p 2>/dev/null; done; rm -f $FLAG; true"
}

wait_for() {  # wait_for <pattern> <count> <seconds>: until the log has <count> matching lines
    local tries=$(($3 * 5))
    while [ "$(count "$1")" -lt "$2" ]; do
        tries=$((tries - 1))
        [ $tries -gt 0 ] || { echo "timed out waiting for '$1' x$2" >&2; return 1; }
        sleep 0.2
    done
}

if ! command -v qcc >/dev/null; then
    # shellcheck disable=SC1091
    source "$HOME/qnx800/qnxsdp-env.sh" >/dev/null
fi
echo "### make (qcc $(qcc -V 2>&1 | grep -m1 -o 'gcc_ntox86_64' || echo '?'))"
make -C "$CODE" clean all

cleanup
trap cleanup EXIT
# Remove first: a running binary cannot be overwritten in place.
remote "mkdir -p $DEST && rm -f $DEST/monitor $DEST/worker && : > $LOG"
scp -q -o BatchMode=yes "$CODE/monitor" "$CODE/worker" "$NODE:$DEST/"
remote "uname -a >> $LOG"
remote "if pidin -F '%N' | grep -q '^dumper'; then echo '### dumper: running'; else echo '### dumper: not running'; fi >> $LOG"
# `on -d` (QNX: spawn detached) returns at once and outlives the ssh session (docs/06). The log
# is opened for appending, so this script's ### lines and the programs' output interleave.
remote "cd $DEST; on -d sh -c './monitor; echo \"### monitor exited with status \$?\"' >> $LOG 2>&1 < /dev/null"

wait_for "checked in" 1 3
echo "### step 8: pidin, sampled 5 times 130 ms apart"
for _ in 1 2 3 4 5; do
    remote "pidin -F '%N %p %J' | grep -E 'monitor|worker' | tr '\n' ' '"
    echo
    sleep 0.13
done

n=1
for t in "hang USR1" "spin USR2" "crash SEGV"; do
    set -- $t
    pid=$(last_pid)
    mark "$1: kill -$2 $pid"
    remote "kill -$2 $pid"
    n=$((n + 1))
    wait_for "checked in" $n 3
    sleep 0.3
done

sleep 2.5   # let the restart window forget the three restarts above
pid=$(last_pid)
mark "crash, no core: kill -KILL $pid"
remote "kill -KILL $pid"
n=$((n + 1))
wait_for "checked in" $n 3

sleep 2.5
pid=$(last_pid)
mark "crash loop: touch $FLAG; kill -SEGV $pid"
remote "touch $FLAG; kill -SEGV $pid"
wait_for "### monitor exited" 1 5
remote "rm -f $FLAG"

out=$(log)
echo "### $NODE:$LOG"
echo "$out"

# Check each test against what the page says.
section() { echo "$out" | awk -v s="### $1" 'index($0, s) == 1 {on = 1; next} /^### / {on = 0} on'; }
fails=0
check() {  # check <name> <section> <pattern>...: every pattern appears in that section
    local name=$1 sec body
    sec=$(section "$2")
    shift 2
    for p in "$@"; do
        body=$(echo "$sec" | grep -c -- "$p" || true)
        if [ "$body" -eq 0 ]; then
            echo "FAIL $name: no line matching '$p'"
            fails=$((fails + 1))
            return
        fi
    done
    echo "PASS $name"
}
check "hang" "hang:" "worker: hanging" "monitor: worker silent for [0-9]* ms, restarting" \
    "monitor: worker checked in"
check "spin" "spin:" "worker: spinning" "monitor: worker silent for [0-9]* ms, restarting" \
    "monitor: worker checked in"
# With dumper running, a SIGSEGV crash is seen as silence while the core is written.
check "crash" "crash:" "monitor: worker \(exited\|silent for [0-9]* ms\), restarting" \
    "monitor: worker checked in"
check "crash, no core" "crash, no core:" "monitor: worker exited, restarting" \
    "monitor: worker checked in"
check "crash loop" "crash loop:" "restarting (3 of 3)" "crash flag set, exiting at start" \
    "Escalating"
if echo "$out" | grep -q '^### monitor exited with status 2$'; then
    echo "PASS monitor exited with status 2"
else
    echo "FAIL monitor did not exit with status 2"
    fails=$((fails + 1))
fi
# Step 5: a hang is seen 60 to 80 ms after the last check-in.
for ms in $(echo "$out" | sed -n 's/.*silent for \([0-9]*\) ms.*/\1/p'); do
    if [ "$ms" -ge 60 ] && [ "$ms" -le 80 ]; then
        echo "PASS silent for $ms ms (60 to 80)"
    else
        echo "FAIL silent for $ms ms (page says 60 to 80)"
        fails=$((fails + 1))
    fi
done
left=$(remote "pidin -F '%N' | grep -cE 'monitor|worker' || true")
[ "$left" -eq 0 ] && echo "PASS nothing left running" || { echo "FAIL $left left running"; fails=$((fails + 1)); }
[ $fails -eq 0 ] && echo "### all checks passed" || echo "### $fails check(s) failed"
exit $((fails > 0))
