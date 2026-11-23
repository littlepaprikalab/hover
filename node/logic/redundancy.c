#include "redundancy.h"

#include <string.h>

#include "protocol.h"

static void see_epoch(fo_red_t *r, uint32_t epoch)
{
    if (epoch > r->max_epoch_seen)
        r->max_epoch_seen = epoch;
}

static void set_role(fo_red_t *r, uint8_t role, fo_events_t *ev)
{
    if (role == r->role)
        return;
    fo_events_push(ev, FO_EV_ROLE_CHANGE, r->role, role, (int32_t)r->epoch);
    r->role = role;
}

static void set_flag(int *flag, int on, fo_ev_kind kind, fo_events_t *ev)
{
    if (*flag != on) {
        *flag = on;
        fo_events_push(ev, kind, on, 0, 0);
    }
}

static void promote(fo_red_t *r, uint32_t epoch, fo_takeover_kind kind, fo_events_t *ev)
{
    r->epoch = epoch;
    see_epoch(r, epoch);
    fo_events_push(ev, FO_EV_TAKEOVER, (int32_t)epoch, kind, (int32_t)r->peer_misses);
    set_role(r, FO_ROLE_PRIMARY, ev);
}

static void stand_down(fo_red_t *r, uint32_t epoch_seen, fo_stand_down_reason reason,
                       fo_events_t *ev)
{
    fo_events_push(ev, FO_EV_STAND_DOWN, (int32_t)epoch_seen, reason, 0);
    set_role(r, FO_ROLE_STANDBY, ev);
}

void fo_red_init(fo_red_t *r, const fo_timing_t *t, uint8_t self_id, int initial_primary,
                 uint64_t now_ns)
{
    memset(r, 0, sizeof *r);
    r->t = *t;
    r->self_id = self_id;
    r->initial_primary = initial_primary;
    r->role = FO_ROLE_BOOT;
    r->boot_ns = now_ns;
}

void fo_red_on_health(fo_red_t *r, uint8_t level, uint64_t now_ns)
{
    r->health_known = 1;
    r->health = level;
    r->health_rx_ns = now_ns;
}

void fo_red_on_peer_heartbeat(fo_red_t *r, uint8_t role, uint32_t epoch, uint64_t now_ns)
{
    (void)now_ns;
    r->peer_seen_ever = 1;
    if (role == FO_ROLE_PRIMARY || role == FO_ROLE_YIELDING)
        r->peer_claim_seen = 1;
    r->peer_hb_since_tick = 1;
    r->peer_role = role;
    r->peer_epoch = epoch;
    see_epoch(r, epoch);
}

void fo_red_on_plant(fo_red_t *r, uint32_t epoch, uint8_t owner, uint32_t last_accept_age_ms,
                     uint64_t now_ns)
{
    r->plant_known = 1;
    r->plant_epoch = epoch;
    r->plant_owner = owner;
    r->plant_age_ms = last_accept_age_ms;
    r->plant_rx_ns = now_ns;
    see_epoch(r, epoch);
}

void fo_red_on_command_result(fo_red_t *r, uint8_t result, uint32_t current_epoch, uint8_t owner)
{
    see_epoch(r, current_epoch);
    if (result != FO_CMD_REJECTED_STALE_EPOCH && result != FO_CMD_REJECTED_NOT_OWNER)
        return;
    if (current_epoch > r->epoch || (current_epoch == r->epoch && owner != r->self_id)) {
        r->reject_pending = 1;
        r->reject_epoch = current_epoch;
    }
}

/*
 * The plant reports that no command has been accepted recently.
 *
 * Only the age the plant reports counts. Time since its last packet is not
 * added: a plant that goes silent (or a rig that stalls) says nothing about
 * the primary, and counting that silence as command age made a standby take
 * over from a primary that was still commanding while the link was cut.
 */
static int witness_quiet(const fo_red_t *r, uint64_t now_ns)
{
    uint64_t plant_fresh_ns = fo_ms_to_ns(r->t.takeover_misses * r->t.cycle_ms);

    if (!r->plant_known || fo_since(now_ns, r->plant_rx_ns) > plant_fresh_ns)
        return 0; /* cannot see the plant: no evidence either way */
    if (r->plant_age_ms == FO_NO_ACCEPT_YET)
        return 0; /* never commanded: no primary has failed, the initial one may still be booting */
    return r->plant_age_ms > r->t.witness_quiet_ms;
}

