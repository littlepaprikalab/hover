/*
 * Roles and epochs (docs/02): boot, detected and planned takeover, the
 * plant-witness rule on a cut link, yield, stand-down of a stale primary,
 * the no_standby warning, the health-gated watchdog, recover.
 */
#include "protocol.h"
#include "redundancy.h"
#include "test.h"

#define MS(x) ((uint64_t)(x) * FO_NS_PER_MS)
#define NONE 255
#define A FO_SENDER_NODE_A
#define B FO_SENDER_NODE_B

static fo_timing_t T;
static fo_events_t ev;
static fo_red_out_t out;
static int now_ms;

/* What arrives during one cycle. NONE leaves that input out. */
typedef struct {
    uint8_t health;
    uint8_t peer_role;
    uint32_t peer_epoch;
    uint8_t plant_owner; /* NONE: no sensor packet this cycle */
    uint32_t plant_epoch;
    uint32_t plant_age;
} cycle_in_t;

static void cycle(fo_red_t *r, cycle_in_t in)
{
    now_ms += 20;
    uint64_t now = MS(now_ms);
    if (in.health != NONE)
        fo_red_on_health(r, in.health, now);
    if (in.peer_role != NONE)
        fo_red_on_peer_heartbeat(r, in.peer_role, in.peer_epoch, now);
    if (in.plant_owner != NONE)
        fo_red_on_plant(r, in.plant_epoch, in.plant_owner, in.plant_age, now);
    fo_red_tick(r, now, &ev, &out);
}

static void cycles(fo_red_t *r, int n, cycle_in_t in)
{
    for (int i = 0; i < n; i++)
        cycle(r, in);
}

static const cycle_in_t FRESH_PLANT_ALONE = {FO_HEALTH_OK, NONE, 0, FO_SENDER_RIG, 0,
                                             FO_NO_ACCEPT_YET};

/* Node A boots as initial primary at epoch 1, with no peer. */
static fo_red_t primary_a(void)
{
    fo_red_t r;
    now_ms = 0;
    fo_red_init(&r, &T, A, 1, 0);
    fo_events_clear(&ev);
    cycles(&r, 10, FRESH_PLANT_ALONE);
    return r;
}

/* Node B on standby behind A (primary, epoch 1, commanding). */
static fo_red_t standby_b(void)
{
    fo_red_t r;
    now_ms = 0;
    fo_red_init(&r, &T, B, 0, 0);
    cycles(&r, 12, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_PRIMARY, 1, A, 1, 5});
    fo_events_clear(&ev);
    return r;
}

static void test_initial_primary_boots_to_primary_epoch_1(void)
{
    fo_red_t r;
    now_ms = 0;
    fo_red_init(&r, &T, A, 1, 0);
    cycles(&r, 5, FRESH_PLANT_ALONE); /* 100 ms: still listening */
    CHECK_EQ_LL(out.role, FO_ROLE_BOOT);
    CHECK(!out.send_heartbeat && !out.output_enabled);
    cycles(&r, 5, FRESH_PLANT_ALONE); /* 200 ms */
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
    CHECK_EQ_LL(out.epoch, 1);
    CHECK(out.send_heartbeat && out.output_enabled);
    CHECK(out.flags & FO_HB_OUTPUT_ENABLED);
}

static void test_other_boots_go_to_standby(void)
{
    fo_red_t r;

    now_ms = 0; /* not the initial primary */
    fo_red_init(&r, &T, B, 0, 0);
    cycles(&r, 10, FRESH_PLANT_ALONE);
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
    CHECK(out.send_heartbeat && !out.output_enabled);

    now_ms = 0; /* initial primary, but the peer is already there */
    fo_red_init(&r, &T, A, 1, 0);
    cycles(&r, 10, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_PRIMARY, 2, B, 2, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);

    now_ms = 0; /* initial primary, and the peer is up as standby: still primary */
    fo_red_init(&r, &T, A, 1, 0);
    cycles(&r, 10, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_STANDBY, 0, FO_SENDER_RIG, 0,
                                FO_NO_ACCEPT_YET});
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
    CHECK_EQ_LL(out.epoch, 1);

    now_ms = 0; /* initial primary, but the plant already has an owner */
    fo_red_init(&r, &T, A, 1, 0);
    cycles(&r, 10, (cycle_in_t){FO_HEALTH_OK, NONE, 0, B, 2, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
}

/* At a cold boot the plant has never been commanded. A standby that hears
 * nobody must not read that as a dead primary and race the initial one. */
static void test_standby_never_takes_an_uncommanded_plant(void)
{
    fo_red_t r;
    now_ms = 0;
    fo_red_init(&r, &T, B, 0, 0);
    fo_events_clear(&ev);
    cycles(&r, 50, FRESH_PLANT_ALONE);
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
    CHECK(!out.output_enabled);
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_TAKEOVER), -1);
    CHECK(!(out.flags & FO_HB_PEER_LINK_LOST));

    /* Once the plant has been flown and has gone quiet, the rule applies again. */
    cycles(&r, 3, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 100});
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
    CHECK_EQ_LL(out.epoch, 2);
}

