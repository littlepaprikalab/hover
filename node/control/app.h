/*
 * The application interface: the kit boundary (docs/02, "Application
 * interface"). The kit moves opaque payloads; only the app and the rig's
 * plant model interpret them. A second app is a second file implementing
 * these two functions.
 */
#ifndef HOVER_APP_H
#define HOVER_APP_H

#include <stdint.h>

/* Reset the app's state (called at control start). */
void app_init(void);

/*
 * Compute this cycle's output from the latest input. dt_ms is the cycle
 * period. On success writes up to `out_cap` bytes to `out`, sets *out_len
 * and returns 0. Returns -1 for a malformed input; *out_len is then 0.
 */
int app_step(const uint8_t *in, uint16_t in_len, uint8_t *out, uint16_t out_cap,
             uint16_t *out_len, uint32_t dt_ms);

#endif
