#include "health.h"

#include <string.h>

#include "protocol.h"

static uint32_t max_restarts(const fo_health_t *h)
{
    return h->t.max_restarts < FO_RESTART_HISTORY_MAX ? h->t.max_restarts
                                                      : FO_RESTART_HISTORY_MAX;
}

static void start(fo_proc_t *p, uint64_t now_ns)
{
    p->state = FO_PS_STARTING;
    p->started_ns = now_ns;
    p->budget_from_ns = now_ns;
    p->last_seen_ns = now_ns;
}

static void update_level(fo_health_t *h, fo_events_t *out)
{
    uint8_t level = FO_HEALTH_OK;

    for (int i = 0; i < FO_PROC_COUNT; i++) {
        if (h->p[i].state == FO_PS_GIVEN_UP)
            level = FO_HEALTH_YIELD;
        else if (h->p[i].state == FO_PS_STARTING && level == FO_HEALTH_OK)
            level = FO_HEALTH_DEGRADED;
    }
    if (h->level == FO_HEALTH_YIELD)
        level = FO_HEALTH_YIELD; /* latched until reset */
    if (level != h->level) {
        fo_events_push(out, FO_EV_HEALTH_CHANGE, h->level, level, 0);
        h->level = level;
    }
}

/* Drop restarts older than the window, keeping the history compact. */
static void prune(fo_health_t *h, fo_proc_t *p, uint64_t now_ns)
{
    uint64_t window = fo_ms_to_ns(h->t.restart_window_ms);
    uint32_t kept = 0;

    for (uint32_t i = 0; i < p->n_restarts; i++)
        if (fo_since(now_ns, p->restarts_ns[i]) <= window)
            p->restarts_ns[kept++] = p->restarts_ns[i];
    p->n_restarts = kept;
}

static void fail(fo_health_t *h, fo_proc_id proc, fo_restart_reason reason, uint64_t now_ns,
                 fo_events_t *out)
{
    fo_proc_t *p = &h->p[proc];

    prune(h, p, now_ns);
    if (p->n_restarts >= max_restarts(h)) {
        p->state = FO_PS_GIVEN_UP;
        fo_events_push(out, FO_EV_YIELD_REQUESTED, proc, 0, 0);
        return;
    }
    p->restarts_ns[p->n_restarts++] = now_ns;
    fo_events_push(out, FO_EV_PROCESS_RESTART, proc, (int32_t)p->n_restarts, reason);
    start(p, now_ns);
}

void fo_health_init(fo_health_t *h, const fo_timing_t *t, uint64_t now_ns)
{
    memset(h, 0, sizeof *h);
    h->t = *t;
    h->level = FO_HEALTH_DEGRADED;
    h->last_tick_ns = now_ns;
    for (int i = 0; i < FO_PROC_COUNT; i++)
        start(&h->p[i], now_ns);
}

void fo_health_checkin(fo_health_t *h, fo_proc_id proc, uint32_t cycle, uint32_t elapsed_ms,
                       uint64_t now_ns, fo_events_t *out)
{
    fo_proc_t *p = &h->p[proc];

    if (p->state == FO_PS_GIVEN_UP)
        return;
    if (p->state == FO_PS_STARTING) {
        p->state = FO_PS_RUNNING;
        fo_events_push(out, FO_EV_PROCESS_STARTED, proc,
                       (int32_t)(fo_since(now_ns, p->started_ns) / FO_NS_PER_MS), 0);
    }
    p->last_seen_ns = now_ns;
    if (proc == FO_PROC_CONTROL && elapsed_ms > h->t.control_deadline_ms)
        fo_events_push(out, FO_EV_DEADLINE_MISSED, proc, (int32_t)cycle,
                       (int32_t)(elapsed_ms - h->t.control_deadline_ms));
    update_level(h, out);
}

void fo_health_exited(fo_health_t *h, fo_proc_id proc, uint64_t now_ns, fo_events_t *out)
{
    if (h->p[proc].state != FO_PS_GIVEN_UP)
        fail(h, proc, FO_RESTART_EXIT, now_ns, out);
    update_level(h, out);
}

void fo_health_tick(fo_health_t *h, uint64_t now_ns, fo_events_t *out)
{
    uint64_t hang = fo_ms_to_ns(h->t.hang_cycles * h->t.cycle_ms);
    uint64_t budget = fo_ms_to_ns(h->t.restart_budget_ms);

    /*
     * If health itself ran late (the whole node was frozen and resumed, or
     * the host stalled), every process looks silent. That is not a process
     * failure: give everyone a fresh start instead of restarting them all.
     * A process still starting gets a fresh restart budget, but started_ns
     * stays put, so its ms_to_checkin shows the stall instead of hiding it.
     */
    if (fo_since(now_ns, h->last_tick_ns) > 2 * fo_ms_to_ns(h->t.cycle_ms)) {
        for (int i = 0; i < FO_PROC_COUNT; i++) {
            h->p[i].last_seen_ns = now_ns;
            if (h->p[i].state == FO_PS_STARTING)
                h->p[i].budget_from_ns = now_ns;
        }
        h->last_tick_ns = now_ns;
        return;
    }
    h->last_tick_ns = now_ns;

    for (int i = 0; i < FO_PROC_COUNT; i++) {
        fo_proc_t *p = &h->p[i];
        if (p->state == FO_PS_RUNNING && fo_since(now_ns, p->last_seen_ns) >= hang)
            fail(h, (fo_proc_id)i, FO_RESTART_HANG, now_ns, out);
        else if (p->state == FO_PS_STARTING && fo_since(now_ns, p->budget_from_ns) > budget)
            fail(h, (fo_proc_id)i, FO_RESTART_BUDGET, now_ns, out);
    }
    update_level(h, out);
}

void fo_health_reset(fo_health_t *h, uint64_t now_ns, fo_events_t *out)
{
    for (int i = 0; i < FO_PROC_COUNT; i++) {
        h->p[i].n_restarts = 0;
        start(&h->p[i], now_ns);
    }
    uint8_t before = h->level;
    h->level = FO_HEALTH_DEGRADED;
    h->last_tick_ns = now_ns;
    if (before != h->level)
        fo_events_push(out, FO_EV_HEALTH_CHANGE, before, h->level, 0);
}

const char *fo_proc_name(int32_t proc)
{
    switch (proc) {
    case FO_PROC_CONTROL:    return "control";
    case FO_PROC_REDUNDANCY: return "redundancy";
    case FO_PROC_IOGW:       return "iogw";
    }
    return "unknown";
}
