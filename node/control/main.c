/*
 * control: the application slot. Every cycle: get the latest input from
 * iogw, run the app, hand iogw the output, check in with health.
 *
 *   usage: control <node.conf>
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "app.h"
#include "emit.h"
#include "ipc.h"
#include "nodecfg.h"
#include "util.h"

int main(int argc, char **argv)
{
    fo_nodecfg_t cfg;
    char err[256];
    fo_input_t in;
    fo_conn_t *iogw = NULL, *health = NULL;
    uint32_t cycle = 0, delay_ms = 0;

    if (argc < 2 || fo_nodecfg_load(argv[1], &cfg, err, sizeof err) != 0) {
        fprintf(stderr, "control: %s\n", argc < 2 ? "usage: control <node.conf>" : err);
        return 2;
    }
    if (fo_crashloop_set(&cfg, "control")) {
        fo_sleep_ms(5);
        return 3; /* injected crash loop (docs/03, crash_loop) */
    }
    fo_loop_t *loop = fo_loop_open(cfg.node_id, "control");
    if (!loop || fo_loop_add_timer(loop, cfg.timing.cycle_ms, FO_CODE_TICK) != 0)
        return 1;
    app_init();

    for (;;) {
        if (fo_loop_wait(loop, &in) != 0 || in.kind != FO_IN_PULSE)
            continue;
        switch (in.code) {
        case FO_CODE_FAULT_DELAY:
            delay_ms = (uint32_t)in.value;
            continue;
        case FO_CODE_FAULT_CLEAR:
            delay_ms = 0;
            continue;
        case FO_CODE_FAULT_HANG:
            for (;;)
                fo_sleep_ms(1000); /* blocked, not spinning */
        case FO_CODE_FAULT_CRASH:
            return 3;
        case FO_CODE_TICK:
            break;
        default:
            continue;
        }

        uint64_t start = fo_now_ns();
        cycle++;
        if (delay_ms) {
            fo_sleep_ms(delay_ms);
            delay_ms = 0;
        }
        if (fo_conn_get(&iogw, cfg.node_id, "iogw")) {
            fo_msg_hdr_t req = {.type = FO_MSG_GET_INPUT};
            fo_input_reply_t input;
            if (fo_conn_call(iogw, &req, sizeof req, &input, sizeof input) !=
                (int)sizeof input) {
                fo_conn_drop(&iogw);
            } else if (input.valid) {
                fo_output_msg_t out = {.h = {.type = FO_MSG_PUT_OUTPUT},
                                       .cycle = cycle,
                                       .for_plant_cycle = input.plant_cycle};
                fo_output_reply_t ack;
                if (app_step(input.app, input.app_len, out.app, sizeof out.app, &out.app_len,
                             cfg.timing.cycle_ms) == 0 &&
                    fo_conn_call(iogw, &out, sizeof out, &ack, sizeof ack) < 0)
                    fo_conn_drop(&iogw);
            }
        }
        uint32_t elapsed_ms = (uint32_t)((fo_now_ns() - start) / 1000000u);
        if (fo_conn_get(&health, cfg.node_id, "health") &&
            fo_conn_pulse(health, FO_CODE_CHECKIN, fo_checkin_value(cycle, elapsed_ms)) != 0)
            fo_conn_drop(&health);
    }
}
