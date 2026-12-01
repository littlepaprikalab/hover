# A self-healing process on QNX 8.0: heartbeats, pulses and restarts

*A hands-on codelab for developers coming from VxWorks, or from any RTOS where everything runs as tasks in one address space.*

You will build a **worker** that does a job every 20 ms and checks in after each cycle, and a **monitor** that starts it, watches its check-ins, and restarts it when it hangs, spins or crashes. If restarts stop helping, the monitor gives up and escalates instead of looping forever. You build the monitor in four stages, and run each one on a QNX 8.0 target before you go on to the next.

> **What you'll learn**
>
> - How QNX processes talk without blocking each other: **channels** and **pulses** (`name_attach()`, `name_open()`, `MsgSendPulse()`, `MsgReceive()`)
> - How to get a periodic tick as a message: a **timer that delivers a pulse** (`timer_create()` with `SIGEV_PULSE_INIT()`)
> - How to start and restart a process below its monitor's priority: `posix_spawn()` with `SCHED_FIFO`, `kill()`, `waitpid()`
> - Why every pulse needs a deliberate priority, and why a watchdog must never wait for the process it watches
> - How a **restart budget** turns repeated failure into escalation

| Step | What you do | About |
|---|---|---|
| [0](#0-get-a-qnx-80-target) | Get a QNX 8.0 target in QEMU (skip it if you have one) | 15 min |
| [1](#1-from-vxworks-tasks-to-qnx-processes), [2](#2-the-plan) | What changes from VxWorks, and the plan | 5 min |
| [3](#3-the-worker) | Read the worker | 5 min |
| [4](#4-stage-1-a-channel-and-a-pulse) | Stage 1: a channel and a pulse | 10 min |
| [5](#5-stage-2-a-tick-and-a-worker-of-its-own) | Stage 2: a tick, and a worker of its own | 10 min |
| [6](#6-stage-3-spot-a-failure-and-restart) | Stage 3: spot a failure, and restart | 15 min |
| [7](#7-stage-4-dont-restart-forever) | Stage 4: don't restart forever | 5 min |

The times are estimates. The code is in [`code/`](code/): the worker (`worker.c`), what it shares with the monitor (`selfheal.h`), and the monitor at each stage (`monitor1.c`, `monitor2.c`, `monitor3.c`, and the finished `monitor.c`); the finished pair is about 200 lines of C. Each stage is a complete program that adds to the one before, and every code block on this page is copied from those files, so you can type along or just read and run them.

Every output on this page was recorded on a QNX 8.0 x86_64 QEMU target, with 2 CPUs, on Nov 30, 2026. The full record is [`run.log`](run.log) (and [`setup.log`](setup.log) for step 0); hover's [`scripts/tutorial_check.sh`](../../scripts/tutorial_check.sh) runs every stage and checks it against this page. Your process IDs, and the last digit or so of each time, will differ.

This is the pattern at the heart of [hover](../../README.md), a failover kit for QNX 8.0 control applications. hover adds a second computer, epochs and a plant witness on top. Here we keep to one machine and two processes, so every line is visible.

## What you need

- **An x86_64 host with Ubuntu 22.04 or 24.04.** QNX SDP 8.0 also runs on Windows; the commands here are for Ubuntu.
- **QNX SDP 8.0**, free for non-commercial use through [QNX Everywhere](https://qnx.software/en/developers/get-started/qnx-everywhere), installed in `~/qnx800`. `source ~/qnx800/qnxsdp-env.sh` puts `qcc` and `mkqnximage` on your path, and `qcc -V` should list `gcc_ntox86_64`.
- **A QNX 8.0 target** you can reach as root over ssh. Step 0 builds one.
- **This code.** It lives in the hover repository: `git clone https://github.com/littlepaprikalab/hover.git`, then run the commands from step 4 on in the `hover` directory.

## 0. Get a QNX 8.0 target

Skip this step if you already have one. `mkqnximage`, which comes with SDP 8.0, builds a QEMU image in a directory of its own and starts it on libvirt's NAT network, `virbr0`.

Install QEMU and libvirt, and let yourself use KVM. These are the packages our Ubuntu 24.04 host had; libvirt provides the NAT network, `virbr0`, that the target joins:

```sh
sudo apt install qemu-system qemu-utils bridge-utils libvirt-daemon-system libvirt-clients
sudo usermod -aG kvm $USER       # then log out and back in
```

Without KVM, QEMU still runs, but much more slowly. Then build the image and start it. If you have no ssh key yet, the first line makes one (it is the command `mkqnximage --help` suggests):

```sh
ssh-keygen -q -t ed25519 -N '' -f ~/.ssh/id_ed25519
source ~/qnx800/qnxsdp-env.sh
mkdir ~/qnx-target && cd ~/qnx-target
mkqnximage --type=qemu --arch=x86_64 --ssh-ident=$HOME/.ssh/id_ed25519.pub --build
mkqnximage --run=-h
```

The build took 11 s on our host. `--run=-h` starts QEMU in the background and returns at once, with the target's console in `output/qemu.out`; the target answered ssh about 10 s later. Two things to know about `--run`:

- Without `-h` it turns your terminal into the target's console until QEMU exits (Ctrl-A, then X, leaves it).
- Before it starts QEMU, it checks that QEMU's bridge helper is setuid root, that `/etc/qemu/bridge.conf` allows `virbr0`, and that `virbr0` exists. If any of these is missing, it runs its own set-up script with `sudo`, so the first `--run` may ask for your password. If `virbr0` itself is missing, that script makes a bridge of its own (`br0`, 172.31.1.1/24) instead, and the addresses below will differ: install libvirt first.

The target gets its address from libvirt's DHCP, in 192.168.122.0/24. `mkqnximage --getip` is meant to print it, but it needs `arp` (package `net-tools`), which Ubuntu 24.04 doesn't install; without it, it prints only this, and still exits 0:

```text
Cannot find arp command.
```

So ask the host's neighbour table instead, and log in with the address it shows (ours was 192.168.122.76):

```sh
ip neigh show dev virbr0
ssh root@192.168.122.76 uname -a
```

```text
192.168.122.76 lladdr 52:54:00:2d:ba:9c STALE
Warning: Permanently added '192.168.122.76' (ED25519) to the list of known hosts.
QNX noname 8.0.0 2026/10/30-09:10:05EDT x86pc x86_64
```

If `ip neigh` has no entry yet, `cat /var/lib/libvirt/dnsmasq/virbr0.status` shows libvirt's DHCP leases, the target's among them. The first ssh asks you to accept the target's host key. From here on, `<target>` means that address. When you are done, stop the target with `mkqnximage --stop`, run in `~/qnx-target` (in a new shell, `source ~/qnx800/qnxsdp-env.sh` first): like `--getip`, it works on the image in the directory you run it in.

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

![The plan: the monitor, at SCHED_FIFO 50, owns the channel selfheal-monitor and starts the worker at SCHED_FIFO 45 with posix_spawn(); the worker sends a CHECKIN pulse every 20 ms, and a timer sends the monitor a TICK pulse every 20 ms](img/plan.svg)

The monitor has one channel and one loop. Everything reaches it as a pulse: its own 20 ms tick, and the worker's check-ins. On every tick it asks three questions. Has the worker exited? Has it been silent for three cycles? Has a new worker failed to check in at all? Any "yes" means kill it if needed, then restart it. Too many restarts in two seconds means escalate.

You will build that in four stages: first just the channel and the check-ins (stage 1), then the tick and the worker's start (stage 2), then the three questions and the restart (stage 3), and last the restart budget (stage 4).

The numbers the monitor and the worker share live in [`selfheal.h`](code/selfheal.h):

```c
/* The monitor's channel, registered under /dev/name/local/. */
#define SERVICE "selfheal-monitor"

#define CYCLE_MS 20         /* the worker's period, and the monitor's tick */
#define HANG_CYCLES 3       /* no check-in for this many cycles: hung */
#define START_BUDGET_MS 150 /* a new worker must check in within this */
#define MAX_RESTARTS 3      /* more restarts than this ... */
#define WINDOW_MS 2000      /* ... within this window: stop and escalate */

/* SCHED_FIFO priorities: the monitor above the worker, so a worker stuck in
 * a busy loop cannot starve the process that is meant to catch it. */
#define MONITOR_PRIO 50
#define WORKER_PRIO 45

/* Pulse codes go in the application range; the kernel's own are negative. */
#define CODE_TICK (_PULSE_CODE_MINAVAIL + 1)
#define CODE_CHECKIN (_PULSE_CODE_MINAVAIL + 2)
```

Pulse codes for your own use go from `_PULSE_CODE_MINAVAIL` to `_PULSE_CODE_MAXAVAIL`. The kernel's pulses, such as `_PULSE_CODE_DISCONNECT`, are negative, so they never collide with yours.

## 3. The worker

The worker finds the monitor by name, then runs a fixed-period loop ([`worker.c`](code/worker.c)); the part left out (`/* ... */`) is the fault injection you will use in stage 3:

```c
/* A connection to the monitor's channel, by name. */
int coid = name_open(SERVICE, 0);
if (coid == -1) {
    perror("worker: name_open");
    return 1;
}

uint32_t cycle = 0;
struct timespec next;
clock_gettime(CLOCK_MONOTONIC, &next);

for (;;) {
    /* Sleep to an absolute time, so the period does not drift. */
    next.tv_nsec += CYCLE_MS * 1000000L;
    if (next.tv_nsec >= 1000000000L) {
        next.tv_nsec -= 1000000000L;
        next.tv_sec++;
    }
    /* A signal (one of the faults above) may wake it early: fine, the
     * fault is then handled at once. */
    (void)clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);
    /* ... */
    cycle++;
    /* ... the real work of each cycle goes here ... */

    /* Check in: a pulse is a tiny, non-blocking message, so a slow
     * monitor can never hold the worker up. Send it at the monitor's
     * priority: a received pulse sets the receiving thread's priority,
     * and the monitor should stay above the worker. */
    if (MsgSendPulse(coid, MONITOR_PRIO, CODE_CHECKIN, cycle) == -1) {
        perror("worker: MsgSendPulse");
        return 1;
    }
}
```

Three choices are worth a sentence each.

- **An absolute sleep.** Sleeping *until* `next`, rather than *for* 20 ms, keeps the period from drifting by however long the work took. `CLOCK_MONOTONIC` can't be set back, so a clock change can't stretch a cycle either.
- **A pulse, not a message.** `MsgSend()` would block the worker until the monitor replied. A pulse is queued and the worker carries on, so a slow monitor can never hold up the work it is watching. The pulse's value is the cycle number, so the monitor can see it.
- **The pulse's priority.** On QNX, a thread that receives a pulse runs at the pulse's priority, lower as well as higher. If the worker sent at its own priority (`-1`), the monitor would drop to 45 while it handled each check-in. Sending at `MONITOR_PRIO` keeps it at 50.

## 4. Stage 1: a channel and a pulse

The monitor's first job is to own a channel that the worker can find by name, and to receive the worker's pulses on it ([`monitor1.c`](code/monitor1.c)):

```c
/* Our channel, registered as /dev/name/local/selfheal-monitor. */
name_attach_t *att = name_attach(NULL, SERVICE, 0);
if (!att) {
    perror("monitor: name_attach");
    return 1;
}
printf("monitor: waiting for check-ins on %s\n", SERVICE);

for (;;) {
    union {
        struct _pulse pulse;
        uint16_t type;
    } msg;
    rcvid_t rcvid = MsgReceive(att->chid, &msg, sizeof msg, NULL);

    if (rcvid == -1) {
        if (errno == EINTR)
            continue;
        perror("monitor: MsgReceive");
        return 1;
    }
    if (rcvid > 0) { /* a message: this example only uses pulses */
        MsgError(rcvid, ENOSYS);
        continue;
    }
    if (msg.pulse.code == _PULSE_CODE_DISCONNECT) {
        /* A worker closed its connection or died: free our side. */
        printf("monitor: a worker disconnected\n");
        ConnectDetach(msg.pulse.scoid);
        continue;
    }
    if (msg.pulse.code == CODE_CHECKIN) {
        int cycle = msg.pulse.value.sival_int; /* what the worker sent */
        if (cycle == 1 || cycle % 50 == 0)
            printf("monitor: check-in, cycle %d\n", cycle);
    }
}
```

- `name_attach()` registers the name under `/dev/name/local/`, which is where the worker's `name_open()` looks it up. Passing `NULL` as the first argument lets it create the channel itself, with the flags that make the kernel send `_PULSE_CODE_DISCONNECT` when a client goes away. The loop answers that pulse with `ConnectDetach()`; otherwise every dead worker would leave a connection behind.
- `MsgReceive()` returns 0 for a pulse and a receive ID for a message. This example uses no messages, so any that arrive are refused with `MsgError()`.

**Build everything and copy it to the target**, once for all four stages, from the `hover` directory:

```sh
source ~/qnx800/qnxsdp-env.sh
cd docs/tutorial/code
make
ssh root@<target> mkdir -p /data/selfheal
scp worker monitor1 monitor2 monitor3 monitor root@<target>:/data/selfheal/
```

`make` builds the worker and all four monitors with `qcc`. If you copy them again later, stop them first: a running binary can't be overwritten on QNX.

**Run it.** In one shell, start the monitor:

```sh
ssh root@<target>
cd /data/selfheal && ./monitor1
```

In a second shell, start the worker by hand:

```sh
ssh root@<target>
cd /data/selfheal && ./worker
```

**Checkpoint.** The first shell shows the check-ins arriving, with the cycle number the worker sent, one line a second:

```text
monitor: waiting for check-ins on selfheal-monitor
monitor: check-in, cycle 1
monitor: check-in, cycle 50
monitor: check-in, cycle 100
```

Now press Ctrl-C in the worker's shell. The worker dies, the kernel closes its connection, and the monitor gets the disconnect pulse:

```text
monitor: a worker disconnected
```

Press Ctrl-C in the first shell to stop the monitor.

## 5. Stage 2: a tick, and a worker of its own

To notice silence, the monitor needs a clock of its own. On QNX that is a periodic POSIX timer whose event is a pulse to the monitor's own channel ([`monitor2.c`](code/monitor2.c)):

```c
/* A periodic timer that delivers a pulse to our own channel. */
static int start_tick(int chid)
{
    struct sigevent ev;
    struct itimerspec it = {0};
    timer_t id;

    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1)
        return -1;
    /* An explicit priority, not SIGEV_PULSE_PRIO_INHERIT: that means the
     * process's initial priority (the shell's), and every tick would drop
     * the monitor back to it. */
    SIGEV_PULSE_INIT(&ev, coid, MONITOR_PRIO, CODE_TICK, 0);
    if (timer_create(CLOCK_MONOTONIC, &ev, &id) == -1)
        return -1;
    it.it_value.tv_nsec = CYCLE_MS * 1000000L;
    it.it_interval = it.it_value;
    return timer_settime(id, 0, &it, NULL);
}
```

> **A trap we fell into.** It is tempting to write `SIGEV_PULSE_PRIO_INHERIT` as the priority. That means the process's *initial* priority, which is the shell's priority, typically 10. The monitor raises itself to `SCHED_FIFO` 50 when it starts, so with `INHERIT` every tick would quietly drop it back to 10. Give timer pulses an explicit priority.

The monitor raises itself to `SCHED_FIFO` 50 at the start of `main()`:

```c
if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp) != 0)
    fprintf(stderr, "monitor: cannot run at SCHED_FIFO %d\n", MONITOR_PRIO);
```

and now it starts the worker itself, as its own process, at `SCHED_FIFO` 45:

```c
sp.sched_priority = WORKER_PRIO;
posix_spawnattr_init(&attr);
/* Without this the child would inherit the monitor's priority. */
posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSCHEDULER);
posix_spawnattr_setschedpolicy(&attr, SCHED_FIFO);
posix_spawnattr_setschedparam(&attr, &sp);
int err = posix_spawn(&pid, path, NULL, &attr, argv, environ);
posix_spawnattr_destroy(&attr);
```

Without `POSIX_SPAWN_SETSCHEDULER` the child would inherit the monitor's priority, 50, and a spinning worker at 50 could keep the monitor off its CPU. With it, the worker always starts below the process meant to catch it. That is the whole point of the priorities: under `SCHED_FIFO` a thread runs until it blocks or a higher-priority thread becomes ready, so a worker stuck in a busy loop at 45 still gets preempted by the monitor's tick at 50.

For now the loop just counts both kinds of pulse, and reports once a second:

```c
if (msg.pulse.code == CODE_CHECKIN) {
    checkins++;
    continue;
}
if (msg.pulse.code != CODE_TICK)
    continue;

/* Every tick. Once a second, say how many of each arrived. */
if (++ticks == 1000 / CYCLE_MS) {
    printf("monitor: %d ticks and %d check-ins in the last second\n", ticks, checkins);
    ticks = checkins = 0;
}
```

**Run it**, in the first shell (the second is free now; the monitor starts the worker):

```sh
./monitor2
```

**Checkpoint.** One tick and one check-in every 20 ms:

```text
monitor: started worker, pid 15716367
monitor: 50 ticks and 49 check-ins in the last second
monitor: 50 ticks and 50 check-ins in the last second
```

In the second shell, look at the two priorities:

```sh
pidin -F "%N %p %J" | grep -E "monitor|worker"
```

```text
monitor2            50f RECEIVE
worker              45f NANOSLEEP
```

The `f` after each priority stands for FIFO. The monitor waits in `MsgReceive()` for its next pulse, and the worker in `clock_nanosleep()` for its next cycle. A blocked thread shows the priority of the last pulse it received, which is why the pulse priorities were chosen so carefully. Press Ctrl-C to stop the monitor. That stops the worker too: `posix_spawn()` without `POSIX_SPAWN_SETPGROUP` keeps it in the monitor's process group, and the terminal sends Ctrl-C's `SIGINT` to the whole group. If the monitor dies some other way, say `slay monitor2` from the other shell, a healthy worker ends by itself at its next check-in, when its pulse fails; a hung or spinning one stays behind until `slay worker` ends it.

## 6. Stage 3: spot a failure, and restart

Now the monitor remembers when the worker last checked in ([`monitor3.c`](code/monitor3.c)):

```c
if (msg.pulse.code == CODE_CHECKIN) {
    if (!checked_in)
        printf("monitor: worker checked in %llu ms after start\n", ms_since(started, now));
    checked_in = 1;
    last_seen = now;
    continue;
}
```

and on every tick it asks its three questions:

```c
/* Every tick: did the worker die, go quiet, or never start?
 * Reap every child that has ended, without blocking: the current
 * worker, and any old one killed at an earlier restart. */
char why[64] = "";
pid_t done;
while ((done = waitpid(-1, NULL, WNOHANG)) > 0)
    if (done == pid) {
        snprintf(why, sizeof why, "exited");
        pid = -1;
    }
if (!why[0] && checked_in && ms_since(last_seen, now) >= HANG_CYCLES * CYCLE_MS)
    snprintf(why, sizeof why, "silent for %llu ms", ms_since(last_seen, now));
else if (!why[0] && !checked_in && ms_since(started, now) > START_BUDGET_MS)
    snprintf(why, sizeof why, "did not check in within %d ms", START_BUDGET_MS);
if (!why[0])
    continue;
```

`waitpid(-1, ..., WNOHANG)` reaps every child that has ended, without blocking: the current worker, and any old one killed at an earlier restart. A worker that exits is seen at the next tick, within 20 ms. A hang is seen 60 to 80 ms after the last check-in: three missed cycles, noticed at the next tick. The start budget catches a worker that starts but never reaches its loop, for example one stuck waiting on a resource at start-up. All the times come from `CLOCK_MONOTONIC`: a watchdog must never be fooled by someone setting the date.

Any "yes", and it restarts the worker:

```c
if (pid > 0) {
    /* Hung or spinning: end it, but don't wait for it to go. A
     * crashed process is held while dumper (priority 10) writes its
     * core, and waiting here would hold the monitor back with it.
     * The waitpid() loop above reaps it at a later tick. */
    kill(pid, SIGKILL);
    pid = -1;
}
printf("monitor: worker %s, restarting\n", why);
started = now_ns();
checked_in = 0;
pid = start_worker(worker);
```

`SIGKILL` can't be caught or ignored, so a hung worker can't refuse to die. The monitor doesn't wait for it to go: the `waitpid()` loop reaps it at a later tick. Waiting here, with `waitpid(pid, NULL, 0)`, looks tidier, but on QNX a process that crashes can be held for a while before it ends (you will see why below), and a watchdog must never block on the process it is watching.

**Run it**, in the first shell:

```sh
./monitor3
```

```text
monitor: started worker, pid 16302095
monitor: worker checked in 23 ms after start
```

### Break it on purpose

The worker takes a few injected faults ([`worker.c`](code/worker.c)). `SIGUSR1` and `SIGUSR2` set a flag that the loop acts on after its sleep:

```c
if (fault == SIGUSR1) {
    fprintf(stderr, "worker: hanging (blocked, not using the CPU)\n");
    for (;;)
        pause();
}
if (fault == SIGUSR2) {
    fprintf(stderr, "worker: spinning at SCHED_FIFO %d\n", WORKER_PRIO);
    for (volatile unsigned long n = 0;; n++) {
    }
}
```

and a flag file makes it exit as soon as it starts:

```c
if (access(CRASH_FLAG, F_OK) == 0) {
    fprintf(stderr, "worker: crash flag set, exiting at start\n");
    return 1;
}
```

Use the process ID the monitor printed, in the second shell.

**A hang.** `kill -USR1 <pid>` makes the worker block forever without using the CPU, like a deadlock or a reply that never comes:

```text
worker: hanging (blocked, not using the CPU)
monitor: worker silent for 77 ms, restarting
monitor: started worker, pid 16494613
monitor: worker checked in 23 ms after start
```

Here is that hang on a timeline, with the monitor's ticks in between:

![Timeline of the hang: the worker's last check-in at 0 ms, no check-ins at 20, 40 and 60 ms, the monitor's ticks seeing 17, 37, 57 and then 77 ms of silence, the restart at 77 ms, and the new worker's first check-in 23 ms later](img/hang-timeline.svg)

**A spin.** `kill -USR2 <pid>` makes the worker loop at full speed at `SCHED_FIFO` 45. It is caught the same way, because the monitor at 50 still gets the CPU when its tick arrives:

```text
worker: spinning at SCHED_FIFO 45
monitor: worker silent for 76 ms, restarting
monitor: started worker, pid 16674831
monitor: worker checked in 23 ms after start
```

**A crash.** `kill -SEGV <pid>` crashes the worker as a wild pointer would. In the run on this page, the monitor saw it exit at the next tick:

```text
monitor: worker exited, restarting
monitor: started worker, pid 16855055
monitor: worker checked in 22 ms after start
```

Try it a few times, though, and you may see `worker silent for 77 ms, restarting` instead: in four of the seven runs we kept logs of on this target, that is what happened. The reason is `dumper`. The image `mkqnximage` builds runs it to write a core file for any process that dies on a signal like `SIGSEGV` (in `/data/var/dumper/`), and the crashed process is held until the core is written. When that takes a while, the worker goes quiet first, and the silence check catches it before its exit can be seen. Either way the worker is replaced within 80 ms. It is also why the monitor never waits for a worker to end: with `waitpid(pid, NULL, 0)` it would be held up along with the crashed worker, behind `dumper` at priority 10.

**A crash with no core file.** `kill -KILL <pid>` ends the worker at once, with no core for `dumper` to write, so it is seen as an exit at the next tick:

```text
monitor: worker exited, restarting
monitor: started worker, pid 17031182
monitor: worker checked in 21 ms after start
```

**A crash loop.** Make every start fail, then crash the running worker:

```sh
touch /dev/shmem/selfheal-crash
kill -SEGV <pid>
```

Each new worker exits as soon as it starts, each exit is seen at the next tick, and stage 3 restarts it again, and again:

```text
monitor: worker exited, restarting
monitor: started worker, pid 17182722
worker: crash flag set, exiting at start
monitor: worker exited, restarting
monitor: started worker, pid 17186818
worker: crash flag set, exiting at start
monitor: worker exited, restarting
monitor: started worker, pid 17190914
worker: crash flag set, exiting at start
```

…and so on, about 50 times a second, until you press Ctrl-C. That is the problem stage 4 fixes. Remove the flag for now: `rm /dev/shmem/selfheal-crash`.

## 7. Stage 4: don't restart forever

A worker that fails at every start, restarted every 20 ms forever, hides a real fault behind a busy log. So the finished monitor keeps the times of recent restarts ([`monitor.c`](code/monitor.c)):

```c
uint64_t restarts[MAX_RESTARTS];
int n_restarts = 0;
```

and before each restart it forgets those older than the window, and stops when there are too many:

```c
/* Forget restarts older than the window. */
int kept = 0;
for (int i = 0; i < n_restarts; i++)
    if (ms_since(restarts[i], now) <= WINDOW_MS)
        restarts[kept++] = restarts[i];
n_restarts = kept;
/* ... */
if (n_restarts >= MAX_RESTARTS) {
    printf("monitor: worker %s; %d restarts in %d ms did not help. "
           "Escalating: stop here (hand over to a standby, or go to a safe state)\n",
           why, n_restarts, WINDOW_MS);
    return 2;
}
restarts[n_restarts++] = now;
printf("monitor: worker %s, restarting (%d of %d)\n", why, n_restarts, MAX_RESTARTS);
```

**Run it**, in the first shell: `./monitor`. Its worker checks in as before. Then, in the second shell, start the same crash loop as in stage 3:

```sh
touch /dev/shmem/selfheal-crash
kill -SEGV <pid>
```

```text
monitor: worker exited, restarting (1 of 3)
monitor: started worker, pid 17829890
worker: crash flag set, exiting at start
monitor: worker exited, restarting (2 of 3)
monitor: started worker, pid 17838082
worker: crash flag set, exiting at start
monitor: worker exited, restarting (3 of 3)
monitor: started worker, pid 17842178
worker: crash flag set, exiting at start
monitor: worker exited; 3 restarts in 2000 ms did not help. Escalating: stop here (hand over to a standby, or go to a safe state)
```

The monitor exits with status 2: `echo $?` in the first shell prints `2`. Clean up with `rm /dev/shmem/selfheal-crash`. `/dev/shmem` is RAM-backed on QNX, so a forgotten flag never survives a reboot.

In this codelab, escalating just means stopping with exit status 2. In a real system this is the moment to do something bigger. In hover, the node stops sending heartbeats as primary and hands command to its standby computer, which takes over one epoch up.

How fast is the restart? In hover, the same detection and restart for a hung control process measured **26 ms** from restart to first check-in, with the drone dipping 7 cm, on QNX 8.0 in QEMU ([run record](../evidence/20261123T054530Z-gauntlet/summary.md)).

## 8. What we learned on a real QNX 8.0 node

These came up while bringing hover up on QNX 8.0 in QEMU, and while testing this codelab. None of them is a bug; all of them cost us time.

- **A received pulse sets the receiver's priority, down as well as up.** It is a feature: it is how QNX makes priority follow the work. But it means every pulse you set up needs a deliberate priority (steps 3 and 5).
- **A crashed process can take a while to end.** With `dumper` running, a process that dies on a signal like `SIGSEGV` is held until its core file is written. A watchdog that waits for it to end waits behind `dumper`, and one that only watches for exits notices the crash late. Watch for silence as well as exits, and reap with `WNOHANG` (step 6).
- **Events delivered by a server must be registered.** If you use `ionotify()` to get a pulse when a socket is readable, QNX 8.0 requires you to register the event with `MsgRegisterEvent()` against the file descriptor first. Timer events from `timer_create()` need no registration.
- **`name_open()` of a local name sends no connect message.** Older examples answer an `_IO_CONNECT` message after `name_attach()`. On QNX 8.0, over two full test suites of opens and reopens, our channels never received one. Refusing all system messages with `MsgError()`, as the 8.0 `name_attach()` example does, is enough.
- **Starting a program over ssh:** `nohup ./monitor &` inside a compound command can leave the ssh session hanging, because the background subshell keeps its output open. `on -d ./monitor` starts it detached and returns at once.
- **A running binary can't be overwritten.** Remove the old copy (`rm`) before you copy a new one over it.
- **Know where your files live.** `/tmp` was on disk on our image, so a fault flag left there survived reboots. `/dev/shmem` is RAM-backed.
- **`mkqnximage --getip` needs `arp`.** Without it, it prints an error and exits 0, so a script can't tell it failed (step 0).

## Going further

- **Two computers.** A restart can't fix a dead computer. hover runs this monitor (its `health` process) on two QNX nodes, makes the heartbeat itself depend on health, and lets the standby take over when the primary goes silent. Epochs and a plant witness stop the two from fighting over command. Start at [docs/02](../02-architecture.md).
- **More processes.** Give each monitored process its own entry, state and restart history, as hover's [`node/logic/health.c`](../../node/logic/health.c) does for control, redundancy and the I/O gateway.
- **Deadlines, not just silence.** The pulse's value already carries the cycle number (stage 1). Send the cycle's elapsed time instead, and the monitor can log late cycles long before they become hangs.

## References (QNX SDP 8.0)

- [`mkqnximage`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/m/mkqnximage.html), in the *Utilities Reference*
- [`name_attach()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/n/name_attach.html), [`name_open()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/n/name_open.html)
- [`MsgSendPulse()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgsendpulse.html), [Pulses](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.getting_started/topic/s1_msg_Pulses.html) in *Getting Started with the QNX OS*
- [`timer_create()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timer_create.html), [`timer_settime()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/t/timer_settime.html), [`clock_nanosleep()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/c/clock_nanosleep.html)
- [`posix_spawn()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/p/posix_spawn.html), [`waitpid()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/w/waitpid.html)
- [`ionotify()`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/i/ionotify.html), [`MsgRegisterEvent()`](https://qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.lib_ref/topic/m/msgregisterevent.html)
- [`pidin`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/p/pidin.html), [`slay`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/s/slay.html), [`on`](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.utilities/topic/o/on.html), in the *Utilities Reference*
- [Conforming to standards](https://www.qnx.com/developers/docs/8.0/com.qnx.doc.neutrino.prog/topic/devel_ConformingToStandards.html) (`_QNX_SOURCE`), in the *Programmer's Guide*
