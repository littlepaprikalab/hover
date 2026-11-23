/*
 * Wire protocol tests: packet sizes, encoding against the golden bytes in
 * tests/protocol_vectors.txt (shared with the Python rig), decoding, and
 * every rejection reason. Run from node/ (make HOST=linux test does).
 */
#include "protocol.h"
#include "test.h"

#include <stdlib.h>
#include <string.h>

#define VECTORS "tests/protocol_vectors.txt"

/* Loads the hex for `name` from the vectors file into buf. Returns length or 0. */
static size_t load_vector(const char *name, uint8_t *buf, size_t cap)
{
    FILE *f = fopen(VECTORS, "r");
    char line[1024];
    size_t n = 0;

    if (!f) {
        fprintf(stderr, "cannot open %s\n", VECTORS);
        return 0;
    }
    while (fgets(line, sizeof line, f)) {
        size_t name_len = strlen(name);
        if (line[0] == '#' || strncmp(line, name, name_len) != 0 || line[name_len] != ' ')
            continue;
        const char *p = line + name_len + 1;
        while (p[0] && p[1] && p[0] != '\n' && n < cap) {
            char byte[3] = {p[0], p[1], 0};
            buf[n++] = (uint8_t)strtoul(byte, NULL, 16);
            p += 2;
        }
        break;
    }
    fclose(f);
    return n;
}

static void check_bytes(const char *name, const void *pkt, size_t size)
{
    uint8_t golden[256];
    size_t n = load_vector(name, golden, sizeof golden);

    CHECK_EQ_LL(n, size);
    CHECK(n == size && memcmp(golden, pkt, size) == 0);
}

static void test_sizes(void)
{
    CHECK_EQ_LL(fo_packet_size(FO_TYPE_HEARTBEAT), 56);
    CHECK_EQ_LL(fo_packet_size(FO_TYPE_SENSOR), 100);
    CHECK_EQ_LL(fo_packet_size(FO_TYPE_COMMAND), 100);
    CHECK_EQ_LL(fo_packet_size(FO_TYPE_COMMAND_RESULT), 36);
    CHECK_EQ_LL(fo_packet_size(0), 0);
    CHECK_EQ_LL(fo_packet_size(5), 0);
}

static void test_heartbeat(void)
{
    fo_heartbeat_t hb, back;
    uint8_t raw[256];

    memset(&hb, 0, sizeof hb);
    fo_header_init(&hb.h, FO_TYPE_HEARTBEAT, FO_SENDER_NODE_A, 7, 3,
                   UINT64_C(0x0102030405060708));
    hb.role = FO_ROLE_PRIMARY;
    hb.health = FO_HEALTH_OK;
    hb.flags = FO_HB_OUTPUT_ENABLED;
    hb.cycle = 1234;
    hb.missed_deadlines = 5;
    hb.restarts = 2;
    hb.echo_t_ns = UINT64_C(0x1111111111111111);
    hb.echo_rx_ns = UINT64_C(0x2222222222222222);
    check_bytes("heartbeat", &hb, sizeof hb);

    size_t n = load_vector("heartbeat", raw, sizeof raw);
    CHECK_EQ_LL(fo_decode_heartbeat(raw, n, &back), FO_OK);
    CHECK_EQ_LL(back.h.sender, FO_SENDER_NODE_A);
    CHECK_EQ_LL(back.h.seq, 7);
    CHECK_EQ_LL(back.h.epoch, 3);
    CHECK(back.h.t_mono_ns == UINT64_C(0x0102030405060708));
    CHECK_EQ_LL(back.role, FO_ROLE_PRIMARY);
    CHECK_EQ_LL(back.flags, FO_HB_OUTPUT_ENABLED);
    CHECK_EQ_LL(back.cycle, 1234);
    CHECK_EQ_LL(back.missed_deadlines, 5);
    CHECK_EQ_LL(back.restarts, 2);
    CHECK(back.echo_t_ns == UINT64_C(0x1111111111111111));
    CHECK(back.echo_rx_ns == UINT64_C(0x2222222222222222));
}

static void test_sensor(void)
{
    fo_sensor_t s, back;
    uint8_t raw[256];
    int32_t altitude_mm = 10000, vspeed_mm_s = -25, got;

    memset(&s, 0, sizeof s);
    fo_header_init(&s.h, FO_TYPE_SENSOR, FO_SENDER_RIG, 42, 3, 1000);
    s.plant_cycle = 99;
    s.owner = FO_SENDER_NODE_A;
    s.crashed = 0;
    s.app_len = 8;
    s.last_accept_age_ms = 17;
    memcpy(s.app, &altitude_mm, 4);
    memcpy(s.app + 4, &vspeed_mm_s, 4);
    check_bytes("sensor", &s, sizeof s);

    size_t n = load_vector("sensor", raw, sizeof raw);
    CHECK_EQ_LL(fo_decode_sensor(raw, n, &back), FO_OK);
    CHECK_EQ_LL(back.h.seq, 42);
    CHECK_EQ_LL(back.plant_cycle, 99);
    CHECK_EQ_LL(back.owner, FO_SENDER_NODE_A);
    CHECK_EQ_LL(back.app_len, 8);
    CHECK_EQ_LL(back.last_accept_age_ms, 17);
    memcpy(&got, back.app + 4, 4);
    CHECK_EQ_LL(got, -25);
}

