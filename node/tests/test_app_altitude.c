/*
 * Altitude app in closed loop with a small copy of the rig's plant model
 * (docs/02: 1.5 kg, drag 0.5, 1 ms steps, command hold then failsafe).
 */
#include "app.h"
#include "test.h"

#include <math.h>
#include <string.h>

#define CYCLE_MS 20
#define HOLD_MS  25

typedef struct {
    double z, v, thrust, gust;
    int last_cmd_ms;
} plant_t;

static void plant_step_ms(plant_t *p, int t_ms)
{
    double u = (t_ms - p->last_cmd_ms <= HOLD_MS) ? p->thrust : 0.0;
    double a = (u - 1.5 * 9.81 - 0.5 * p->v + p->gust) / 1.5;
    p->v += a * 0.001;
    p->z += p->v * 0.001;
}

static int command(plant_t *p, int t_ms)
{
    uint8_t in[8], out[8];
    uint16_t out_len = 0;
    int32_t z_mm = (int32_t)lround(p->z * 1000), v_mm = (int32_t)lround(p->v * 1000);
    uint32_t thrust_mn;

    memcpy(in, &z_mm, 4);
    memcpy(in + 4, &v_mm, 4);
    if (app_step(in, 8, out, sizeof out, &out_len, CYCLE_MS) != 0 || out_len != 4)
        return -1;
    memcpy(&thrust_mn, out, 4);
    p->thrust = thrust_mn / 1000.0;
    p->last_cmd_ms = t_ms;
    return 0;
}

/* Fly from start_ms to end_ms; cycles in [gap_from, gap_to) send nothing. */
static void fly(plant_t *p, int start_ms, int end_ms, int gap_from, int gap_to, double *min_z)
{
    for (int t = start_ms; t < end_ms; t++) {
        if (t % CYCLE_MS == 0 && !(t >= gap_from && t < gap_to))
            CHECK_EQ_LL(command(p, t), 0);
        plant_step_ms(p, t);
        if (min_z && p->z < *min_z)
            *min_z = p->z;
    }
}

static void test_climbs_to_target_without_much_overshoot(void)
{
    plant_t p = {.z = 9.5, .last_cmd_ms = -1000};
    double max_z = 0;

    app_init();
    for (int t = 0; t < 8000; t++) {
        if (t % CYCLE_MS == 0)
            command(&p, t);
        plant_step_ms(&p, t);
        if (p.z > max_z)
            max_z = p.z;
    }
    CHECK(fabs(p.z - 10.0) < 0.01);
    CHECK(max_z < 10.06);
}

static void test_steady_gust_is_trimmed_out_by_the_integral(void)
{
    plant_t p = {.z = 10.0, .gust = 0.3, .last_cmd_ms = -1000};

    app_init();
    fly(&p, 0, 15000, 0, 0, NULL);
    CHECK(fabs(p.z - 10.0) < 0.01);
}

static void test_three_missed_cycles_cost_centimetres_and_recover(void)
{
    plant_t p = {.z = 10.0, .last_cmd_ms = -1000};
    double min_z = 10.0;

    app_init();
    fly(&p, 0, 2000, 0, 0, NULL);
    fly(&p, 2000, 6000, 2000, 2060, &min_z); /* about a detected takeover's gap */
    CHECK(10.0 - min_z < 0.06); /* about 5 cm: the drone is falling when commands resume */
    CHECK(fabs(p.z - 10.0) < 0.01);
}

static void test_output_is_clamped_to_the_motor_range(void)
{
    uint8_t in[8], out[4];
    uint16_t out_len;
    int32_t z_mm, v_mm = 0;
    uint32_t thrust_mn;

    app_init();
    z_mm = 0; /* far below target: full thrust */
    memcpy(in, &z_mm, 4);
    memcpy(in + 4, &v_mm, 4);
    CHECK_EQ_LL(app_step(in, 8, out, sizeof out, &out_len, CYCLE_MS), 0);
    memcpy(&thrust_mn, out, 4);
    CHECK_EQ_LL(thrust_mn, 30000);

    app_init();
    z_mm = 20000; /* far above target: motors off */
    memcpy(in, &z_mm, 4);
    CHECK_EQ_LL(app_step(in, 8, out, sizeof out, &out_len, CYCLE_MS), 0);
    memcpy(&thrust_mn, out, 4);
    CHECK_EQ_LL(thrust_mn, 0);
}

static void test_malformed_input_is_rejected(void)
{
    uint8_t in[8] = {0}, out[4];
    uint16_t out_len = 9;

    CHECK_EQ_LL(app_step(in, 4, out, sizeof out, &out_len, CYCLE_MS), -1);
    CHECK_EQ_LL(out_len, 0);
    CHECK_EQ_LL(app_step(in, 8, out, 2, &out_len, CYCLE_MS), -1);
}

int main(void)
{
    test_climbs_to_target_without_much_overshoot();
    test_steady_gust_is_trimmed_out_by_the_integral();
    test_three_missed_cycles_cost_centimetres_and_recover();
    test_output_is_clamped_to_the_motor_range();
    test_malformed_input_is_rejected();
    return TEST_RESULT();
}
