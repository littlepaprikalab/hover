/*
 * Events produced by the node logic. The glue turns each into one JSON
 * event datagram for the rig (docs/03, "node events"); fo_event_name()
 * gives the "type" string. The meaning of a, b and c depends on the kind:
 *
 *   DEADLINE_MISSED   a = process, b = cycle, c = late_ms
 *   PROCESS_RESTART   a = process, b = attempt, c = reason (fo_restart_reason)
 *   PROCESS_STARTED   a = process, b = ms_to_checkin
 *   HEALTH_CHANGE     a = from, b = to (fo_health values)
 *   YIELD_REQUESTED   a = process that could not be kept running
 *   ROLE_CHANGE       a = from, b = to (fo_role values), c = epoch
 *   TAKEOVER          a = epoch, b = kind (fo_takeover_kind), c = peer_misses
 *   STAND_DOWN        a = epoch_seen, b = reason (fo_stand_down_reason)
 *   PEER_MISS         a = count
 *   NO_STANDBY        a = on (1) or off (0)
 *   PEER_LINK_LOST    a = on (1) or off (0)
 *
 * The logic never allocates: each call fills a caller-provided list.
 */
#ifndef HOVER_EVENTS_H
#define HOVER_EVENTS_H

#include <stdint.h>

typedef enum {
    FO_EV_DEADLINE_MISSED,
    FO_EV_PROCESS_RESTART,
    FO_EV_PROCESS_STARTED,
    FO_EV_HEALTH_CHANGE,
    FO_EV_YIELD_REQUESTED,
    FO_EV_ROLE_CHANGE,
    FO_EV_TAKEOVER,
    FO_EV_STAND_DOWN,
    FO_EV_PEER_MISS,
    FO_EV_NO_STANDBY,
    FO_EV_PEER_LINK_LOST,
} fo_ev_kind;

typedef enum { FO_RESTART_HANG = 0, FO_RESTART_EXIT = 1, FO_RESTART_BUDGET = 2 } fo_restart_reason;
typedef enum { FO_TAKEOVER_DETECTED = 0, FO_TAKEOVER_PLANNED = 1 } fo_takeover_kind;
typedef enum { FO_STAND_DOWN_PLANT_REJECT = 0, FO_STAND_DOWN_PEER_HIGHER_EPOCH = 1 } fo_stand_down_reason;

typedef struct {
    fo_ev_kind kind;
    int32_t a, b, c;
} fo_event_t;

#define FO_EVENTS_MAX 16

typedef struct {
    fo_event_t ev[FO_EVENTS_MAX];
    int n;
    int dropped; /* events that did not fit; the glue logs this count */
} fo_events_t;

void fo_events_clear(fo_events_t *l);
void fo_events_push(fo_events_t *l, fo_ev_kind kind, int32_t a, int32_t b, int32_t c);

/* Returns the index of the first event of this kind, or -1. */
int fo_events_find(const fo_events_t *l, fo_ev_kind kind);

/* The docs/03 event type string, e.g. "deadline_missed". */
const char *fo_event_name(fo_ev_kind kind);
const char *fo_restart_reason_name(int32_t reason);
const char *fo_takeover_kind_name(int32_t kind);
const char *fo_stand_down_reason_name(int32_t reason);

#endif
