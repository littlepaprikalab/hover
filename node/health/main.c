/*
 * health: the parent of every other node process. Spawns them, watches
 * their check-ins, runs the recovery ladder (logic/health.c) and reports
 * the node's health to redundancy every cycle.
 *
 *   usage: health <node.conf>
 */
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

#include "emit.h"
#include "health.h"
#include "ipc.h"
#include "nodecfg.h"
#include "util.h"

static fo_nodecfg_t cfg;
static const char *cfg_path;
static char bin_dir[256];
static pid_t pid_of[FO_PROC_COUNT];
static pid_t faultd_pid = -1;
static fo_emit_t em;

static const char *const proc_bin[FO_PROC_COUNT] = {"control", "redundancy", "iogw"};

static pid_t spawn(const char *name, int rejoin)
{
    char path[320];
    char *argv[4] = {(char *)name, (char *)cfg_path, rejoin ? "--rejoin" : NULL, NULL};

    snprintf(path, sizeof path, "%s/%s", bin_dir, name);
    pid_t pid = fo_spawn(path, argv, fo_nodecfg_prio(&cfg, name));
    if (pid < 0) {
        char f[96];
        snprintf(f, sizeof f, "\"process\":\"%s\"", name);
        fo_emit(&em, "spawn_failed", f);
    }
    return pid;
}

/* Kill if running (and reap, so the exit is not mistaken for a crash). */
static void stop(fo_proc_id p)
{
    if (pid_of[p] > 0) {
        kill(pid_of[p], SIGKILL);
        waitpid(pid_of[p], NULL, 0);
        pid_of[p] = -1;
    }
}

/* Redundancy restarted after first boot rejoins as standby (docs/02). */
static void restart(fo_proc_id p, int rejoin, fo_health_t *h, fo_events_t *ev)
{
    stop(p);
    pid_of[p] = spawn(proc_bin[p], p == FO_PROC_REDUNDANCY && rejoin);
    if (pid_of[p] < 0)
        fo_health_exited(h, p, fo_now_ns(), ev);
}

static void act(fo_health_t *h, fo_events_t *ev)
{
    /* Acting can add events (a failed spawn), so walk by index. */
    for (int i = 0; i < ev->n; i++) {
        const fo_event_t *e = &ev->ev[i];
        if (e->kind == FO_EV_PROCESS_RESTART)
            restart((fo_proc_id)e->a, 1, h, ev);
        else if (e->kind == FO_EV_YIELD_REQUESTED)
            stop((fo_proc_id)e->a);
    }
    fo_emit_events(&em, ev);
}

static void reap(fo_health_t *h, uint64_t now, fo_events_t *ev)
{
    pid_t pid;

    while ((pid = fo_reap()) > 0) {
        if (pid == faultd_pid) {
            faultd_pid = spawn("faultd", 0);
            continue;
        }
        for (int p = 0; p < FO_PROC_COUNT; p++)
            if (pid_of[p] == pid) {
                pid_of[p] = -1;
                fo_health_exited(h, (fo_proc_id)p, now, ev);
            }
    }
}

static void reset_all(fo_health_t *h, fo_events_t *ev, int soft)
{
    fo_health_reset(h, fo_now_ns(), ev);
    restart(FO_PROC_CONTROL, 1, h, ev);
    restart(FO_PROC_REDUNDANCY, !soft, h, ev);
    if (soft)
        restart(FO_PROC_IOGW, 0, h, ev);
}

int main(int argc, char **argv)
{
    char err[256];
    fo_health_t h;
    fo_events_t ev;
    fo_input_t in;
    fo_conn_t *red = NULL;

    if (argc < 2) {
        fprintf(stderr, "usage: health <node.conf>\n");
        return 2;
    }
    cfg_path = argv[1];
    if (fo_nodecfg_load(cfg_path, &cfg, err, sizeof err) != 0) {
        fprintf(stderr, "health: %s\n", err);
        return 2;
    }
    if (cfg.bin_dir[0]) {
        snprintf(bin_dir, sizeof bin_dir, "%s", cfg.bin_dir);
    } else {
        const char *slash = strrchr(argv[0], '/');
        snprintf(bin_dir, sizeof bin_dir, "%.*s", slash ? (int)(slash - argv[0]) : 1,
                 slash ? argv[0] : ".");
    }
    fo_emit_init(&em, &cfg, "health");

    /* Highest of the node's processes (docs/02), before the loop's pulses are
     * set up: they carry this priority. On failure, run on and say so. */
    int r = fo_sched_self(cfg.prio.health);
    if (r != 0)
        fprintf(stderr, "health: cannot run at priority %d: %s\n", cfg.prio.health, strerror(r));

    fo_loop_t *loop = fo_loop_open(cfg.node_id, "health");
    if (!loop || fo_loop_add_timer(loop, cfg.timing.cycle_ms, FO_CODE_TICK) != 0)
        return 1;

    /* A crash-loop flag outlives restarts by design (docs/03), but not the node software: one
     * left behind by an interrupted run would kill that process at every start, and a node
     * without redundancy sends no heartbeats, so nothing could reset it. */
    for (int p = 0; p < FO_PROC_COUNT; p++) {
        char flag[320];
        fo_crashloop_path(&cfg, proc_bin[p], flag, sizeof flag);
        unlink(flag);
    }

    fo_health_init(&h, &cfg.timing, fo_now_ns());
    for (int p = 0; p < FO_PROC_COUNT; p++)
        pid_of[p] = spawn(proc_bin[p], 0);
    faultd_pid = spawn("faultd", 0);

    for (;;) {
        if (fo_loop_wait(loop, &in) != 0 || in.kind != FO_IN_PULSE)
            continue;
        fo_events_clear(&ev);
        uint64_t now = fo_now_ns();
        switch (in.code) {
        case FO_CODE_TICK:
            reap(&h, now, &ev);
            fo_health_tick(&h, now, &ev);
            if (fo_conn_get(&red, cfg.node_id, "redundancy") &&
                fo_conn_pulse(red, FO_CODE_HEALTH, h.level) != 0)
                fo_conn_drop(&red);
            break;
        case FO_CODE_CHECKIN:
            fo_health_checkin(&h, FO_PROC_CONTROL, fo_checkin_cycle(in.value),
                              fo_checkin_elapsed_ms(in.value), now, &ev);
            break;
        case FO_CODE_ALIVE:
            if (in.value > FO_PROC_CONTROL && in.value < FO_PROC_COUNT)
                fo_health_checkin(&h, (fo_proc_id)in.value, 0, 0, now, &ev);
            break;
        case FO_CODE_RECOVER:
            reset_all(&h, &ev, 0);
            break;
        case FO_CODE_SOFT_RESET:
            reset_all(&h, &ev, 1);
            break;
        }
        act(&h, &ev);
    }
}
