/*
 * Node configuration. The timing parameters are the table in
 * docs/02-architecture.md ("Timing parameters"); every one is a config
 * value, never a literal in the logic. The node config file parser
 * (addresses, node id, overrides) is added with the processes.
 */
#ifndef HOVER_CONFIG_H
#define HOVER_CONFIG_H

#include <stdint.h>

typedef struct {
    uint32_t cycle_ms;
    uint32_t control_deadline_ms;
    uint32_t hang_cycles;
    uint32_t restart_budget_ms;
    uint32_t max_restarts;
    uint32_t restart_window_ms;
    uint32_t health_fresh_ms;
    uint32_t takeover_misses;
    uint32_t witness_quiet_ms;
    uint32_t boot_listen_ms;
    uint32_t plant_hold_ms;
} fo_timing_t;

/* Fills t with the defaults from docs/02. */
void fo_timing_defaults(fo_timing_t *t);

#define FO_NS_PER_MS UINT64_C(1000000)

/* Time from then_ns to now_ns, or 0 if then_ns is later. Stamps taken by
 * different calls (or processes) can arrive out of order by a few
 * microseconds; plain unsigned subtraction would then wrap to ~584 years. */
static inline uint64_t fo_since(uint64_t now_ns, uint64_t then_ns)
{
    return now_ns > then_ns ? now_ns - then_ns : 0;
}

static inline uint64_t fo_ms_to_ns(uint32_t ms)
{
    return (uint64_t)ms * FO_NS_PER_MS;
}

#endif
