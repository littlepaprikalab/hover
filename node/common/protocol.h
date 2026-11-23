/*
 * hover wire protocol: the binary packets exchanged between nodes and the rig.
 * Byte-for-byte spec: docs/03-interfaces.md. Python twin: rig/rig/protocol.py.
 *
 * All packets are little-endian and fixed size. Each is a packed struct whose
 * size is checked at compile time; send with sendto(&pkt, sizeof pkt) and
 * receive with fo_decode_*(), which validates before copying.
 */
#ifndef HOVER_PROTOCOL_H
#define HOVER_PROTOCOL_H

#include <stddef.h>
#include <stdint.h>

#if !defined(__BYTE_ORDER__) || __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "the hover wire format is little-endian; this host is not"
#endif

#define FO_MAGIC_0 'F'
#define FO_MAGIC_1 'O'
#define FO_VERSION 1u
#define FO_APP_MAX 64u

/* Default ports (docs/03); real values come from the node config. */
#define FO_PORT_HEARTBEAT 47001u /* node <- peer heartbeats */
#define FO_PORT_PLANT_IN  47002u /* node <- sensor readings, command results */
#define FO_PORT_COMMAND   47003u /* rig  <- commands */
#define FO_PORT_FAULT     47004u /* node <- fault commands (JSON) */
#define FO_PORT_MONITOR   47005u /* rig  <- heartbeat copies */
#define FO_PORT_EVENTS    47006u /* rig  <- node events (JSON) */

/* Value of last_accept_age_ms before any command has been accepted. */
#define FO_NO_ACCEPT_YET UINT32_C(0xFFFFFFFF)

enum fo_type {
    FO_TYPE_HEARTBEAT      = 1,
    FO_TYPE_SENSOR         = 2,
    FO_TYPE_COMMAND        = 3,
    FO_TYPE_COMMAND_RESULT = 4,
};

enum fo_sender {
    FO_SENDER_RIG    = 0,
    FO_SENDER_NODE_A = 1,
    FO_SENDER_NODE_B = 2,
};

enum fo_role {
    FO_ROLE_BOOT     = 0,
    FO_ROLE_STANDBY  = 1,
    FO_ROLE_PRIMARY  = 2,
    FO_ROLE_YIELDING = 3,
    FO_ROLE_HALTED   = 4,
};

enum fo_health {
    FO_HEALTH_OK       = 0,
    FO_HEALTH_DEGRADED = 1,
    /* 2 is reserved and unused */
    FO_HEALTH_YIELD    = 3,
};

enum fo_hb_flag {
    FO_HB_NO_STANDBY     = 1u << 0,
    FO_HB_PEER_LINK_LOST = 1u << 1,
    FO_HB_OUTPUT_ENABLED = 1u << 2,
};

enum fo_cmd_result {
    FO_CMD_ACCEPTED             = 0,
    FO_CMD_REJECTED_STALE_EPOCH = 1,
    FO_CMD_REJECTED_NOT_OWNER   = 2,
    FO_CMD_REJECTED_CRASHED     = 3,
};

/* Owner field in SENSOR and COMMAND_RESULT uses the sender ids: 0 means none. */

typedef struct __attribute__((packed)) {
    char     magic[2];
    uint8_t  version;
    uint8_t  type;
    uint8_t  sender;
    uint8_t  flags;
    uint16_t reserved;
    uint32_t seq;
    uint32_t epoch;
    uint64_t t_mono_ns;
} fo_header_t;

typedef struct __attribute__((packed)) {
    fo_header_t h; /* h.epoch: sender's current epoch, 0 if never held one */
    uint8_t  role;
    uint8_t  health;
    uint8_t  flags;
    uint8_t  reserved0;
    uint32_t cycle;
    uint32_t missed_deadlines;
    uint16_t restarts;
    uint16_t reserved1;
    uint64_t echo_t_ns;
    uint64_t echo_rx_ns;
} fo_heartbeat_t;

typedef struct __attribute__((packed)) {
    fo_header_t h; /* h.epoch: plant's current epoch */
    uint32_t plant_cycle;
    uint8_t  owner;
    uint8_t  crashed;
    uint16_t app_len;
    uint32_t last_accept_age_ms;
    uint8_t  app[FO_APP_MAX];
} fo_sensor_t;

typedef struct __attribute__((packed)) {
    fo_header_t h; /* h.epoch: sender's epoch */
    uint32_t cycle;
    uint32_t for_plant_cycle;
    uint16_t app_len;
    uint16_t reserved;
    uint8_t  app[FO_APP_MAX];
} fo_command_t;

typedef struct __attribute__((packed)) {
    fo_header_t h; /* h.epoch: plant's current epoch */
    uint8_t  result;
    uint8_t  owner;
    uint16_t reserved;
    uint32_t current_epoch;
    uint32_t cmd_seq;
} fo_command_result_t;

_Static_assert(sizeof(fo_header_t) == 24, "header is 24 bytes");
_Static_assert(sizeof(fo_heartbeat_t) == 56, "HEARTBEAT is 56 bytes");
_Static_assert(sizeof(fo_sensor_t) == 100, "SENSOR is 100 bytes");
_Static_assert(sizeof(fo_command_t) == 100, "COMMAND is 100 bytes");
_Static_assert(sizeof(fo_command_result_t) == 36, "COMMAND_RESULT is 36 bytes");

/* Why a received packet was dropped. Receivers count these per reason. */
enum fo_check {
    FO_OK = 0,
    FO_ERR_SHORT,   /* shorter than a header */
    FO_ERR_MAGIC,   /* not "FO" */
    FO_ERR_VERSION, /* not FO_VERSION */
    FO_ERR_TYPE,    /* unknown type, or not the type the caller expected */
    FO_ERR_SIZE,    /* length does not match the type's fixed size */
    FO_ERR_FIELD,   /* an enumerated field (sender, role, health, owner, result) has an unknown value */
    FO_ERR_APP_LEN, /* app_len larger than FO_APP_MAX */
};

/* Fills a header: magic, version, type, and the caller's values. */
void fo_header_init(fo_header_t *h, uint8_t type, uint8_t sender, uint32_t seq,
                    uint32_t epoch, uint64_t t_mono_ns);

/* Fixed size of a packet type in bytes, or 0 for an unknown type. */
size_t fo_packet_size(uint8_t type);

/* Validates header and length. On FO_OK, *type_out (if not NULL) is set. */
enum fo_check fo_check_packet(const void *buf, size_t len, uint8_t *type_out);

/* Validate a received buffer as the given type and copy it into *out. */
enum fo_check fo_decode_heartbeat(const void *buf, size_t len, fo_heartbeat_t *out);
enum fo_check fo_decode_sensor(const void *buf, size_t len, fo_sensor_t *out);
enum fo_check fo_decode_command(const void *buf, size_t len, fo_command_t *out);
enum fo_check fo_decode_command_result(const void *buf, size_t len,
                                       fo_command_result_t *out);

/* Short, stable name for a check result, for logs. */
const char *fo_check_name(enum fo_check c);

#endif
