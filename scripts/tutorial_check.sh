#!/bin/bash
# Build the tutorial's programs (docs/tutorial/) with qcc, run every stage of the codelab on a
# QEMU node with the page's own commands, check that each behaves as the page says, and print
# what the programs wrote: the real outputs for the page.
#
#   scripts/tutorial_check.sh [node] [save-log-to]
#
# node defaults to node-a (a host from ~/.ssh/config, docs/06). With save-log-to, the run log
# is also written to that local file; docs/tutorial/run.log is the one the page's outputs come
# from, and `make test` checks the page against it (scripts/check_tutorial.py).
#
# Runs on qnx-dev. Copies the programs to /data/selfheal/ on the node (not hover's /data/fo),
# then, starting each program detached with `on -d` and its output appended to one log:
#   stage 1  monitor1, then worker as if from a second shell; Ctrl-C the worker (SIGINT)
#   stage 2  monitor2 for two seconds, and pidin for the priorities
#   stage 3  monitor3: a hang (kill -USR1), a spin (kill -USR2), a crash (kill -SEGV), a crash
#            with no core file (kill -KILL), then a crash loop (touch the flag file, kill -SEGV),
#            which monitor3 restarts for ever; stopped after a second
#   stage 4  monitor: the same crash loop, which escalates after three restarts
# It records whether `dumper` runs on the node: dumper holds a process that crashes with
# SIGSEGV while it writes the core file, so the monitor may see that crash as silence rather
# than as an exit (the page's stage 3). Lines starting with ### are this script's; the rest is
# the programs' own output. Exits 0 only if every check passes. Leaves no flag file and no
# tutorial program running; with dumper running, the node keeps the last worker.core.
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
CODE=$ROOT/docs/tutorial/code
NODE=${1:-node-a}
SAVE=${2:-}
DEST=/data/selfheal
LOG=$DEST/run.log
FLAG=/dev/shmem/selfheal-crash
PROGS="worker monitor1 monitor2 monitor3 monitor"
MONITORS="monitor1 monitor2 monitor3 monitor"
SSH=(ssh -o BatchMode=yes "$NODE")

