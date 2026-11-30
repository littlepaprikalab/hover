/*
 * The recovery ladder (docs/02, "Recovery ladder"), run by the health
 * process. Pure logic: the glue feeds it check-ins, exits and ticks with
 * monotonic times, and acts on the events it returns:
 *
 *   PROCESS_RESTART  kill and respawn process a
 *   YIELD_REQUESTED  stop process a for good; the node hands over (level 2)
 *
 * Level 0 (a late check-in) and level 1 (restart) keep the node in command.
 * Level 3 (node silent) is the peer's job, not this module's.
 *
 * Health level reported to redundancy every cycle: OK, DEGRADED while any
 * process is starting or restarting, YIELD once a process has been given up
 * (latched until fo_health_reset).
 */
#ifndef HOVER_HEALTH_H
#define HOVER_HEALTH_H

#include <stdint.h>

#include "config.h"
#include "events.h"

typedef enum {
    FO_PROC_CONTROL = 0,
    FO_PROC_REDUNDANCY,
    FO_PROC_IOGW,
    FO_PROC_COUNT,
} fo_proc_id;

typedef enum {
    FO_PS_STARTING, /* spawned or respawned, waiting for its first check-in */
    FO_PS_RUNNING,
    FO_PS_GIVEN_UP,
} fo_proc_state;

#define FO_RESTART_HISTORY_MAX 16

typedef struct {
    fo_proc_state state;
    uint64_t last_seen_ns;
    uint64_t started_ns;     /* the (re)start: process_started.ms_to_checkin counts from here */
    uint64_t budget_from_ns; /* restart_budget_ms counts from here; a late tick moves it */
    uint64_t restarts_ns[FO_RESTART_HISTORY_MAX]; /* restarts inside the window */
    uint32_t n_restarts;
} fo_proc_t;

typedef struct {
    fo_timing_t t;
    fo_proc_t p[FO_PROC_COUNT];
    uint8_t level; /* FO_HEALTH_OK, FO_HEALTH_DEGRADED or FO_HEALTH_YIELD */
    uint64_t last_tick_ns;
} fo_health_t;

/* All processes start in STARTING at now_ns (health spawns them). */
void fo_health_init(fo_health_t *h, const fo_timing_t *t, uint64_t now_ns);

/* A CHECKIN or ALIVE pulse. elapsed_ms is how long the cycle's work took
 * (control only; 0 for ALIVE). */
void fo_health_checkin(fo_health_t *h, fo_proc_id proc, uint32_t cycle, uint32_t elapsed_ms,
                       uint64_t now_ns, fo_events_t *out);

/* The process exited (or could not be spawned). */
void fo_health_exited(fo_health_t *h, fo_proc_id proc, uint64_t now_ns, fo_events_t *out);

/* Called every cycle from health's own timer. */
void fo_health_tick(fo_health_t *h, uint64_t now_ns, fo_events_t *out);

/* Recover or soft reset: every process back to STARTING, YIELD cleared. */
void fo_health_reset(fo_health_t *h, uint64_t now_ns, fo_events_t *out);

const char *fo_proc_name(int32_t proc);

#endif
