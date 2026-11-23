#include "events.h"

void fo_events_clear(fo_events_t *l)
{
    l->n = 0;
    l->dropped = 0;
}

void fo_events_push(fo_events_t *l, fo_ev_kind kind, int32_t a, int32_t b, int32_t c)
{
    if (l->n >= FO_EVENTS_MAX) {
        l->dropped++;
        return;
    }
    l->ev[l->n].kind = kind;
    l->ev[l->n].a = a;
    l->ev[l->n].b = b;
    l->ev[l->n].c = c;
    l->n++;
}

int fo_events_find(const fo_events_t *l, fo_ev_kind kind)
{
    for (int i = 0; i < l->n; i++)
        if (l->ev[i].kind == kind)
            return i;
    return -1;
}

const char *fo_event_name(fo_ev_kind kind)
{
    switch (kind) {
    case FO_EV_DEADLINE_MISSED: return "deadline_missed";
    case FO_EV_PROCESS_RESTART: return "process_restart";
    case FO_EV_PROCESS_STARTED: return "process_started";
    case FO_EV_HEALTH_CHANGE:   return "health_change";
    case FO_EV_YIELD_REQUESTED: return "yield_requested";
    case FO_EV_ROLE_CHANGE:     return "role_change";
    case FO_EV_TAKEOVER:        return "takeover";
    case FO_EV_STAND_DOWN:      return "stand_down";
    case FO_EV_PEER_MISS:       return "peer_miss";
    case FO_EV_NO_STANDBY:      return "no_standby";
    case FO_EV_PEER_LINK_LOST:  return "peer_link_lost";
    }
    return "unknown";
}

const char *fo_restart_reason_name(int32_t reason)
{
    switch (reason) {
    case FO_RESTART_HANG:   return "hang";
    case FO_RESTART_EXIT:   return "exit";
    case FO_RESTART_BUDGET: return "budget";
    }
    return "unknown";
}

const char *fo_takeover_kind_name(int32_t kind)
{
    return kind == FO_TAKEOVER_PLANNED ? "planned" : "detected";
}

const char *fo_stand_down_reason_name(int32_t reason)
{
    return reason == FO_STAND_DOWN_PEER_HIGHER_EPOCH ? "peer_higher_epoch" : "plant_reject";
}
