/*
 * QNX 8.0 glue: process priorities and process start (docs/02, "Node
 * processes"). Health runs above control, so a control task stuck in a loop
 * cannot starve the process that is meant to detect it.
 *
 *   fo_sched_self   pthread_setschedparam()  SCHED_FIFO at the configured priority
 *   fo_spawn        posix_spawn() with POSIX_SPAWN_SETSCHEDULER: each child
 *                   starts at its own priority instead of inheriting health's
 *
 * Checked against the QNX SDP 8.0 C Library Reference: pthread_setschedparam,
 * posix_spawn, posix_spawnattr_setflags, posix_spawnattr_setschedpolicy,
 * posix_spawnattr_setschedparam, sched_param; and the System Architecture
 * guide, "Scheduling priority": priorities 1 to 63 are open to every process
 * by default (procnto -P), and the nodes run these as root.
 */
#include <pthread.h>
#include <sched.h>
#include <spawn.h>
#include <string.h>

#include "ipc.h"

extern char **environ;

static void fifo_param(struct sched_param *sp, int prio)
{
    memset(sp, 0, sizeof *sp);
    sp->sched_priority = prio;
}

int fo_sched_self(int prio)
{
    struct sched_param sp;

    if (prio <= 0)
        return 0;
    fifo_param(&sp, prio);
    return pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
}

pid_t fo_spawn(const char *path, char *const argv[], int prio)
{
    posix_spawnattr_t attr;
    struct sched_param sp;
    pid_t pid;

    /* Without scheduling attributes the child takes the caller's policy and
     * priority (posix_spawn()). */
    if (prio <= 0)
        return posix_spawn(&pid, path, NULL, NULL, argv, environ) == 0 ? pid : -1;
    if (posix_spawnattr_init(&attr) != 0)
        return -1;
    fifo_param(&sp, prio);
    /* POSIX_SPAWN_SETSCHEDULER applies both the policy and the parameters
     * (posix_spawn(): no need for POSIX_SPAWN_SETSCHEDPARAM as well).
     * posix_spawn() returns once the child has initialized, which runs at the
     * child's priority: spawning the low-priority faultd holds health up for
     * that long. It happens at boot and when faultd exits, never in the
     * recovery ladder's restarts. */
    int r = posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSCHEDULER) != 0 ||
            posix_spawnattr_setschedpolicy(&attr, SCHED_FIFO) != 0 ||
            posix_spawnattr_setschedparam(&attr, &sp) != 0 ||
            posix_spawn(&pid, path, NULL, &attr, argv, environ) != 0;
    posix_spawnattr_destroy(&attr);
    return r ? -1 : pid;
}
