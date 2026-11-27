/*
 * selfheal.h: what the monitor and the worker share.
 *
 * Part of the tutorial "A self-healing process on QNX 8.0" (../README.md).
 */
#ifndef SELFHEAL_H
#define SELFHEAL_H

#include <stdint.h>
#include <time.h>

#include <sys/neutrino.h>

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

/* A file whose presence makes the worker crash at start (a crash loop).
 * /dev/shmem is RAM-backed on QNX, so it never survives a reboot. */
#define CRASH_FLAG "/dev/shmem/selfheal-crash"

static inline uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static inline unsigned long long ms_since(uint64_t then_ns, uint64_t now)
{
    return now > then_ns ? (now - then_ns) / 1000000ull : 0;
}

#endif