void fo_red_tick(fo_red_t *r, uint64_t now_ns, fo_events_t *ev, fo_red_out_t *out)
{
    const fo_timing_t *t = &r->t;
    int health_fresh = r->health_known &&
                       fo_since(now_ns, r->health_rx_ns) <= fo_ms_to_ns(t->health_fresh_ms) &&
                       (r->health == FO_HEALTH_OK || r->health == FO_HEALTH_DEGRADED ||
                        r->health == FO_HEALTH_YIELD);
    int health_ok = health_fresh && r->health == FO_HEALTH_OK;

    /* Peer heartbeat accounting, one tick per cycle. */
    if (r->peer_hb_since_tick) {
        r->peer_misses = 0;
    } else {
        r->peer_misses++;
        if (r->peer_seen_ever && r->peer_misses <= t->takeover_misses)
            fo_events_push(ev, FO_EV_PEER_MISS, (int32_t)r->peer_misses, 0, 0);
    }
    int peer_fresh = r->peer_hb_since_tick;
    int peer_lost = r->peer_misses >= t->takeover_misses;
    r->peer_hb_since_tick = 0;

    int peer_higher_primary = peer_fresh && r->peer_role == FO_ROLE_PRIMARY &&
                              r->peer_epoch > r->epoch;

    switch (r->role) {
    case FO_ROLE_BOOT:
        if (fo_since(now_ns, r->boot_ns) < fo_ms_to_ns(t->boot_listen_ms))
            break;
        if (r->initial_primary && !r->peer_claim_seen && r->plant_known &&
            r->plant_epoch == 0 && r->plant_owner == FO_SENDER_RIG && health_ok) {
            r->epoch = r->max_epoch_seen + 1;
            see_epoch(r, r->epoch);
            set_role(r, FO_ROLE_PRIMARY, ev);
        } else {
            set_role(r, FO_ROLE_STANDBY, ev);
        }
        break;

    case FO_ROLE_STANDBY: {
        int quiet = witness_quiet(r, now_ns);
        if (peer_fresh && r->peer_role == FO_ROLE_YIELDING && health_ok) {
            uint32_t base = r->peer_epoch > r->max_epoch_seen ? r->peer_epoch : r->max_epoch_seen;
            promote(r, base + 1, FO_TAKEOVER_PLANNED, ev);
        } else if (peer_lost && quiet && health_ok) {
            promote(r, r->max_epoch_seen + 1, FO_TAKEOVER_DETECTED, ev);
        } else if (peer_lost && !quiet && r->peer_seen_ever) {
            set_flag(&r->peer_link_lost, 1, FO_EV_PEER_LINK_LOST, ev);
        }
        break;
    }

    case FO_ROLE_PRIMARY:
        if (r->reject_pending)
            stand_down(r, r->reject_epoch, FO_STAND_DOWN_PLANT_REJECT, ev);
        else if (peer_higher_primary)
            stand_down(r, r->peer_epoch, FO_STAND_DOWN_PEER_HIGHER_EPOCH, ev);
        else if (health_fresh && r->health == FO_HEALTH_YIELD)
            set_role(r, FO_ROLE_YIELDING, ev);
        break;

    case FO_ROLE_YIELDING:
        if (r->reject_pending || peer_higher_primary)
            set_role(r, FO_ROLE_HALTED, ev);
        break;

    case FO_ROLE_HALTED:
        break;
    }
    r->reject_pending = 0;

    if (peer_fresh)
        set_flag(&r->peer_link_lost, 0, FO_EV_PEER_LINK_LOST, ev);

    /* no_standby: only meaningful while in command. */
    if (r->role == FO_ROLE_PRIMARY) {
        if (peer_lost || (peer_fresh && r->peer_role != FO_ROLE_STANDBY))
            set_flag(&r->no_standby, 1, FO_EV_NO_STANDBY, ev);
        else if (peer_fresh && r->peer_role == FO_ROLE_STANDBY)
            set_flag(&r->no_standby, 0, FO_EV_NO_STANDBY, ev);
    } else {
        set_flag(&r->no_standby, 0, FO_EV_NO_STANDBY, ev);
    }

    out->role = r->role;
    out->epoch = r->epoch;
    out->send_heartbeat = health_fresh && r->role != FO_ROLE_BOOT;
    out->output_enabled = health_fresh &&
                          (r->role == FO_ROLE_PRIMARY || r->role == FO_ROLE_YIELDING);
    out->flags = (uint8_t)((r->no_standby ? FO_HB_NO_STANDBY : 0) |
                           (r->peer_link_lost ? FO_HB_PEER_LINK_LOST : 0) |
                           (out->output_enabled ? FO_HB_OUTPUT_ENABLED : 0));
}

void fo_red_recover(fo_red_t *r, uint64_t now_ns)
{
    uint32_t max_seen = r->max_epoch_seen;
    fo_timing_t t = r->t;
    uint8_t self_id = r->self_id;

    /* A recovered node never comes back as initial primary. */
    fo_red_init(r, &t, self_id, 0, now_ns);
    r->max_epoch_seen = max_seen;
}