static void test_command(void)
{
    fo_command_t c, back;
    uint8_t raw[256];
    uint32_t thrust_mN = 14715, got;

    memset(&c, 0, sizeof c);
    fo_header_init(&c.h, FO_TYPE_COMMAND, FO_SENDER_NODE_B, 8, 4, 2000);
    c.cycle = 500;
    c.for_plant_cycle = 98;
    c.app_len = 4;
    memcpy(c.app, &thrust_mN, 4);
    check_bytes("command", &c, sizeof c);

    size_t n = load_vector("command", raw, sizeof raw);
    CHECK_EQ_LL(fo_decode_command(raw, n, &back), FO_OK);
    CHECK_EQ_LL(back.h.sender, FO_SENDER_NODE_B);
    CHECK_EQ_LL(back.h.epoch, 4);
    CHECK_EQ_LL(back.cycle, 500);
    CHECK_EQ_LL(back.for_plant_cycle, 98);
    memcpy(&got, back.app, 4);
    CHECK_EQ_LL(got, 14715);
}

static void test_command_result(void)
{
    fo_command_result_t r, back;
    uint8_t raw[256];

    memset(&r, 0, sizeof r);
    fo_header_init(&r.h, FO_TYPE_COMMAND_RESULT, FO_SENDER_RIG, 9, 4, 3000);
    r.result = FO_CMD_REJECTED_STALE_EPOCH;
    r.owner = FO_SENDER_NODE_B;
    r.current_epoch = 4;
    r.cmd_seq = 77;
    check_bytes("command_result", &r, sizeof r);

    size_t n = load_vector("command_result", raw, sizeof raw);
    CHECK_EQ_LL(fo_decode_command_result(raw, n, &back), FO_OK);
    CHECK_EQ_LL(back.result, FO_CMD_REJECTED_STALE_EPOCH);
    CHECK_EQ_LL(back.current_epoch, 4);
    CHECK_EQ_LL(back.cmd_seq, 77);
}

static void test_rejections(void)
{
    uint8_t raw[256], bad[256];
    size_t n = load_vector("heartbeat", raw, sizeof raw);
    fo_heartbeat_t hb;
    fo_sensor_t s;
    fo_command_t c;
    uint8_t type = 0;

    CHECK_EQ_LL(fo_check_packet(raw, n, &type), FO_OK);
    CHECK_EQ_LL(type, FO_TYPE_HEARTBEAT);
    CHECK_EQ_LL(fo_check_packet(raw, 10, NULL), FO_ERR_SHORT);
    CHECK_EQ_LL(fo_check_packet(raw, n - 1, NULL), FO_ERR_SIZE);

    memcpy(bad, raw, n);
    bad[0] = 'X';
    CHECK_EQ_LL(fo_check_packet(bad, n, NULL), FO_ERR_MAGIC);

    memcpy(bad, raw, n);
    bad[2] = 2; /* version */
    CHECK_EQ_LL(fo_check_packet(bad, n, NULL), FO_ERR_VERSION);

    memcpy(bad, raw, n);
    bad[3] = 9; /* type */
    CHECK_EQ_LL(fo_check_packet(bad, n, NULL), FO_ERR_TYPE);

    /* A valid packet of another type is rejected by a typed decoder as TYPE. */
    CHECK_EQ_LL(fo_decode_sensor(raw, n, &s), FO_ERR_TYPE);
    n = load_vector("sensor", raw, sizeof raw);
    CHECK_EQ_LL(fo_decode_heartbeat(raw, n, &hb), FO_ERR_TYPE);
    n = load_vector("command", raw, sizeof raw);
    CHECK_EQ_LL(fo_decode_sensor(raw, n, &s), FO_ERR_TYPE);

    /* app_len beyond the payload area. */
    memcpy(bad, raw, n);
    bad[32] = 65; /* COMMAND app_len low byte: header 24 + cycle 4 + for_plant_cycle 4 */
    CHECK_EQ_LL(fo_decode_command(bad, n, &c), FO_ERR_APP_LEN);

    /* Unknown values in enumerated fields. */
    memcpy(bad, raw, n);
    bad[4] = 3; /* sender */
    CHECK_EQ_LL(fo_decode_command(bad, n, &c), FO_ERR_FIELD);

    n = load_vector("heartbeat", raw, sizeof raw);
    memcpy(bad, raw, n);
    bad[24] = 5; /* role */
    CHECK_EQ_LL(fo_decode_heartbeat(bad, n, &hb), FO_ERR_FIELD);
    memcpy(bad, raw, n);
    bad[25] = 2; /* health 2 is reserved */
    CHECK_EQ_LL(fo_decode_heartbeat(bad, n, &hb), FO_ERR_FIELD);

    n = load_vector("sensor", raw, sizeof raw);
    memcpy(bad, raw, n);
    bad[28] = 3; /* owner: header 24 + plant_cycle 4 */
    CHECK_EQ_LL(fo_decode_sensor(bad, n, &s), FO_ERR_FIELD);

    fo_command_result_t r;
    n = load_vector("command_result", raw, sizeof raw);
    memcpy(bad, raw, n);
    bad[24] = 4; /* result */
    CHECK_EQ_LL(fo_decode_command_result(bad, n, &r), FO_ERR_FIELD);

    CHECK(strcmp(fo_check_name(FO_ERR_APP_LEN), "app_len") == 0);
    CHECK(strcmp(fo_check_name(FO_ERR_FIELD), "field") == 0);
}

int main(void)
{
    test_sizes();
    test_heartbeat();
    test_sensor();
    test_command();
    test_command_result();
    test_rejections();
    return TEST_RESULT();
}
