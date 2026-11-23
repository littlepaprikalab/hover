/*
 * redundancy: owns the node's role and epoch (logic/redundancy.c). Every
 * cycle: read the plant witness from iogw, decide, send the heartbeat (only
 * while health is fresh) to the peer and the rig, and set iogw's output gate.
 *
 *   usage: redundancy <node.conf> [--rejoin]
 *   --rejoin: started again after first boot, so never the initial primary.
 */
#include <stdio.h>
#include <string.h>

#include "emit.h"
#include "health.h"
#include "ipc.h"
#include "nodecfg.h"
#include "redundancy.h"
#include "util.h"

int main(int argc, char **argv)
{
    fo_nodecfg_t cfg;
    char err[256];
    fo_input_t in;
    fo_conn_t *iogw = NULL, *health = NULL;
    fo_emit_t em;
    fo_red_t r;
    fo_events_t ev;
    fo_red_out_t out;
    uint32_t cycle = 0, hb_seq = 0;
    uint64_t echo_t = 0, echo_rx = 0;
    uint8_t health_level = FO_HEALTH_DEGRADED;

    if (argc < 2 || fo_nodecfg_load(argv[1], &cfg, err, sizeof err) != 0) {
        fprintf(stderr, "redundancy: %s\n",
                argc < 2 ? "usage: redundancy <node.conf> [--rejoin]" : err);
        return 2;
    }
    if (fo_crashloop_set(&cfg, "redundancy"))
        return 3;
    int rejoin = argc > 2 && strcmp(argv[2], "--rejoin") == 0;
    int udp = fo_udp_open(cfg.self_addr, cfg.port_heartbeat);
    fo_loop_t *loop = fo_loop_open(cfg.node_id, "redundancy");
    if (udp < 0 || !loop || fo_loop_add_timer(loop, cfg.timing.cycle_ms, FO_CODE_TICK) != 0 ||
        fo_loop_add_fd(loop, udp, FO_CODE_SOCKET) != 0) {
        fprintf(stderr, "redundancy: cannot open %s:%u\n", cfg.self_addr, cfg.port_heartbeat);
        return 1;
    }
    fo_emit_init(&em, &cfg, "redundancy");
    int initial = cfg.initial_primary && !rejoin;
    fo_red_init(&r, &cfg.timing, fo_nodecfg_self(&cfg), initial, fo_now_ns());
    fo_emit(&em, "boot", initial ? "\"initial_primary\":true" : "\"initial_primary\":false");

    for (;;) {
        if (fo_loop_wait(loop, &in) != 0 || in.kind != FO_IN_PULSE)
            continue;
        uint64_t now = fo_now_ns();
        fo_events_clear(&ev);

        switch (in.code) {
        case FO_CODE_HEALTH:
            health_level = (uint8_t)in.value;
            fo_red_on_health(&r, health_level, now);
            break;

        case FO_CODE_SOCKET: {
            uint8_t buf[128];
            ssize_t n;
            while ((n = fo_udp_recv(udp, buf, sizeof buf, NULL, 0, NULL)) > 0) {
                fo_heartbeat_t hb;
                if (fo_decode_heartbeat(buf, (size_t)n, &hb) == FO_OK &&
                    hb.h.sender == fo_nodecfg_peer(&cfg)) {
                    fo_red_on_peer_heartbeat(&r, hb.role, hb.h.epoch, now);
                    echo_t = hb.h.t_mono_ns;
                    echo_rx = now;
                }
            }
            fo_loop_rearm(loop, udp);
            break;
        }

        case FO_CODE_TICK: {
            cycle++;
            if (fo_conn_get(&iogw, cfg.node_id, "iogw")) {
                fo_msg_hdr_t req = {.type = FO_MSG_GET_PLANT};
                fo_plant_reply_t p;
                if (fo_conn_call(iogw, &req, sizeof req, &p, sizeof p) != (int)sizeof p) {
                    fo_conn_drop(&iogw);
                } else {
                    if (p.known)
                        fo_red_on_plant(&r, p.epoch, p.owner, p.age_ms, p.rx_ns);
                    if (p.reject_pending)
                        fo_red_on_command_result(&r, p.reject_result, p.reject_epoch,
                                                 p.reject_owner);
                }
            }
            fo_red_tick(&r, now, &ev, &out);
            fo_emit_events(&em, &ev);

            if (out.send_heartbeat) {
                fo_heartbeat_t hb;
                memset(&hb, 0, sizeof hb);
                fo_header_init(&hb.h, FO_TYPE_HEARTBEAT, fo_nodecfg_self(&cfg), hb_seq++,
                               out.epoch, now);
                hb.role = out.role;
                hb.health = health_level;
                hb.flags = out.flags;
                hb.cycle = cycle;
                /* missed_deadlines and restarts are reported as events instead. */
                hb.echo_t_ns = echo_t;
                hb.echo_rx_ns = echo_rx;
                fo_udp_send(udp, cfg.peer_addr, cfg.port_heartbeat, &hb, sizeof hb);
                fo_udp_send(udp, cfg.rig_addr, cfg.port_monitor, &hb, sizeof hb);
            }
            if (iogw && fo_conn_pulse(iogw, FO_CODE_OUTPUT,
                                      fo_output_value(out.output_enabled, out.epoch)) != 0)
                fo_conn_drop(&iogw);
            if (fo_conn_get(&health, cfg.node_id, "health") &&
                fo_conn_pulse(health, FO_CODE_ALIVE, FO_PROC_REDUNDANCY) != 0)
                fo_conn_drop(&health);
            break;
        }

        case FO_CODE_FAULT_HANG:
            for (;;)
                fo_sleep_ms(1000);
        case FO_CODE_FAULT_CRASH:
            return 3;
        }
    }
}
