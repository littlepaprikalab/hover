/*
 * Node events to the rig (docs/03, "node events"): one JSON object per UDP
 * datagram to rig_addr:port_events, also echoed to stderr as a log line.
 */
#ifndef HOVER_EMIT_H
#define HOVER_EMIT_H

#include <stdint.h>

#include "events.h"
#include "nodecfg.h"

typedef struct {
    int fd;
    char node;
    const char *src; /* the emitting process, added as "src" */
    uint32_t seq;
    char rig_addr[64];
    uint16_t port;
} fo_emit_t;

void fo_emit_init(fo_emit_t *e, const fo_nodecfg_t *cfg, const char *src);

/* `fields` is a JSON fragment without braces, e.g. "\"epoch\":3", or "". */
void fo_emit(fo_emit_t *e, const char *type, const char *fields);

/* Formats one logic event per docs/03 and sends it. */
void fo_emit_event(fo_emit_t *e, const fo_event_t *ev);
void fo_emit_events(fo_emit_t *e, const fo_events_t *list);

const char *fo_role_name(int32_t role);
const char *fo_health_name(int32_t health);

#endif