remote() { "${SSH[@]}" "$1"; }
mark() { printf '### %s\n' "$1" | "${SSH[@]}" "cat >> $LOG"; }  # over stdin: any text is safe
log() { remote "cat $LOG"; }
count() { log | grep -c -- "$1" || true; }
last_pid() { log | sed -n 's/^monitor: started worker, pid \([0-9][0-9]*\)$/\1/p' | tail -n 1; }
start() { remote "cd $DEST; on -d $1 >> $LOG 2>&1 < /dev/null"; }  # `on -d`: detached (docs/06)
stop() { for p in "$@"; do remote "slay -9 -f -Q $p 2>/dev/null; true"; done; }
# Monitors first: a worker killed under a running monitor would only be restarted.
cleanup() { stop $MONITORS worker; remote "rm -f $FLAG"; }
on_exit() {
    local status=$?
    if [ $status -ne 0 ] && [ -z "${out:-}" ]; then
        echo "### failed; the node's log so far ($NODE:$LOG):" >&2
        log >&2 || true
    fi
    cleanup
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
trap on_exit EXIT
# Remove first: a running binary cannot be overwritten in place.
remote "mkdir -p $DEST && cd $DEST && rm -f $PROGS && : > $LOG"
(cd "$CODE" && scp -q -o BatchMode=yes $PROGS "$NODE:$DEST/")
remote "uname -a >> $LOG"
remote "if pidin -F '%N' | grep -q '^dumper'; then echo '### dumper: running'; else echo '### dumper: not running'; fi >> $LOG"

# Stage 1: a channel and a pulse.
mark "stage 1: ./monitor1, then ./worker from a second shell"
start ./monitor1
wait_for "waiting for check-ins" 1 3
start ./worker
wait_for "check-in, cycle 100" 1 5
mark "stage 1, Ctrl-C: in the worker's shell"
remote "slay -2 -f -Q worker; true"    # SIGINT, as Ctrl-C sends
wait_for "a worker disconnected" 1 3
stop monitor1

# Stage 2: a tick, and a worker of its own.
mark "stage 2: ./monitor2"
start ./monitor2
wait_for "check-ins in the last second" 2 5
mark "stage 2, pidin: pidin -F \"%N %p %J\" | grep -E \"monitor|worker\""
for _ in 1 2 3; do
    remote "pidin -F '%N %p %J' | grep -E 'monitor|worker' >> $LOG"
    sleep 0.13
done
stop worker monitor2

# Stage 3: spot a failure, and restart.
mark "stage 3: ./monitor3"
start ./monitor3
wait_for "checked in" 1 3
for t in "hang USR1" "spin USR2" "crash SEGV" "crash, no core KILL"; do
    sig=${t##* }
    name=${t% *}
    pid=$(last_pid)
    n=$(count "checked in")
    mark "stage 3, $name: kill -$sig $pid"
    remote "kill -$sig $pid"
    wait_for "checked in" $((n + 1)) 3
    sleep 0.3
done
pid=$(last_pid)
mark "stage 3, crash loop: touch $FLAG; kill -SEGV $pid"
remote "touch $FLAG; kill -SEGV $pid"
sleep 1
stop monitor3 worker
remote "rm -f $FLAG"
mark "stage 3: stopped with Ctrl-C after a second"

# Stage 4: don't restart for ever.
mark "stage 4: ./monitor"
n=$(count "checked in")    # before the start: the first check-in comes within about 25 ms
remote "cd $DEST; on -d sh -c './monitor; echo \"### monitor exited with status \$?\"' >> $LOG 2>&1 < /dev/null"
wait_for "checked in" $((n + 1)) 3
pid=$(last_pid)
mark "stage 4, crash loop: touch $FLAG; kill -SEGV $pid"
remote "touch $FLAG; kill -SEGV $pid"
wait_for "### monitor exited" 1 5
remote "rm -f $FLAG"

out=$(log)
echo "### $NODE:$LOG"
echo "$out"
[ -z "$SAVE" ] || printf '%s\n' "$out" > "$SAVE"

# Check each stage against what the page says.
section() { echo "$out" | awk -v s="### $1" 'index($0, s) == 1 {on = 1; next} /^### / {on = 0} on'; }
fails=0
pass() { echo "PASS $1"; }
fail() { echo "FAIL $1"; fails=$((fails + 1)); }
check() {  # check <name> <section> <pattern>...: every pattern appears in that section
    local name=$1 sec
    sec=$(section "$2")
    shift 2
    for p in "$@"; do
        echo "$sec" | grep -q -- "$p" || { fail "$name: no line matching '$p'"; return; }
    done
    pass "$name"
}
check "stage 1, check-ins" "stage 1:" "waiting for check-ins on selfheal-monitor" \
    "check-in, cycle 1$" "check-in, cycle 100$"
check "stage 1, disconnect" "stage 1, Ctrl-C:" "monitor: a worker disconnected"
check "stage 2, started" "stage 2:" "monitor: started worker, pid"
for line in $(section "stage 2:" | sed -n 's/.*: \([0-9]*\) ticks and \([0-9]*\) check-ins in the last second/\1,\2/p'); do
    t=${line%,*} c=${line#*,}
    if [ "$t" -eq 50 ] && [ "$c" -ge 45 ] && [ "$c" -le 51 ]; then pass "stage 2, $t ticks and $c check-ins"
    else fail "stage 2, $t ticks and $c check-ins (page says 50 and about 50)"; fi
done
check "stage 2, priorities" "stage 2, pidin:" "monitor2 *50f" "worker *45f"
check "stage 3, hang" "stage 3, hang:" "worker: hanging" \
    "monitor: worker silent for [0-9]* ms, restarting$" "monitor: worker checked in"
check "stage 3, spin" "stage 3, spin:" "worker: spinning" \
    "monitor: worker silent for [0-9]* ms, restarting$" "monitor: worker checked in"
# With dumper running, a SIGSEGV crash may be seen as silence while the core is written.
check "stage 3, crash" "stage 3, crash:" \
    "monitor: worker \(exited\|silent for [0-9]* ms\), restarting$" "monitor: worker checked in"
check "stage 3, crash, no core" "stage 3, crash, no core:" "monitor: worker exited, restarting$" \
    "monitor: worker checked in"
loops=$(section "stage 3, crash loop:" | grep -c "restarting$" || true)
if [ "$loops" -ge 20 ] && ! section "stage 3, crash loop:" | grep -q Escalating; then
    pass "stage 3, crash loop: $loops restarts in a second, no end"
else
    fail "stage 3, crash loop: $loops restarts (page says it restarts for ever, about 50 a second)"
fi
check "stage 4, crash loop" "stage 4, crash loop:" "restarting (3 of 3)" \
    "crash flag set, exiting at start" "Escalating"
echo "$out" | grep -q '^### monitor exited with status 2$' && pass "stage 4, exit status 2" ||
    fail "stage 4: monitor did not exit with status 2"
# A hang is seen 60 to 80 ms after the last check-in.
for ms in $(echo "$out" | sed -n 's/.*silent for \([0-9]*\) ms.*/\1/p'); do
    if [ "$ms" -ge 60 ] && [ "$ms" -le 80 ]; then pass "silent for $ms ms (60 to 80)"
    else fail "silent for $ms ms (page says 60 to 80)"; fi
done
left=$(remote "pidin -F '%N' | grep -cE 'monitor|worker' || true")
[ "$left" -eq 0 ] && pass "nothing left running" || fail "$left left running"
[ $fails -eq 0 ] && echo "### all checks passed" || echo "### $fails check(s) failed"
exit $((fails > 0))
