/* Recovery ladder (docs/02): start-up, deadlines, hang, exit, crash loop, budget, window. */
#include "health.h"
#include "protocol.h"
#include "test.h"

#define MS(x) ((uint64_t)(x) * FO_NS_PER_MS)

static fo_timing_t T;
static fo_events_t ev;

static fo_health_t started(void)
{
    fo_health_t h;
    fo_health_init(&h, &T, 0);
    fo_events_clear(&ev);
    for (int p = 0; p < FO_PROC_COUNT; p++)
        fo_health_checkin(&h, (fo_proc_id)p, 0, 1, MS(5), &ev);
    return h;
}

/* Every process checks in each cycle from `from` up to `to`, except `silent`. */
static void run(fo_health_t *h, int from, int to, int silent)
{
    for (int t = from; t <= to; t += 20) {
        for (int p = 0; p < FO_PROC_COUNT; p++)
            if (p != silent)
                fo_health_checkin(h, (fo_proc_id)p, (uint32_t)t / 20, 1, MS(t), &ev);
        fo_health_tick(h, MS(t), &ev);
    }
}

static void test_start_up(void)
{
    fo_health_t h;

    fo_health_init(&h, &T, 0);
    CHECK_EQ_LL(h.level, FO_HEALTH_DEGRADED);
    fo_events_clear(&ev);
    for (int p = 0; p < FO_PROC_COUNT; p++)
        fo_health_checkin(&h, (fo_proc_id)p, 0, 1, MS(5), &ev);
    CHECK_EQ_LL(ev.ev[0].kind, FO_EV_PROCESS_STARTED);
    CHECK_EQ_LL(ev.ev[0].b, 5);
    CHECK(fo_events_find(&ev, FO_EV_HEALTH_CHANGE) >= 0);
    CHECK_EQ_LL(h.level, FO_HEALTH_OK);
}

static void test_steady_running_is_quiet(void)
{
    fo_health_t h = started();

    fo_events_clear(&ev);
    run(&h, 20, 2000, -1);
    CHECK_EQ_LL(ev.n, 0);
    CHECK_EQ_LL(h.level, FO_HEALTH_OK);
}

static void test_late_checkin_is_level_0(void)
{
    fo_health_t h = started();

    fo_events_clear(&ev);
    fo_health_checkin(&h, FO_PROC_CONTROL, 42, 31, MS(40), &ev);
    CHECK_EQ_LL(ev.n, 1);
    CHECK_EQ_LL(ev.ev[0].kind, FO_EV_DEADLINE_MISSED);
    CHECK_EQ_LL(ev.ev[0].b, 42);
    CHECK_EQ_LL(ev.ev[0].c, 16);
    CHECK_EQ_LL(h.level, FO_HEALTH_OK);
}

static void test_hang_is_level_1_restart(void)
{
    fo_health_t h = started();

    run(&h, 20, 100, -1);
    fo_events_clear(&ev);
    run(&h, 120, 160, FO_PROC_CONTROL); /* last control check-in at 100 ms */
    int i = fo_events_find(&ev, FO_EV_PROCESS_RESTART);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].a, FO_PROC_CONTROL);
    CHECK_EQ_LL(ev.ev[i].b, 1);
    CHECK_EQ_LL(ev.ev[i].c, FO_RESTART_HANG);
    CHECK_EQ_LL(h.level, FO_HEALTH_DEGRADED);

    fo_events_clear(&ev);
    fo_health_checkin(&h, FO_PROC_CONTROL, 10, 1, MS(200), &ev);
    i = fo_events_find(&ev, FO_EV_PROCESS_STARTED);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].b, 40);
    CHECK_EQ_LL(h.level, FO_HEALTH_OK);
}

static void test_exit_restarts_immediately(void)
{
    fo_health_t h = started();

    fo_events_clear(&ev);
    fo_health_exited(&h, FO_PROC_IOGW, MS(50), &ev);
    CHECK_EQ_LL(ev.ev[0].kind, FO_EV_PROCESS_RESTART);
    CHECK_EQ_LL(ev.ev[0].a, FO_PROC_IOGW);
    CHECK_EQ_LL(ev.ev[0].c, FO_RESTART_EXIT);
}

/* Time stamps taken by different calls can be out of order by a little: an
 * exit stamped just after the tick's own time must not look like an expired
 * restart budget (unsigned wrap-around), nor wipe the restart history. */
static void test_out_of_order_stamps_restart_once(void)
{
    fo_health_t h = started();
    run(&h, 20, 100, -1);

    fo_events_clear(&ev);
    fo_health_exited(&h, FO_PROC_CONTROL, MS(121), &ev); /* stamped after... */
    fo_health_tick(&h, MS(120), &ev);                    /* ...the tick's time */
    int restarts = 0;
    for (int i = 0; i < ev.n; i++)
        if (ev.ev[i].kind == FO_EV_PROCESS_RESTART)
            restarts++;
    CHECK_EQ_LL(restarts, 1);
    CHECK_EQ_LL(h.p[FO_PROC_CONTROL].n_restarts, 1);
}

