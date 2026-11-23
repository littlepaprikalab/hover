#include "nodecfg.h"

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "protocol.h"

static char *trim(char *s)
{
    while (isspace((unsigned char)*s))
        s++;
    char *e = s + strlen(s);
    while (e > s && isspace((unsigned char)e[-1]))
        *--e = 0;
    return s;
}

static void copy(char *dst, size_t cap, const char *src)
{
    snprintf(dst, cap, "%s", src);
}

static int set_u32(const char *key, const char *val, fo_timing_t *t)
{
    static const struct {
        const char *name;
        size_t off;
    } keys[] = {
        {"cycle_ms", offsetof(fo_timing_t, cycle_ms)},
        {"control_deadline_ms", offsetof(fo_timing_t, control_deadline_ms)},
        {"hang_cycles", offsetof(fo_timing_t, hang_cycles)},
        {"restart_budget_ms", offsetof(fo_timing_t, restart_budget_ms)},
        {"max_restarts", offsetof(fo_timing_t, max_restarts)},
        {"restart_window_ms", offsetof(fo_timing_t, restart_window_ms)},
        {"health_fresh_ms", offsetof(fo_timing_t, health_fresh_ms)},
        {"takeover_misses", offsetof(fo_timing_t, takeover_misses)},
        {"witness_quiet_ms", offsetof(fo_timing_t, witness_quiet_ms)},
        {"boot_listen_ms", offsetof(fo_timing_t, boot_listen_ms)},
        {"plant_hold_ms", offsetof(fo_timing_t, plant_hold_ms)},
    };
    for (size_t i = 0; i < sizeof keys / sizeof keys[0]; i++)
        if (strcmp(key, keys[i].name) == 0) {
            *(uint32_t *)((char *)t + keys[i].off) = (uint32_t)strtoul(val, NULL, 10);
            return 1;
        }
    return 0;
}

int fo_nodecfg_load(const char *path, fo_nodecfg_t *cfg, char *err, size_t err_cap)
{
    FILE *f = fopen(path, "r");
    char line[512];
    int lineno = 0;

    memset(cfg, 0, sizeof *cfg);
    fo_timing_defaults(&cfg->timing);
    copy(cfg->state_dir, sizeof cfg->state_dir, "/tmp");
    cfg->port_heartbeat = FO_PORT_HEARTBEAT;
    cfg->port_plant_in = FO_PORT_PLANT_IN;
    cfg->port_command = FO_PORT_COMMAND;
    cfg->port_fault = FO_PORT_FAULT;
    cfg->port_monitor = FO_PORT_MONITOR;
    cfg->port_events = FO_PORT_EVENTS;
    if (!f) {
        snprintf(err, err_cap, "cannot open %s", path);
        return -1;
    }
    while (fgets(line, sizeof line, f)) {
        lineno++;
        char *hash = strchr(line, '#');
        if (hash)
            *hash = 0;
        char *eq = strchr(line, '=');
        if (!eq) {
            if (*trim(line))
                goto bad;
            continue;
        }
        *eq = 0;
        char *key = trim(line), *val = trim(eq + 1);
        unsigned long n = strtoul(val, NULL, 10);
        if (strcmp(key, "node_id") == 0 && (val[0] == 'A' || val[0] == 'B') && !val[1])
            cfg->node_id = val[0];
        else if (strcmp(key, "initial_primary") == 0)
            cfg->initial_primary = n != 0;
        else if (strcmp(key, "self_addr") == 0)
            copy(cfg->self_addr, sizeof cfg->self_addr, val);
        else if (strcmp(key, "peer_addr") == 0)
            copy(cfg->peer_addr, sizeof cfg->peer_addr, val);
        else if (strcmp(key, "rig_addr") == 0)
            copy(cfg->rig_addr, sizeof cfg->rig_addr, val);
        else if (strcmp(key, "bin_dir") == 0)
            copy(cfg->bin_dir, sizeof cfg->bin_dir, val);
        else if (strcmp(key, "state_dir") == 0)
            copy(cfg->state_dir, sizeof cfg->state_dir, val);
        else if (strcmp(key, "port_heartbeat") == 0)
            cfg->port_heartbeat = (uint16_t)n;
        else if (strcmp(key, "port_plant_in") == 0)
            cfg->port_plant_in = (uint16_t)n;
        else if (strcmp(key, "port_command") == 0)
            cfg->port_command = (uint16_t)n;
        else if (strcmp(key, "port_fault") == 0)
            cfg->port_fault = (uint16_t)n;
        else if (strcmp(key, "port_monitor") == 0)
            cfg->port_monitor = (uint16_t)n;
        else if (strcmp(key, "port_events") == 0)
            cfg->port_events = (uint16_t)n;
        else if (!set_u32(key, val, &cfg->timing))
            goto bad;
    }
    fclose(f);
    if (!cfg->node_id || !cfg->self_addr[0] || !cfg->peer_addr[0] || !cfg->rig_addr[0]) {
        snprintf(err, err_cap, "%s: node_id, self_addr, peer_addr and rig_addr are required",
                 path);
        return -1;
    }
    return 0;
bad:
    fclose(f);
    snprintf(err, err_cap, "%s:%d: unknown or malformed line", path, lineno);
    return -1;
}

uint8_t fo_nodecfg_self(const fo_nodecfg_t *cfg)
{
    return cfg->node_id == 'A' ? FO_SENDER_NODE_A : FO_SENDER_NODE_B;
}

uint8_t fo_nodecfg_peer(const fo_nodecfg_t *cfg)
{
    return cfg->node_id == 'A' ? FO_SENDER_NODE_B : FO_SENDER_NODE_A;
}

void fo_crashloop_path(const fo_nodecfg_t *cfg, const char *proc, char *buf, size_t cap)
{
    snprintf(buf, cap, "%s/hover-%c-crashloop-%s", cfg->state_dir, cfg->node_id, proc);
}

int fo_crashloop_set(const fo_nodecfg_t *cfg, const char *proc)
{
    char path[320];
    fo_crashloop_path(cfg, proc, path, sizeof path);
    return access(path, F_OK) == 0;
}
