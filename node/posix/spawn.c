/*
 * Linux glue: process start, for local testing only. Priorities are left
 * out: local mode runs unprivileged (SCHED_FIFO needs CAP_SYS_NICE on Linux)
 * and tests the logic, not the timing. node/qnx/spawn.c sets them.
 */
#include <spawn.h>

#include "ipc.h"

extern char **environ;

int fo_sched_self(int prio)
{
    (void)prio;
    return 0;
}

pid_t fo_spawn(const char *path, char *const argv[], int prio)
{
    pid_t pid;

    (void)prio;
    return posix_spawn(&pid, path, NULL, NULL, argv, environ) == 0 ? pid : -1;
}
