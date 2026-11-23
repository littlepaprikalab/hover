/*
 * faultd: applies fault commands from the rig (docs/03, "fault commands").
 * Test-only. Each request is one JSON object per UDP datagram; the reply
 * goes back to the sender.
 *
 *   usage: faultd <node.conf>
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "emit.h"
#include "ipc.h"
#include "nodecfg.h"
#include "util.h"

static fo_nodecfg_t cfg;

/* Value of "key" in a flat JSON object: a string (copied without quotes)
 * or a bare number. Returns 0 if absent. Enough for the fault requests. */
static int json_field(const char *json, const char *key, char *out, size_t cap)
{
    char pat[48];
    snprintf(pat, sizeof pat, "\"%s\"", key);
    const char *p = strstr(json, pat);
    if (!p)
        return 0;
    p = strchr(p + strlen(pat), ':');
    if (!p)
        return 0;
    p++;
    while (*p == ' ')
        p++;
    size_t n = 0;
    if (*p == '"') {
        p++;
        while (*p && *p != '"' && n + 1 < cap)
            out[n++] = *p++;
    } else {
        while (*p && *p != ',' && *p != '}' && *p != ' ' && n + 1 < cap)
            out[n++] = *p++;
    }
    out[n] = 0;
    return 1;
}

static int pulse(const char *proc, int code, int32_t value)
{
    fo_conn_t *c = fo_conn_open(cfg.node_id, proc);
    int rc = c ? fo_conn_pulse(c, code, value) : -1;
    fo_conn_close(c);
    return rc;
}

static int known_process(const char *p)
{
    return !strcmp(p, "control") || !strcmp(p, "redundancy") || !strcmp(p, "iogw");
}

static void clear_flags(void)
{
    const char *procs[] = {"control", "redundancy", "iogw"};
    char path[320];
    for (size_t i = 0; i < 3; i++) {
        fo_crashloop_path(&cfg, procs[i], path, sizeof path);
        unlink(path);
    }
}

/* Returns NULL on success, or an error message. */
static const char *apply(const char *op, const char *process, long ms)
{
    if (!strcmp(op, "delay_cycle"))
        return pulse("control", FO_CODE_FAULT_DELAY, (int32_t)ms) ? "control unreachable" : NULL;
    if (!strcmp(op, "hang") || !strcmp(op, "crash_loop")) {
        if (!known_process(process))
            return "unknown process";
        if (!strcmp(op, "crash_loop")) {
            char path[320];
            fo_crashloop_path(&cfg, process, path, sizeof path);
            FILE *f = fopen(path, "w");
            if (!f)
                return "cannot write crash-loop flag";
            fclose(f);
            return pulse(process, FO_CODE_FAULT_CRASH, 0) ? "process unreachable" : NULL;
        }
        return pulse(process, FO_CODE_FAULT_HANG, 0) ? "process unreachable" : NULL;
    }
    if (!strcmp(op, "clear")) {
        clear_flags();
        pulse("control", FO_CODE_FAULT_CLEAR, 0);
        return NULL;
    }
    if (!strcmp(op, "recover") || !strcmp(op, "soft_reset")) {
        clear_flags();
        return pulse("health", !strcmp(op, "recover") ? FO_CODE_RECOVER : FO_CODE_SOFT_RESET, 0)
                   ? "health unreachable"
                   : NULL;
    }
    if (!strcmp(op, "skew_clock"))
        return "not implemented";
    return "unknown op";
}

int main(int argc, char **argv)
{
    char err[256];
    fo_input_t in;
    fo_emit_t em;

    if (argc < 2 || fo_nodecfg_load(argv[1], &cfg, err, sizeof err) != 0) {
        fprintf(stderr, "faultd: %s\n", argc < 2 ? "usage: faultd <node.conf>" : err);
        return 2;
    }
    int udp = fo_udp_open(cfg.self_addr, cfg.port_fault);
    fo_loop_t *loop = fo_loop_open(cfg.node_id, "faultd");
    if (udp < 0 || !loop || fo_loop_add_fd(loop, udp, FO_CODE_SOCKET) != 0) {
        fprintf(stderr, "faultd: cannot open %s:%u\n", cfg.self_addr, cfg.port_fault);
        return 1;
    }
    fo_emit_init(&em, &cfg, "faultd");

    for (;;) {
        if (fo_loop_wait(loop, &in) != 0 || in.kind != FO_IN_PULSE || in.code != FO_CODE_SOCKET)
            continue;
        char req[512], ip[64];
        uint16_t port;
        ssize_t n;
        while ((n = fo_udp_recv(udp, req, sizeof req - 1, ip, sizeof ip, &port)) > 0) {
            /* Per request: a field one request leaves out must not come from the one before. */
            char id[64] = "", op[32] = "", process[32] = "", ms[16] = "0";
            req[n] = 0;
            json_field(req, "id", id, sizeof id);
            json_field(req, "op", op, sizeof op);
            json_field(req, "process", process, sizeof process);
            json_field(req, "ms", ms, sizeof ms);
            const char *error = apply(op, process, strtol(ms, NULL, 10));

            char reply[256], fields[160];
            int len = snprintf(reply, sizeof reply, "{\"id\":\"%s\",\"ok\":%s,\"error\":%s%s%s}",
                               id, error ? "false" : "true", error ? "\"" : "",
                               error ? error : "null", error ? "\"" : "");
            fo_udp_send(udp, ip, port, reply, (size_t)len);
            snprintf(fields, sizeof fields, "\"op\":\"%s\",\"process\":\"%s\",\"ms\":%ld", op,
                     process, strtol(ms, NULL, 10));
            if (!error)
                fo_emit(&em, strcmp(op, "clear") ? "fault_applied" : "fault_cleared", fields);
        }
        fo_loop_rearm(loop, udp);
    }
}
