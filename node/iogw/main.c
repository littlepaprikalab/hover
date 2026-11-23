/*
 * iogw (I/O gateway): the only process that talks to the plant. Caches the
 * latest SENSOR packet and the last command reject, serves them to control
 * and redundancy, and forwards control's output as a COMMAND only while
 * redundancy keeps output enabled.
 *
 *   usage: iogw <node.conf>
 */
#include <stdio.h>
#include <string.h>

#include "health.h"
#include "ipc.h"
#include "nodecfg.h"
#include "protocol.h"
#include "util.h"

int main(int argc, char **argv)
{
    fo_nodecfg_t cfg;
    char err[256];
    fo_input_t in;
    fo_conn_t *health = NULL;
    fo_input_reply_t input = {0};
    fo_plant_reply_t plant = {0};
    int enabled = 0;
    uint32_t epoch = 0, seq = 0;
    uint64_t enabled_at = 0;

    if (argc < 2 || fo_nodecfg_load(argv[1], &cfg, err, sizeof err) != 0) {
        fprintf(stderr, "iogw: %s\n", argc < 2 ? "usage: iogw <node.conf>" : err);
        return 2;
    }
    if (fo_crashloop_set(&cfg, "iogw"))
        return 3;
    int udp = fo_udp_open(cfg.self_addr, cfg.port_plant_in);
    fo_loop_t *loop = fo_loop_open(cfg.node_id, "iogw");
    if (udp < 0 || !loop || fo_loop_add_timer(loop, cfg.timing.cycle_ms, FO_CODE_TICK) != 0 ||
        fo_loop_add_fd(loop, udp, FO_CODE_SOCKET) != 0) {
        fprintf(stderr, "iogw: cannot open %s:%u\n", cfg.self_addr, cfg.port_plant_in);
        return 1;
    }
    uint64_t enable_ttl = fo_ms_to_ns(cfg.timing.health_fresh_ms);

    for (;;) {
        if (fo_loop_wait(loop, &in) != 0)
            continue;
        uint64_t now = fo_now_ns();

        if (in.kind == FO_IN_MSG) {
            fo_msg_hdr_t hdr;
            if (in.len < sizeof hdr)
                continue;
            memcpy(&hdr, in.msg, sizeof hdr);
            if (hdr.type == FO_MSG_GET_INPUT) {
                fo_loop_reply(loop, in.rcvid, &input, sizeof input);
            } else if (hdr.type == FO_MSG_GET_PLANT) {
                fo_loop_reply(loop, in.rcvid, &plant, sizeof plant);
                plant.reject_pending = 0;
            } else if (hdr.type == FO_MSG_PUT_OUTPUT && in.len >= sizeof(fo_output_msg_t)) {
                fo_output_msg_t out;
                fo_output_reply_t ack = {0};
                memcpy(&out, in.msg, sizeof out);
                /* Output expires if redundancy stops refreshing it. */
                if (enabled && now - enabled_at <= enable_ttl && out.app_len <= FO_APP_MAX) {
                    fo_command_t cmd;
                    memset(&cmd, 0, sizeof cmd);
                    fo_header_init(&cmd.h, FO_TYPE_COMMAND, fo_nodecfg_self(&cfg), seq++, epoch,
                                   now);
                    cmd.cycle = out.cycle;
                    cmd.for_plant_cycle = out.for_plant_cycle;
                    cmd.app_len = out.app_len;
                    memcpy(cmd.app, out.app, out.app_len);
                    ack.sent = fo_udp_send(udp, cfg.rig_addr, cfg.port_command, &cmd,
                                           sizeof cmd) == 0;
                }
                fo_loop_reply(loop, in.rcvid, &ack, sizeof ack);
            }
            continue;
        }

        switch (in.code) {
        case FO_CODE_SOCKET: {
            uint8_t buf[256];
            ssize_t n;
            while ((n = fo_udp_recv(udp, buf, sizeof buf, NULL, 0, NULL)) > 0) {
                fo_sensor_t s;
                fo_command_result_t r;
                if (fo_decode_sensor(buf, (size_t)n, &s) == FO_OK) {
                    input.valid = 1;
                    input.plant_cycle = s.plant_cycle;
                    input.app_len = s.app_len;
                    memcpy(input.app, s.app, s.app_len);
                    plant.known = 1;
                    plant.epoch = s.h.epoch;
                    plant.owner = s.owner;
                    plant.age_ms = s.last_accept_age_ms;
                    plant.rx_ns = now;
                } else if (fo_decode_command_result(buf, (size_t)n, &r) == FO_OK &&
                           r.result != FO_CMD_ACCEPTED) {
                    plant.reject_pending = 1;
                    plant.reject_result = r.result;
                    plant.reject_epoch = r.current_epoch;
                    plant.reject_owner = r.owner;
                }
            }
            fo_loop_rearm(loop, udp);
            break;
        }
        case FO_CODE_OUTPUT:
            enabled = fo_output_enabled(in.value);
            epoch = fo_output_epoch(in.value);
            enabled_at = now;
            break;
        case FO_CODE_TICK:
            if (fo_conn_get(&health, cfg.node_id, "health") &&
                fo_conn_pulse(health, FO_CODE_ALIVE, FO_PROC_IOGW) != 0)
                fo_conn_drop(&health);
            break;
        case FO_CODE_FAULT_HANG:
            for (;;)
                fo_sleep_ms(1000);
        case FO_CODE_FAULT_CRASH:
            return 3;
        }
    }
}
