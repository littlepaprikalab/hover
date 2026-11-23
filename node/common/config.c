#include "config.h"

void fo_timing_defaults(fo_timing_t *t)
{
    t->cycle_ms = 20;
    t->control_deadline_ms = 15;
    t->hang_cycles = 3;
    t->restart_budget_ms = 150;
    t->max_restarts = 2;
    t->restart_window_ms = 2000;
    t->health_fresh_ms = 40;
    t->takeover_misses = 3;
    t->witness_quiet_ms = 40;
    t->boot_listen_ms = 200;
    t->plant_hold_ms = 25;
}