static void test_crash_loop_is_level_2_yield(void)
{
    fo_health_t h = started();

    fo_events_clear(&ev);
    fo_health_exited(&h, FO_PROC_CONTROL, MS(100), &ev);
    fo_health_exited(&h, FO_PROC_CONTROL, MS(110), &ev);
    fo_health_exited(&h, FO_PROC_CONTROL, MS(120), &ev);
    int restarts = 0, last_attempt = 0;
    for (int k = 0; k < ev.n; k++)
        if (ev.ev[k].kind == FO_EV_PROCESS_RESTART) {
            restarts++;
            last_attempt = ev.ev[k].b;
        }
    CHECK_EQ_LL(restarts, 2);
    CHECK_EQ_LL(last_attempt, 2);
    int i = fo_events_find(&ev, FO_EV_YIELD_REQUESTED);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].a, FO_PROC_CONTROL);
    CHECK_EQ_LL(h.level, FO_HEALTH_YIELD);

    /* Given up: no more restarts, check-ins ignored, YIELD latched. */
    fo_events_clear(&ev);
    fo_health_exited(&h, FO_PROC_CONTROL, MS(130), &ev);
    fo_health_checkin(&h, FO_PROC_CONTROL, 9, 1, MS(140), &ev);
    run(&h, 160, 1000, FO_PROC_CONTROL);
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_PROCESS_RESTART), -1);
    CHECK_EQ_LL(h.level, FO_HEALTH_YIELD);
}

static void test_restart_budget(void)
{
    fo_health_t h = started();

    run(&h, 20, 100, -1);
    fo_events_clear(&ev);
    fo_health_exited(&h, FO_PROC_CONTROL, MS(100), &ev);
    fo_events_clear(&ev);
    run(&h, 120, 260, FO_PROC_CONTROL); /* never checks in after the restart */
    int i = fo_events_find(&ev, FO_EV_PROCESS_RESTART);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].c, FO_RESTART_BUDGET);
    CHECK_EQ_LL(ev.ev[i].b, 2);
}

static void test_restarts_outside_the_window_do_not_add_up(void)
{
    fo_health_t h = started();

    fo_events_clear(&ev);
    for (int k = 1; k <= 5; k++) {
        fo_health_exited(&h, FO_PROC_CONTROL, MS(k * 2100), &ev);
        fo_health_checkin(&h, FO_PROC_CONTROL, 0, 1, MS(k * 2100 + 10), &ev);
    }
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_YIELD_REQUESTED), -1);
    CHECK_EQ_LL(h.level, FO_HEALTH_OK);
}

static void test_a_frozen_node_is_not_a_hang(void)
{
    fo_health_t h = started();

    run(&h, 20, 100, -1);
    fo_events_clear(&ev);
    fo_health_tick(&h, MS(5100), &ev); /* the whole node was frozen for 5 s */
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_PROCESS_RESTART), -1);
    run(&h, 5120, 5300, -1);
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_PROCESS_RESTART), -1);

    /* A real hang after the resume is still caught. */
    run(&h, 5320, 5400, FO_PROC_CONTROL);
    CHECK(fo_events_find(&ev, FO_EV_PROCESS_RESTART) >= 0);
}

/* A restart in flight when health runs late: the stall restarts the budget,
 * not the clock that ms_to_checkin reports. */
static void test_a_late_tick_during_a_restart(void)
{
    fo_health_t h = started();

    run(&h, 20, 100, -1);
    fo_events_clear(&ev);
    fo_health_exited(&h, FO_PROC_CONTROL, MS(105), &ev); /* restart decided at 105 */
    fo_health_t again = h;
    fo_health_tick(&h, MS(300), &ev); /* health ran 180 ms late */
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_PROCESS_RESTART), 0); /* only the exit's */
    fo_events_clear(&ev);
    run(&h, 320, 320, FO_PROC_CONTROL);
    fo_health_checkin(&h, FO_PROC_CONTROL, 16, 1, MS(330), &ev);
    int i = fo_events_find(&ev, FO_EV_PROCESS_STARTED);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].b, 225); /* from the restart at 105, stall included */
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_PROCESS_RESTART), -1);

    /* The budget still holds, from the late tick: no check-in by 300 + 150 ms. */
    h = again;
    fo_health_tick(&h, MS(300), &ev);
    fo_events_clear(&ev);
    run(&h, 320, 440, FO_PROC_CONTROL);
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_PROCESS_RESTART), -1);
    run(&h, 460, 460, FO_PROC_CONTROL);
    i = fo_events_find(&ev, FO_EV_PROCESS_RESTART);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].a, FO_PROC_CONTROL);
    CHECK_EQ_LL(ev.ev[i].c, FO_RESTART_BUDGET);
}

static void test_reset_after_yield(void)
{
    fo_health_t h = started();

    fo_events_clear(&ev);
    for (int k = 0; k < 3; k++)
        fo_health_exited(&h, FO_PROC_CONTROL, MS(100 + k), &ev);
    CHECK_EQ_LL(h.level, FO_HEALTH_YIELD);
    fo_events_clear(&ev);
    fo_health_reset(&h, MS(500), &ev);
    CHECK_EQ_LL(h.level, FO_HEALTH_DEGRADED);
    for (int p = 0; p < FO_PROC_COUNT; p++)
        fo_health_checkin(&h, (fo_proc_id)p, 0, 1, MS(510), &ev);
    CHECK_EQ_LL(h.level, FO_HEALTH_OK);
    fo_health_exited(&h, FO_PROC_CONTROL, MS(600), &ev);
    int i = fo_events_find(&ev, FO_EV_PROCESS_RESTART);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].b, 1); /* restart history was cleared */
}

int main(void)
{
    fo_timing_defaults(&T);
    test_start_up();
    test_steady_running_is_quiet();
    test_late_checkin_is_level_0();
    test_hang_is_level_1_restart();
    test_exit_restarts_immediately();
    test_out_of_order_stamps_restart_once();
    test_crash_loop_is_level_2_yield();
    test_restart_budget();
    test_restarts_outside_the_window_do_not_add_up();
    test_a_frozen_node_is_not_a_hang();
    test_a_late_tick_during_a_restart();
    test_reset_after_yield();
    return TEST_RESULT();
}
