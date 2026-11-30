/*
 * QNX 8.0 glue: process priorities and process start (docs/02, "Node
 * processes"). Health runs above control, so a control task stuck in a loop
 * cannot starve the process that is meant to detect it.
 *
 *   fo_sched_self   pthread_setschedparam()  SCHED_FIFO at the configured priority
 *   fo_spawn        posix_spawn() with POSIX_SPAWN_SETSCHEDULER: each child
 *                   starts at its own priority instead of inheriting health's,
 *                   and with a core file size limit of 0 (setrlimit())
 *
 * Checked against the QNX SDP 8.0 C Library Reference: pthread_setschedparam,
 * posix_spawn, posix_spawnattr_setflags, posix_spawnattr_setschedpolicy,
 * posix_spawnattr_setschedparam, sched_param; and the System Architecture
 * guide, "Scheduling priority": priorities 1 to 63 are open to every process
 * by default (procnto -P), and the nodes run these as root. Core files:
 * getrlimit, setrlimit, prlimit ("a limit of 0 prevents the creation of a
 * core file") and the dumper utility (it cuts a core file at RLIMIT_CORE).
 */
#include <pthread.h>
#include <sched.h>
#include <spawn.h>
#include <string.h>
#include <sys/resource.h>

#include "ipc.h"

extern char **environ;

static void fifo_param(struct sched_param *sp, int prio)
{
    memset(sp, 0, sizeof *sp);
    sp->sched_priority = prio;
}

/* posix_spawn() with a core file limit of 0 for the child, so a child that
 * crashes ends at once. The QEMU image runs dumper, which holds a process that
 * dies on a signal such as SIGSEGV until its core file is written; health
 * kills and reaps a failed process before it restarts it (health/main.c,
 * stop()), so it would otherwise wait behind dumper, at priority 50 behind 10,
 * and stop ticking for that long. The child inherits the limit from the
 * caller, so health lowers its own only around posix_spawn() (health is
 * single-threaded) and keeps its own core files. Verified on node-a (Nov 30,
 * kill -SEGV on control): with the limit, procnto marks control NOCOREDUMP,
 * dumper writes nothing and the process is a zombie within 2 ms; without it,
 * dumper held control for 58 to 233 ms and health blocked for up to 174 ms. */
static int spawn_without_core(pid_t *pid, const char *path, const posix_spawnattr_t *attr,
                              char *const argv[])
{
    struct rlimit saved, none;
    int have = getrlimit(RLIMIT_CORE, &saved) == 0;

    if (have) {
        none.rlim_cur = 0;
        none.rlim_max = saved.rlim_max;
        (void)setrlimit(RLIMIT_CORE, &none);
    }
    int r = posix_spawn(pid, path, NULL, attr, argv, environ);
    if (have)
        (void)setrlimit(RLIMIT_CORE, &saved);
    return r;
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
        return spawn_without_core(&pid, path, NULL, argv) == 0 ? pid : -1;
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
            spawn_without_core(&pid, path, &attr, argv) != 0;
    posix_spawnattr_destroy(&attr);
    return r ? -1 : pid;
}
