/*
 * Node config file (target/node-a.conf etc.): one `key = value` per line,
 * `#` comments. Keys: node_id (A or B), initial_primary (0 or 1),
 * self_addr, peer_addr, rig_addr, bin_dir, state_dir, the port_* keys,
 * the prio_* keys, and any timing parameter from docs/02 by name
 * (e.g. cycle_ms = 20).
 */
#ifndef HOVER_NODECFG_H
#define HOVER_NODECFG_H

#include <stddef.h>
#include <stdint.h>

#include "config.h"

/* Scheduling priority of each process (docs/02, "Node processes"; keys
 * prio_health, prio_control, ...). Health applies them on QNX: FIFO, 1 to 255
 * as the OS allows; 0 leaves the process at its parent's priority. */
typedef struct {
    int health, control, redundancy, iogw, faultd;
} fo_prio_t;

typedef struct {
    char node_id; /* 'A' or 'B' */
    int initial_primary;
    char self_addr[64];
    char peer_addr[64];
    char rig_addr[64];
    char bin_dir[256];   /* where health finds the other binaries */
    char state_dir[256]; /* fault flags that must survive a restart */
    uint16_t port_heartbeat, port_plant_in, port_command, port_fault, port_monitor,
        port_events;
    fo_timing_t timing;
    fo_prio_t prio;
} fo_nodecfg_t;

/* Returns 0, or -1 with a message in err. */
int fo_nodecfg_load(const char *path, fo_nodecfg_t *cfg, char *err, size_t err_cap);

uint8_t fo_nodecfg_self(const fo_nodecfg_t *cfg); /* FO_SENDER_NODE_A or _B */

/* The configured priority of a process by name ("health", "control", ...);
 * 0 for an unknown name. */
int fo_nodecfg_prio(const fo_nodecfg_t *cfg, const char *proc);

/* Path of the crash-loop flag for a process (docs/03: survives restarts). */
void fo_crashloop_path(const fo_nodecfg_t *cfg, const char *proc, char *buf, size_t cap);
/* 1 if the flag is set for this process. */
int fo_crashloop_set(const fo_nodecfg_t *cfg, const char *proc);
uint8_t fo_nodecfg_peer(const fo_nodecfg_t *cfg);

#endif
