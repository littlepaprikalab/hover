/*
 * monitor2: stage 2 of the tutorial. Adds a 20 ms tick from a timer pulse,
 * runs at SCHED_FIFO 50, and starts the worker itself at SCHED_FIFO 45.
 * Once a second it prints how many ticks and check-ins arrived.
 *
 *   ./monitor2 [path-to-worker]      (default ./worker)
 *
 * Part of the tutorial "A self-healing process on QNX 8.0" (../README.md).
 */
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>

#include <sys/dispatch.h>
#include <sys/neutrino.h>

#include "selfheal.h"

extern char **environ;

/* Start the worker as its own process, at its own SCHED_FIFO priority. */
static pid_t start_worker(const char *path)
{
    posix_spawnattr_t attr;
    struct sched_param sp = {0};
    char *argv[] = {(char *)path, NULL};
    pid_t pid;

    sp.sched_priority = WORKER_PRIO;
    posix_spawnattr_init(&attr);
    /* Without this the child would inherit the monitor's priority. */
    posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSCHEDULER);
    posix_spawnattr_setschedpolicy(&attr, SCHED_FIFO);
    posix_spawnattr_setschedparam(&attr, &sp);
    int err = posix_spawn(&pid, path, NULL, &attr, argv, environ);
    posix_spawnattr_destroy(&attr);
    if (err != 0) {
        fprintf(stderr, "monitor: posix_spawn %s: %s\n", path, strerror(err));
        return -1;
    }
    printf("monitor: started worker, pid %d\n", (int)pid);
    return pid;
}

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

int main(int argc, char **argv)
{
    const char *worker = argc > 1 ? argv[1] : "./worker";
    struct sched_param sp = {.sched_priority = MONITOR_PRIO};

    /* One line at a time, even into a file or a pipe. */
    setvbuf(stdout, NULL, _IOLBF, 0);
    if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp) != 0)
        fprintf(stderr, "monitor: cannot run at SCHED_FIFO %d\n", MONITOR_PRIO);

    /* Our channel, registered as /dev/name/local/selfheal-monitor. */
    name_attach_t *att = name_attach(NULL, SERVICE, 0);
    if (!att) {
        perror("monitor: name_attach");
        return 1;
    }
    if (start_tick(att->chid) == -1) {
        perror("monitor: timer");
        return 1;
    }
    if (start_worker(worker) == -1)
        return 1;

    int ticks = 0, checkins = 0;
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
            ConnectDetach(msg.pulse.scoid);
            continue;
        }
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
    }
}