static void test_detected_takeover_when_peer_and_plant_go_quiet(void)
{
    fo_red_t r = standby_b();
    /* A freezes: no heartbeats, and the plant's last accepted command ages. */
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 20});
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 40});
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 60});
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
    CHECK_EQ_LL(out.epoch, 2);
    CHECK(out.output_enabled);
    int i = fo_events_find(&ev, FO_EV_TAKEOVER);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].a, 2);
    CHECK_EQ_LL(ev.ev[i].b, FO_TAKEOVER_DETECTED);
    CHECK_EQ_LL(ev.ev[i].c, 3);
    int misses = 0;
    for (int k = 0; k < ev.n; k++)
        misses += ev.ev[k].kind == FO_EV_PEER_MISS;
    CHECK_EQ_LL(misses, 3);
}

/*
 * Found in Linux local mode (Nov 23): the rig stalled for about 50 ms during a
 * link cut, so no sensor packet arrived. The witness used to add the time since
 * the last packet to the age that packet reported (14 ms + 40 ms > 40 ms) and
 * B took over from a primary that was still commanding. Silence from the plant
 * says nothing about the primary: only the age the plant reports counts.
 */
static void test_silent_plant_on_a_cut_link_is_not_a_quiet_primary(void)
{
    fo_red_t r = standby_b();
    cycles(&r, 5, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 14}); /* link cut */
    CHECK(out.flags & FO_HB_PEER_LINK_LOST);
    cycles(&r, 2, (cycle_in_t){FO_HEALTH_OK, NONE, 0, NONE, 0, 0}); /* plant silent 40 ms */
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_TAKEOVER), -1);
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 14}); /* plant back: A still commanding */
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_TAKEOVER), -1);
}

static void test_cut_link_does_not_cause_a_takeover(void)
{
    fo_red_t r = standby_b();
    /* No heartbeats from A, but the plant keeps accepting A's commands. */
    cycles(&r, 10, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
    CHECK_EQ_LL(fo_events_find(&ev, FO_EV_TAKEOVER), -1);
    CHECK(out.flags & FO_HB_PEER_LINK_LOST);
    int i = fo_events_find(&ev, FO_EV_PEER_LINK_LOST);
    CHECK(i >= 0 && ev.ev[i].a == 1);

    fo_events_clear(&ev); /* link restored */
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_PRIMARY, 1, A, 1, 5});
    CHECK(!(out.flags & FO_HB_PEER_LINK_LOST));
    i = fo_events_find(&ev, FO_EV_PEER_LINK_LOST);
    CHECK(i >= 0 && ev.ev[i].a == 0);
}

static void test_planned_takeover_is_immediate(void)
{
    fo_red_t r = standby_b();
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_YIELDING, 1, A, 1, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
    CHECK_EQ_LL(out.epoch, 2);
    int i = fo_events_find(&ev, FO_EV_TAKEOVER);
    CHECK(i >= 0 && ev.ev[i].b == FO_TAKEOVER_PLANNED);
}

static void test_unhealthy_standby_does_not_take_over(void)
{
    fo_red_t r = standby_b();
    cycle(&r, (cycle_in_t){FO_HEALTH_DEGRADED, FO_ROLE_YIELDING, 1, A, 1, 5});
    cycles(&r, 5, (cycle_in_t){FO_HEALTH_DEGRADED, NONE, 0, A, 1, 500});
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
}

static void test_takeover_epoch_is_one_above_the_highest_seen(void)
{
    fo_red_t r = standby_b();
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 5, 20});
    cycles(&r, 2, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 5, 60});
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
    CHECK_EQ_LL(out.epoch, 6);
}

