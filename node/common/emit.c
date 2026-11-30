#include "emit.h"

#include <stdio.h>
#include <unistd.h>

#include "health.h"
#include "protocol.h"
#include "util.h"

const char *fo_role_name(int32_t role)
{
    switch (role) {
    case FO_ROLE_BOOT:     return "BOOT";
    case FO_ROLE_STANDBY:  return "STANDBY";
    case FO_ROLE_PRIMARY:  return "PRIMARY";
    case FO_ROLE_YIELDING: return "YIELDING";
    case FO_ROLE_HALTED:   return "HALTED";
    }
    return "UNKNOWN";
}

const char *fo_health_name(int32_t health)
{
    switch (health) {
    case FO_HEALTH_OK:       return "ok";
    case FO_HEALTH_DEGRADED: return "degraded";
    case FO_HEALTH_YIELD:    return "yield";
    }
    return "unknown";
}

void fo_emit_init(fo_emit_t *e, const fo_nodecfg_t *cfg, const char *src)
{
    e->fd = fo_udp_open(cfg->self_addr, 0);
    e->node = cfg->node_id;
    e->src = src;
    e->seq = 0;
    snprintf(e->rig_addr, sizeof e->rig_addr, "%s", cfg->rig_addr);
    e->port = cfg->port_events;
}

void fo_emit(fo_emit_t *e, const char *type, const char *fields)
{
    char buf[512];
    int n = snprintf(buf, sizeof buf,
                     "{\"node\":\"%c\",\"src\":\"%s\",\"seq\":%u,\"t_ns\":%llu,\"type\":\"%s\"%s%s}",
                     e->node, e->src, e->seq++, (unsigned long long)fo_now_ns(), type,
                     fields[0] ? "," : "", fields);
    if (n <= 0 || n >= (int)sizeof buf - 1) /* room for the newline */
        return;
    if (e->fd >= 0)
        fo_udp_send(e->fd, e->rig_addr, e->port, buf, (size_t)n);
    /* The log line, newline included, in one write(). Every node process
     * shares health's stderr, node.log opened for appending (scripts/
     * deploy.sh), and each append-mode write() lands whole at the end of the
     * file. QNX 8.0's libc writes fprintf(stderr, "%s\n", buf) as two
     * writes, the object and then the newline, so a process killed between
     * them (deploy's slay -9, a restart) or another process writing in
     * between left two objects on one line (checked on node-a, Nov 30). */
    buf[n] = '\n';
    (void)!write(STDERR_FILENO, buf, (size_t)n + 1);
}

static const char *role_change_reason(int32_t from, int32_t to)
{
    if (from == FO_ROLE_BOOT)
        return to == FO_ROLE_PRIMARY ? "initial_primary" : "boot";
    switch (to) {
    case FO_ROLE_PRIMARY:  return "takeover";
    case FO_ROLE_STANDBY:  return "stand_down";
    case FO_ROLE_YIELDING: return "yield";
    case FO_ROLE_HALTED:   return "handed_over";
    }
    return "other";
}

void fo_emit_event(fo_emit_t *e, const fo_event_t *ev)
{
    char f[256];

    switch (ev->kind) {
    case FO_EV_DEADLINE_MISSED:
        snprintf(f, sizeof f, "\"process\":\"%s\",\"cycle\":%d,\"late_ms\":%d",
                 fo_proc_name(ev->a), ev->b, ev->c);
        break;
    case FO_EV_PROCESS_RESTART:
        snprintf(f, sizeof f, "\"process\":\"%s\",\"attempt\":%d,\"reason\":\"%s\"",
                 fo_proc_name(ev->a), ev->b, fo_restart_reason_name(ev->c));
        break;
    case FO_EV_PROCESS_STARTED:
        snprintf(f, sizeof f, "\"process\":\"%s\",\"ms_to_checkin\":%d", fo_proc_name(ev->a),
                 ev->b);
        break;
    case FO_EV_HEALTH_CHANGE:
        snprintf(f, sizeof f, "\"from\":\"%s\",\"to\":\"%s\"", fo_health_name(ev->a),
                 fo_health_name(ev->b));
        break;
    case FO_EV_YIELD_REQUESTED:
        snprintf(f, sizeof f, "\"process\":\"%s\",\"reason\":\"restarts_exhausted\"",
                 fo_proc_name(ev->a));
        break;
    case FO_EV_ROLE_CHANGE:
        snprintf(f, sizeof f, "\"from\":\"%s\",\"to\":\"%s\",\"epoch\":%d,\"reason\":\"%s\"",
                 fo_role_name(ev->a), fo_role_name(ev->b), ev->c,
                 role_change_reason(ev->a, ev->b));
        break;
    case FO_EV_TAKEOVER:
        snprintf(f, sizeof f, "\"epoch\":%d,\"kind\":\"%s\",\"peer_misses\":%d", ev->a,
                 fo_takeover_kind_name(ev->b), ev->c);
        break;
    case FO_EV_STAND_DOWN:
        snprintf(f, sizeof f, "\"epoch_seen\":%d,\"reason\":\"%s\"", ev->a,
                 fo_stand_down_reason_name(ev->b));
        break;
    case FO_EV_PEER_MISS:
        snprintf(f, sizeof f, "\"count\":%d", ev->a);
        break;
    case FO_EV_NO_STANDBY:
    case FO_EV_PEER_LINK_LOST:
        snprintf(f, sizeof f, "\"on\":%s", ev->a ? "true" : "false");
        break;
    default:
        f[0] = 0;
    }
    fo_emit(e, fo_event_name(ev->kind), f);
}

void fo_emit_events(fo_emit_t *e, const fo_events_t *list)
{
    for (int i = 0; i < list->n; i++)
        fo_emit_event(e, &list->ev[i]);
    if (list->dropped) {
        char f[32];
        snprintf(f, sizeof f, "\"count\":%d", list->dropped);
        fo_emit(e, "events_dropped", f);
    }
}
