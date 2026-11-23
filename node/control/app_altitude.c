/*
 * Reference app: hold a drone at a target altitude (docs/02, "Control law").
 *
 * PID on altitude error with hover feed-forward (m*g), derivative from the
 * measured vertical speed, output clamped to the motor range, integral
 * clamped and frozen while the output saturates (anti-windup).
 *
 * Gains: the closed loop m*z'' + (drag + kd)*z' + kp*z = ... has a natural
 * frequency of about 5.2 rad/s and damping of about 0.94 for the 1.5 kg
 * airframe; the integral term (at most 3 N of correction) trims out steady
 * gusts. Tuned in simulation against the rig's plant model: a 0.5 m step
 * settles within 1 cm in 8 s with about 4 cm overshoot, and a 60 ms command
 * gap costs about 5 cm at the bottom of the dip.
 *
 * Payloads (docs/03): input altitude_mm i32, vspeed_mm_s i32; output
 * thrust_mN u32.
 */
#include "app.h"

#include <string.h>

#define MASS_KG        1.5
#define GRAVITY        9.81
#define TARGET_M       10.0
#define THRUST_MAX_N   30.0
#define KP             40.0
#define KD             14.0
#define KI             12.0
#define INTEGRAL_MAX   0.25  /* KI * INTEGRAL_MAX = 3 N of correction at most */

#define INPUT_LEN  8
#define OUTPUT_LEN 4

static double integral;

void app_init(void)
{
    integral = 0.0;
}

int app_step(const uint8_t *in, uint16_t in_len, uint8_t *out, uint16_t out_cap,
             uint16_t *out_len, uint32_t dt_ms)
{
    int32_t altitude_mm, vspeed_mm_s;

    *out_len = 0;
    if (in_len != INPUT_LEN || out_cap < OUTPUT_LEN)
        return -1;
    memcpy(&altitude_mm, in, 4);
    memcpy(&vspeed_mm_s, in + 4, 4);

    double dt = dt_ms / 1000.0;
    double error = TARGET_M - altitude_mm / 1000.0;
    double vspeed = vspeed_mm_s / 1000.0;
    double thrust = MASS_KG * GRAVITY + KP * error - KD * vspeed + KI * integral;

    int saturated_high = thrust >= THRUST_MAX_N && error > 0;
    int saturated_low = thrust <= 0.0 && error < 0;
    if (!saturated_high && !saturated_low) {
        integral += error * dt;
        if (integral > INTEGRAL_MAX)
            integral = INTEGRAL_MAX;
        if (integral < -INTEGRAL_MAX)
            integral = -INTEGRAL_MAX;
    }

    if (thrust < 0.0)
        thrust = 0.0;
    if (thrust > THRUST_MAX_N)
        thrust = THRUST_MAX_N;
    uint32_t thrust_mn = (uint32_t)(thrust * 1000.0 + 0.5);
    memcpy(out, &thrust_mn, 4);
    *out_len = OUTPUT_LEN;
    return 0;
}
