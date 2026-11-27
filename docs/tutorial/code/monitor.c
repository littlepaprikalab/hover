/*
 * monitor: starts the worker, watches its check-ins, and restarts it when it
 * hangs, spins or dies. If restarts don't help, it stops and escalates.
 *
 *   ./monitor [path-to-worker]      (default ./worker)
 *
 * Part of the tutorial "A self-healing process on QNX 8.0" (../README.md).
 */
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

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

    /* One line at a time, even into a file or a pipe, so our lines keep their
     * place among the worker's (stderr) and none is lost if we are killed. */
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

    uint64_t restarts[MAX_RESTARTS];
    int n_restarts = 0;
    int checked_in = 0;
    uint64_t started = now_ns(), last_seen = 0;
    pid_t pid = start_worker(worker);

    for (;;) {
        union {
            struct _pulse pulse;
            uint16_t type;
        } msg;
        rcvid_t rcvid = MsgReceive(att->chid, &msg, sizeof msg, NULL);
        uint64_t now = now_ns();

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
            if (!checked_in)
                printf("monitor: worker checked in %llu ms after start\n", ms_since(started, now));
            checked_in = 1;
            last_seen = now;
            continue;
        }
        if (msg.pulse.code != CODE_TICK)
            continue;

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

        /* Forget restarts older than the window. */
        int kept = 0;
        for (int i = 0; i < n_restarts; i++)
            if (ms_since(restarts[i], now) <= WINDOW_MS)
                restarts[kept++] = restarts[i];
        n_restarts = kept;

        if (pid > 0) {
            /* Hung or spinning: end it, but don't wait for it to go. A
             * crashed process is held while dumper (priority 10) writes its
             * core, and waiting here would hold the monitor back with it.
             * The waitpid() loop above reaps it at a later tick. */
            kill(pid, SIGKILL);
            pid = -1;
        }
        if (n_restarts >= MAX_RESTARTS) {
            printf("monitor: worker %s; %d restarts in %d ms did not help. "
                   "Escalating: stop here (hand over to a standby, or go to a safe state)\n",
                   why, n_restarts, WINDOW_MS);
            return 2;
        }
        restarts[n_restarts++] = now;
        printf("monitor: worker %s, restarting (%d of %d)\n", why, n_restarts, MAX_RESTARTS);
        started = now_ns();
        checked_in = 0;
        pid = start_worker(worker);
    }
}
