/*
 * Roles and epochs (docs/02, "Roles and epochs"), run by the redundancy
 * process. Pure logic: the glue feeds it health pulses, peer heartbeats,
 * plant status (the witness) and command results, then calls
 * fo_red_tick() once per cycle and acts on the outputs:
 *
 *   send_heartbeat  send a HEARTBEAT this cycle (the health-gated watchdog kick)
 *   output_enabled  let iogw send commands, stamped with `epoch`
 *
 * Output also requires fresh health: a node whose monitor has gone quiet
 * stops commanding, so the plant witness goes quiet and the peer can take
 * over.
 */
#ifndef HOVER_REDUNDANCY_H
#define HOVER_REDUNDANCY_H

#include <stdint.h>

#include "config.h"
#include "events.h"

typedef struct {
    fo_timing_t t;
    uint8_t self_id; /* FO_SENDER_NODE_A or FO_SENDER_NODE_B */
    int initial_primary;

    uint8_t role;
    uint32_t epoch;
    uint32_t max_epoch_seen;
    uint64_t boot_ns;

    int health_known;
    uint8_t health;
    uint64_t health_rx_ns;

    int peer_seen_ever;
    int peer_claim_seen; /* heard the peer as PRIMARY or YIELDING */
    int peer_hb_since_tick;
    uint32_t peer_misses; /* consecutive ticks without a peer heartbeat */
    uint8_t peer_role;
    uint32_t peer_epoch;

    int plant_known;
    uint32_t plant_epoch;
    uint8_t plant_owner;
    uint32_t plant_age_ms; /* last_accept_age_ms as received */
    uint64_t plant_rx_ns;

    int reject_pending;
    uint32_t reject_epoch;

    int no_standby;
    int peer_link_lost;
} fo_red_t;

typedef struct {
    int send_heartbeat;
    int output_enabled;
    uint8_t role;
    uint32_t epoch;
    uint8_t flags; /* FO_HB_* bits for the heartbeat */
} fo_red_out_t;

void fo_red_init(fo_red_t *r, const fo_timing_t *t, uint8_t self_id, int initial_primary,
                 uint64_t now_ns);

/* A HEALTH pulse from the health process. */
void fo_red_on_health(fo_red_t *r, uint8_t level, uint64_t now_ns);

/* A HEARTBEAT received from the peer. */
void fo_red_on_peer_heartbeat(fo_red_t *r, uint8_t role, uint32_t epoch, uint64_t now_ns);

/* Plant status from the latest SENSOR packet (via iogw). */
void fo_red_on_plant(fo_red_t *r, uint32_t epoch, uint8_t owner, uint32_t last_accept_age_ms,
                     uint64_t now_ns);

/* A COMMAND_RESULT for one of this node's commands (via iogw). */
void fo_red_on_command_result(fo_red_t *r, uint8_t result, uint32_t current_epoch, uint8_t owner);

/* Once per cycle: role decisions, peer-miss counting, outputs. */
void fo_red_tick(fo_red_t *r, uint64_t now_ns, fo_events_t *ev, fo_red_out_t *out);

/* Explicit recover from the rig: back to BOOT; rejoins as standby. */
void fo_red_recover(fo_red_t *r, uint64_t now_ns);

#endif
