/*
 * Linux glue: process start, for local testing only. Priorities are left
 * out: local mode runs unprivileged (SCHED_FIFO needs CAP_SYS_NICE on Linux)
 * and tests the logic, not the timing. node/qnx/spawn.c sets them. Like the
 * QNX glue, it starts children with a core file limit of 0, so a child that
 * crashes ends at once instead of after its core is written.
 */
#include <spawn.h>
#include <sys/resource.h>

#include "ipc.h"

extern char **environ;

int fo_sched_self(int prio)
{
    (void)prio;
    return 0;
}

pid_t fo_spawn(const char *path, char *const argv[], int prio)
{
    struct rlimit saved, none;
    int have = getrlimit(RLIMIT_CORE, &saved) == 0;
    pid_t pid;

    (void)prio;
    /* The child inherits the limit; restore the caller's own afterwards. */
    if (have) {
        none.rlim_cur = 0;
        none.rlim_max = saved.rlim_max;
        (void)setrlimit(RLIMIT_CORE, &none);
    }
    int r = posix_spawn(&pid, path, NULL, NULL, argv, environ);
    if (have)
        (void)setrlimit(RLIMIT_CORE, &saved);
    return r == 0 ? pid : -1;
}