static void test_yield_then_halt(void)
{
    fo_red_t r = primary_a();
    cycle(&r, (cycle_in_t){FO_HEALTH_YIELD, FO_ROLE_STANDBY, 0, A, 1, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_YIELDING);
    CHECK(out.output_enabled); /* keeps commanding until handover is confirmed */
    cycle(&r, (cycle_in_t){FO_HEALTH_YIELD, FO_ROLE_PRIMARY, 2, B, 2, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_HALTED);
    CHECK(!out.output_enabled);
    CHECK(out.send_heartbeat); /* alive, but not eligible */
}

static void test_stale_primary_stands_down_on_plant_reject(void)
{
    fo_red_t r = primary_a();
    fo_events_clear(&ev);
    fo_red_on_command_result(&r, FO_CMD_REJECTED_STALE_EPOCH, 2, B);
    cycle(&r, FRESH_PLANT_ALONE);
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
    CHECK(!out.output_enabled);
    int i = fo_events_find(&ev, FO_EV_STAND_DOWN);
    CHECK(i >= 0);
    CHECK_EQ_LL(ev.ev[i].a, 2);
    CHECK_EQ_LL(ev.ev[i].b, FO_STAND_DOWN_PLANT_REJECT);
}

static void test_same_epoch_race_stands_down_the_non_owner(void)
{
    fo_red_t r = primary_a();
    fo_red_on_command_result(&r, FO_CMD_REJECTED_NOT_OWNER, 1, B);
    cycle(&r, FRESH_PLANT_ALONE);
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
}

static void test_primary_stands_down_for_a_higher_epoch_peer(void)
{
    fo_red_t r = primary_a();
    fo_events_clear(&ev);
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_PRIMARY, 3, B, 3, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);
    int i = fo_events_find(&ev, FO_EV_STAND_DOWN);
    CHECK(i >= 0 && ev.ev[i].b == FO_STAND_DOWN_PEER_HIGHER_EPOCH);
}

static void test_accepted_and_crashed_results_change_nothing(void)
{
    fo_red_t r = primary_a();
    fo_red_on_command_result(&r, FO_CMD_ACCEPTED, 1, A);
    fo_red_on_command_result(&r, FO_CMD_REJECTED_CRASHED, 1, A);
    cycle(&r, FRESH_PLANT_ALONE);
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
}

static void test_no_standby_warning(void)
{
    fo_red_t r = primary_a();
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_STANDBY, 0, A, 1, 5});
    CHECK(!(out.flags & FO_HB_NO_STANDBY));
    cycles(&r, 2, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 5});
    CHECK(!(out.flags & FO_HB_NO_STANDBY)); /* two misses: not yet */
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, NONE, 0, A, 1, 5});
    CHECK(out.flags & FO_HB_NO_STANDBY);
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_STANDBY, 0, A, 1, 5});
    CHECK(!(out.flags & FO_HB_NO_STANDBY));
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_HALTED, 1, A, 1, 5});
    CHECK(out.flags & FO_HB_NO_STANDBY);
}

static void test_stale_health_stops_heartbeats_and_output(void)
{
    fo_red_t r = primary_a();
    cycle(&r, (cycle_in_t){NONE, NONE, 0, A, 1, 5}); /* 20 ms since last health */
    CHECK(out.send_heartbeat && out.output_enabled);
    cycle(&r, (cycle_in_t){NONE, NONE, 0, A, 1, 5}); /* 40 ms: still fresh */
    CHECK(out.send_heartbeat);
    cycle(&r, (cycle_in_t){NONE, NONE, 0, A, 1, 5}); /* 60 ms: stale */
    CHECK(!out.send_heartbeat && !out.output_enabled);
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
}

static void test_recover_rejoins_as_standby_with_epoch_history(void)
{
    fo_red_t r = primary_a();
    cycle(&r, (cycle_in_t){FO_HEALTH_YIELD, FO_ROLE_STANDBY, 0, A, 1, 5});
    cycle(&r, (cycle_in_t){FO_HEALTH_YIELD, FO_ROLE_PRIMARY, 2, B, 2, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_HALTED);

    fo_red_recover(&r, MS(now_ms));
    cycles(&r, 10, (cycle_in_t){FO_HEALTH_OK, FO_ROLE_PRIMARY, 2, B, 2, 5});
    CHECK_EQ_LL(out.role, FO_ROLE_STANDBY);

    /* B later goes silent: A takes over above everything it has seen. */
    cycle(&r, (cycle_in_t){FO_HEALTH_OK, NONE, 0, B, 2, 20});
    cycles(&r, 2, (cycle_in_t){FO_HEALTH_OK, NONE, 0, B, 2, 60});
    CHECK_EQ_LL(out.role, FO_ROLE_PRIMARY);
    CHECK_EQ_LL(out.epoch, 3);
}

int main(void)
{
    fo_timing_defaults(&T);
    test_initial_primary_boots_to_primary_epoch_1();
    test_other_boots_go_to_standby();
    test_standby_never_takes_an_uncommanded_plant();
    test_detected_takeover_when_peer_and_plant_go_quiet();
    test_silent_plant_on_a_cut_link_is_not_a_quiet_primary();
    test_cut_link_does_not_cause_a_takeover();
    test_planned_takeover_is_immediate();
    test_unhealthy_standby_does_not_take_over();
    test_takeover_epoch_is_one_above_the_highest_seen();
    test_yield_then_halt();
    test_stale_primary_stands_down_on_plant_reject();
    test_same_epoch_race_stands_down_the_non_owner();
    test_primary_stands_down_for_a_higher_epoch_peer();
    test_accepted_and_crashed_results_change_nothing();
    test_no_standby_warning();
    test_stale_health_stops_heartbeats_and_output();
    test_recover_rejoins_as_standby_with_epoch_history();
    return TEST_RESULT();
}
