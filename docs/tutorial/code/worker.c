/*
 * worker: does its job every 20 ms and checks in with the monitor after
 * each cycle. The monitor starts it; it never restarts itself.
 *
 * Faults you can inject, for the tutorial's tests:
 *   kill -USR1 <pid>   hang: block forever (a deadlock, a lost reply)
 *   kill -USR2 <pid>   spin: a busy loop at SCHED_FIFO 45 (a runaway loop)
 *   kill -SEGV <pid>   crash
 *   touch /dev/shmem/selfheal-crash   crash at every start (a crash loop)
 *
 * Part of the tutorial "A self-healing process on QNX 8.0" (../README.md).
 */
#include <signal.h>
#include <stdio.h>
#include <unistd.h>

#include <sys/dispatch.h>
#include <sys/neutrino.h>

#include "selfheal.h"

static volatile sig_atomic_t fault; /* 0, SIGUSR1 or SIGUSR2 */

static void on_signal(int sig)
{
    fault = sig;
}

int main(void)
{
    if (access(CRASH_FLAG, F_OK) == 0) {
        fprintf(stderr, "worker: crash flag set, exiting at start\n");
        return 1;
    }
    /* sigaction(), not signal(): the handler stays installed, and no
     * SA_RESTART, so a fault signal wakes the sleep below at once. */
    struct sigaction sa = {0};
    sa.sa_handler = on_signal;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGUSR1, &sa, NULL);
    sigaction(SIGUSR2, &sa, NULL);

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
}
