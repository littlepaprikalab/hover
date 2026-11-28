# A self-healing process on QNX 8.0: heartbeats, pulses and restarts

*A codelab for developers coming from VxWorks, or from any RTOS where everything runs as tasks in one address space.*

You will build two small programs. A **worker** does a job every 20 ms and checks in after each cycle. A **monitor** starts the worker, watches its check-ins, and restarts it when it hangs, spins or crashes. If restarts stop helping, it gives up and escalates instead of looping forever.

It takes about 45 minutes, and about 200 lines of C. Along the way you will use:

- QNX **channels** and **pulses**: `name_attach()`, `name_open()`, `MsgSendPulse()`, `MsgReceive()`
- a **timer that delivers a pulse**: `timer_create()` with `SIGEV_PULSE_INIT()`
- **process management**: `posix_spawn()` with `SCHED_FIFO` priorities, `kill()`, `waitpid()`
- a **restart budget**: a sliding window that turns repeated failure into escalation

This is the pattern at the heart of [hover](../../README.md), a failover kit for QNX 8.0 control applications. hover adds a second computer, epochs and a plant witness on top. Here we keep to one machine and two processes, so every line is visible.

## What you need

- **QNX SDP 8.0**, free for non-commercial use through [QNX Everywhere](https://qnx.software/en/developers/get-started/qnx-everywhere). After installing, `source ~/qnx800/qnxsdp-env.sh` puts `qcc` on your path.
- **A QNX 8.0 target.** We used an x86_64 QEMU image built with `mkqnximage` (hover's [docs/06](../06-environment.md) shows how). Real hardware works too, with the matching `qcc -V` target.
- A way to copy files to the target. `scp` works on the QEMU image.

The code is in [`code/`](code/): `selfheal.h`, `worker.c`, `monitor.c` and a `Makefile`.

## 1. From VxWorks tasks to QNX processes

If you have written a software watchdog on VxWorks, the shape will be familiar. What changes is what a failure can touch, and how the pieces talk.

| | VxWorks (kernel tasks) | QNX 8.0 |
|---|---|---|
| Unit you restart | A task (`taskSpawn()`). Kernel tasks share one address space. VxWorks 6 and later also offer RTPs (real-time processes) | A process (`posix_spawn()`), with its own address space. Threads live inside it |
| Periodic wake-up | A watchdog timer (`wdCreate()`, `wdStart()`), whose routine runs in the clock interrupt's context | A POSIX timer (`timer_create()`) that delivers a **pulse** to a channel; you handle it in an ordinary thread |
| "I'm alive" | `semGive()` or `msgQSend()` to the monitor task | `MsgSendPulse()`: a tiny, non-blocking message (an 8-bit code and a value) queued on the monitor's channel |
| Restart | `taskRestart()`, or `taskDelete()` then `taskSpawn()` | `kill(pid, SIGKILL)`, `waitpid()`, `posix_spawn()`. The OS reclaims the dead process's memory, file descriptors and connections |
| Priorities | 0 is the highest, 255 the lowest | Higher numbers run first. 1 to 63 are open to every process by default |

The first row is the one that matters. On a flat address space, a worker with a wild pointer can corrupt the watchdog that is meant to catch it, and a restarted task still sees whatever shared state the failure left behind. On QNX the worker cannot touch the monitor's memory, and every restart starts from a clean process image.

## 2. The plan

```
             posix_spawn (SCHED_FIFO 45)
   monitor ───────────────────────────────▶ worker
   SCHED_FIFO 50                              │  every 20 ms:
   channel "selfheal-monitor"                 │    do the work
      ▲   ▲                                   │    MsgSendPulse(CHECKIN, cycle)
      │   └──────── CHECKIN pulse ────────────┘
      │
      └── TICK pulse every 20 ms, from its own timer
```

The monitor has one channel and one loop. Everything reaches it as a pulse: its own 20 ms tick, and the worker's check-ins. On every tick it asks three questions. Has the worker exited? Has it been silent for three cycles? Has a new worker failed to check in at all? Any "yes" means kill it if needed, then restart it. Too many restarts in two seconds means escalate.

The shared numbers live in [`selfheal.h`](code/selfheal.h):

```c
#define SERVICE "selfheal-monitor"
#define CYCLE_MS 20         /* the worker's period, and the monitor's tick */
#define HANG_CYCLES 3       /* no check-in for this many cycles: hung */
#define START_BUDGET_MS 150 /* a new worker must check in within this */
#define MAX_RESTARTS 3      /* more restarts than this ... */
#define WINDOW_MS 2000      /* ... within this window: stop and escalate */

#define MONITOR_PRIO 50
#define WORKER_PRIO 45

#define CODE_TICK (_PULSE_CODE_MINAVAIL + 1)
#define CODE_CHECKIN (_PULSE_CODE_MINAVAIL + 2)
```

Pulse codes for your own use go from `_PULSE_CODE_MINAVAIL` to `_PULSE_CODE_MAXAVAIL`. The kernel's pulses, such as `_PULSE_CODE_DISCONNECT`, are negative, so they never collide with yours.

## 3. The worker

The worker finds the monitor by name, then runs a fixed-period loop ([`worker.c`](code/worker.c)):

```c
int coid = name_open(SERVICE, 0);          /* a connection to the monitor's channel */

struct timespec next;
clock_gettime(CLOCK_MONOTONIC, &next);
for (;;) {
    next.tv_nsec += CYCLE_MS * 1000000L;   /* (carry into tv_sec omitted here) */
    (void)clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);

    cycle++;
    /* ... the real work of each cycle goes here ... */

    MsgSendPulse(coid, MONITOR_PRIO, CODE_CHECKIN, cycle);
}
```

Three choices are worth a sentence each.

- **An absolute sleep.** Sleeping *until* `next`, rather than *for* 20 ms, keeps the period from drifting by however long the work took. `CLOCK_MONOTONIC` can't be set back, so a clock change can't stretch a cycle either.
- **A pulse, not a message.** `MsgSend()` would block the worker until the monitor replied. A pulse is queued and the worker carries on, so a slow monitor can never hold up the work it is watching.
- **The pulse's priority.** On QNX, a thread that receives a pulse runs at the pulse's priority, lower as well as higher. If the worker sent at its own priority (`-1`), the monitor would drop to 45 while it handled each check-in. Sending at `MONITOR_PRIO` keeps it at 50.

The worker also accepts a few injected faults, for the tests in step 9: `SIGUSR1` makes it block forever, `SIGUSR2` makes it spin in a busy loop, and a flag file makes it crash at every start.

## 4. The monitor's channel and tick

The monitor registers its channel under a name, so the worker can find it without being told a process ID ([`monitor.c`](code/monitor.c)):

```c
name_attach_t *att = name_attach(NULL, SERVICE, 0);   /* /dev/name/local/selfheal-monitor */
```

Passing `NULL` as the first argument lets `name_attach()` create the channel itself, with the flags that make the kernel send `_PULSE_CODE_DISCONNECT` when a client goes away. The loop answers that pulse with `ConnectDetach()`; otherwise every dead worker would leave a connection behind.

The tick is a periodic POSIX timer whose event is a pulse to the monitor's own channel:

```c
int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);   /* a connection to ourselves */
SIGEV_PULSE_INIT(&ev, coid, MONITOR_PRIO, CODE_TICK, 0);
timer_create(CLOCK_MONOTONIC, &ev, &id);
it.it_value.tv_nsec = CYCLE_MS * 1000000L;
it.it_interval = it.it_value;
timer_settime(id, 0, &it, NULL);
```

> **A trap we fell into.** It is tempting to write `SIGEV_PULSE_PRIO_INHERIT` as the priority. That means the process's *initial* priority, which is the shell's priority, typically 10. The monitor raises itself to `SCHED_FIFO` 50 with `pthread_setschedparam()` when it starts, so with `INHERIT` every tick would quietly drop it back to 10. Give timer pulses an explicit priority.

Now one loop handles everything:

```c
for (;;) {
    rcvid_t rcvid = MsgReceive(att->chid, &msg, sizeof msg, NULL);
    if (rcvid > 0) { MsgError(rcvid, ENOSYS); continue; }    /* no messages, only pulses */
    if (msg.pulse.code == _PULSE_CODE_DISCONNECT) { ConnectDetach(msg.pulse.scoid); continue; }
    if (msg.pulse.code == CODE_CHECKIN) { last_seen = now; checked_in = 1; continue; }
    if (msg.pulse.code != CODE_TICK) continue;
    /* ... the tick: step 5 ... */
}
```

`MsgReceive()` returns 0 for a pulse and a receive ID for a message. This example uses no messages, so any that arrive are refused with `MsgError()`.

## 5. Spotting a failure

On every tick the monitor asks its three questions:

```c
while ((done = waitpid(-1, NULL, WNOHANG)) > 0)       /* reap every child that has ended */
    if (done == pid)
        why = "exited";                               /* it crashed or returned */
if (!why && checked_in && ms_since(last_seen, now) >= HANG_CYCLES * CYCLE_MS)
    why = "silent";                                   /* hung, or spinning */
else if (!why && !checked_in && ms_since(started, now) > START_BUDGET_MS)
    why = "did not check in";                         /* never got going */
```

`waitpid(-1, ..., WNOHANG)` reaps every child that has ended, without blocking: the current worker, and any old one killed at an earlier restart. A worker that exits is seen at the next tick, within 20 ms. A hang is seen 60 to 80 ms after the last check-in: three missed cycles, noticed at the next tick. The start budget catches a worker that starts but never reaches its loop, for example one stuck waiting on a resource at start-up.

All the times come from `CLOCK_MONOTONIC`. A watchdog must never be fooled by someone setting the date.

## 6. Restarting, at the right priority

```c
kill(pid, SIGKILL);            /* if it is still there: hung or spinning; reaped at a later tick */

posix_spawnattr_init(&attr);
posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSCHEDULER);
posix_spawnattr_setschedpolicy(&attr, SCHED_FIFO);
posix_spawnattr_setschedparam(&attr, &sp);           /* sp.sched_priority = WORKER_PRIO */
posix_spawn(&pid, path, NULL, &attr, argv, environ);
```

`SIGKILL` can't be caught or ignored, so a hung worker can't refuse to die. The monitor doesn't wait for it to go: the `waitpid()` loop of step 5 reaps it at a later tick. Waiting here, with `waitpid(pid, NULL, 0)`, looks tidier, but on QNX a process that crashes can be held for a while before it ends (step 9 shows why), and a watchdog must never block on the process it is watching. Without `POSIX_SPAWN_SETSCHEDULER` the child would inherit the monitor's priority, 50, and a spinning worker at 50 could keep the monitor off its CPU. With it, the worker always starts at 45, below the process meant to catch it.

That is the whole point of the priorities. Under `SCHED_FIFO` a thread runs until it blocks or a higher-priority thread becomes ready. A worker stuck in a busy loop at 45 still gets preempted by the monitor's tick at 50.

## 7. Don't restart forever

A worker that crashes at every start would be restarted every 20 ms forever, hiding a real fault behind a busy log. So the monitor keeps the times of recent restarts, forgets those older than the window, and stops when there are too many:

```c
for (int i = 0; i < n_restarts; i++)                 /* forget restarts older than the window */
    if (ms_since(restarts[i], now) <= WINDOW_MS)
        restarts[kept++] = restarts[i];
n_restarts = kept;

if (n_restarts >= MAX_RESTARTS) {
    printf("... Escalating: stop here (hand over to a standby, or go to a safe state)\n");
    return 2;
}
restarts[n_restarts++] = now;
```

In this codelab, escalating just means stopping with exit status 2. In a real system this is the moment to do something bigger. In hover, the node stops sending heartbeats as primary and hands command to its standby computer, which takes over one epoch up.

## 8. Build and run

On the host:

```
source ~/qnx800/qnxsdp-env.sh
cd docs/tutorial/code
make
```

Copy both programs to one directory on the target, then start the monitor there (replace `node-a` with your target's address):

```
ssh node-a mkdir -p /data/selfheal
scp monitor worker node-a:/data/selfheal/
ssh node-a
cd /data/selfheal && ./monitor
```

```
monitor: started worker, pid 2207746
monitor: worker checked in 24 ms after start
```

Every output on this page was recorded on a QNX 8.0 x86_64 QEMU node (`uname -a`: `QNX node-a 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64`, 2 CPUs) on Nov 28, 2026. Your process IDs, and the last digit or so of each time, will differ. The worker checks in about one cycle after it starts. From a second shell on the target you can see the two priorities:

```
pidin -F "%N %p %J" | grep -E "monitor|worker"
```

```
monitor             50f RECEIVE
worker              45f NANOSLEEP
```

The monitor waits in `MsgReceive()` for its next pulse, and the worker in `clock_nanosleep()` for its next cycle. The `f` after each priority stands for FIFO. A blocked thread shows the priority of the last pulse it received, which is why we chose the pulse priorities so carefully.

## 9. Break it on purpose

Use the process ID the monitor printed. hover's [`scripts/tutorial_check.sh`](../../scripts/tutorial_check.sh) runs all of these tests on a node in one go and checks each against this page; the outputs below come from it.

**A hang.** `kill -USR1 <pid>` makes the worker block forever without using the CPU, like a deadlock or a reply that never comes:

```
worker: hanging (blocked, not using the CPU)
monitor: worker silent for 76 ms, restarting (1 of 3)
monitor: started worker, pid 2613270
monitor: worker checked in 23 ms after start
```

**A spin.** `kill -USR2 <pid>` makes the worker loop at full speed at `SCHED_FIFO` 45. It is caught the same way, because the monitor at 50 still gets the CPU when its tick arrives:

```
worker: spinning at SCHED_FIFO 45
monitor: worker silent for 76 ms, restarting (2 of 3)
monitor: started worker, pid 2748437
monitor: worker checked in 22 ms after start
```

**A crash.** `kill -SEGV <pid>` crashes the worker as a wild pointer would. You might expect the monitor to see it exit at the next tick. On our node it saw silence instead:

```
monitor: worker silent for 77 ms, restarting (3 of 3)
monitor: started worker, pid 2879502
monitor: worker checked in 22 ms after start
```

The reason is `dumper`. The image `mkqnximage` built for us runs it, to write a core file for any process that dies on a signal like `SIGSEGV` (ours went to `/data/var/dumper/worker.core`). The crashed process is held until the core is written, and only then ends. So the worker went quiet, and the silence check caught it before its exit could be seen. This is also why the monitor never waits for a worker to end (step 6): with `waitpid(pid, NULL, 0)`, it would have been held up along with the crashed worker, behind `dumper` at priority 10. `dumper` doesn't hold every crash for the same time: in the crash loop below, the same `kill -SEGV` was seen as an exit in two of our three runs. Either way, the worker was replaced within 80 ms.

A crash that writes no core file is seen as an exit. `kill -KILL <pid>` ends the worker at once:

```
monitor: worker exited, restarting (1 of 3)
monitor: started worker, pid 3018766
monitor: worker checked in 21 ms after start
```

*(This was a few seconds after the crash above, so the window of step 7 had forgotten the earlier restarts.)*

**A crash loop.** Make every start fail, then crash the running worker:

```
touch /dev/shmem/selfheal-crash
kill -SEGV <pid>
```

The new workers exit as soon as they start. Each exit is seen at the next tick, and within about 100 ms the restart budget is spent:

```
monitor: worker exited, restarting (1 of 3)
monitor: started worker, pid 3166222
worker: crash flag set, exiting at start
monitor: worker exited, restarting (2 of 3)
monitor: started worker, pid 3170318
worker: crash flag set, exiting at start
monitor: worker exited, restarting (3 of 3)
monitor: started worker, pid 3174414
worker: crash flag set, exiting at start
monitor: worker exited; 3 restarts in 2000 ms did not help. Escalating: stop here (hand over to a standby, or go to a safe state)
```

The monitor exits with status 2.

*(The counts depend on what you did before; the window forgets restarts older than two seconds.)* Clean up with `rm /dev/shmem/selfheal-crash`. `/dev/shmem` is RAM-backed on QNX, so a forgotten flag never survives a reboot. Press Ctrl-C to stop the monitor; if a worker is left running, `slay -9 worker` ends it.

How fast is the restart? In hover, the same detection and restart for a hung control process measured **26 ms** from restart to first check-in, with the drone dipping 7 cm, on QNX 8.0 in QEMU ([run record](../evidence/20261123T054530Z-gauntlet/summary.md)).

## 10. What we learned on a real QNX 8.0 node

These came up while bringing hover up on QNX 8.0 in QEMU. None of them is a bug; all of them cost us time.

- **A received pulse sets the receiver's priority, down as well as up.** It is a feature: it is how QNX makes priority follow the work. But it means every pulse you set up needs a deliberate priority (steps 3 and 4).
- **Events delivered by a server must be registered.** If you use `ionotify()` to get a pulse when a socket is readable, QNX 8.0 requires you to register the event with `MsgRegisterEvent()` against the file descriptor first. Timer events from `timer_create()` need no registration.
- **`name_open()` of a local name sends no connect message.** Older examples answer an `_IO_CONNECT` message after `name_attach()`. On QNX 8.0, over two full test suites of opens and reopens, our channels never received one. Refusing all system messages with `MsgError()`, as the 8.0 `name_attach()` example does, is enough.
- **Starting a program over ssh:** `nohup ./monitor &` inside a compound command can leave the ssh session hanging, because the background subshell keeps its output open. `on -d ./monitor` starts it detached and returns at once.
- **A running binary can't be overwritten.** Remove the old copy (`rm`) before you copy a new one over it.
- **A crashed process can take a while to end.** With `dumper` running, a process that dies on a signal like `SIGSEGV` is held until its core file is written. A watchdog that waits for it to end waits behind `dumper`, and one that only watches for exits notices the crash late. Watch for silence as well as exits, and reap with `WNOHANG` (steps 5, 6 and 9).
- **Know where your files live.** `/tmp` was on disk on our image, so a fault flag left there survived reboots. `/dev/shmem` is RAM-backed.

## Going further

- **Two computers.** A restart can't fix a dead computer. hover runs this monitor (its `health` process) on two QNX nodes, makes the heartbeat itself depend on health, and lets the standby take over when the primary goes silent. Epochs and a plant witness stop the two from fighting over command. Start at [docs/02](../02-architecture.md).
- **More processes.** Give each monitored process its own entry, state and restart history, as hover's [`node/logic/health.c`](../../node/logic/health.c) does for control, redundancy and the I/O gateway.
- **Deadlines, not just silence.** Send the cycle's elapsed time in the pulse value, and the monitor can log late cycles long before they become hangs.

## References (QNX SDP 8.0)

- [`name_attach()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/n/name_attach.html), [`name_open()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/n/name_open.html)
- [`MsgSendPulse()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgsendpulse.html), [Pulses](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.getting_started/topic/s1_msg_Pulses.html) in *Getting Started with the QNX OS*
- [`timer_create()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timer_create.html), [`timer_settime()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timer_settime.html), [`clock_nanosleep()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/clock_nanosleep.html)
- [`posix_spawn()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/posix_spawn.html)
- [`ionotify()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/i/ionotify.html), [`MsgRegisterEvent()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgregisterevent.html)
- [Conforming to standards](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/devel_ConformingToStandards.html) (`_QNX_SOURCE`), in the *Programmer's Guide*
