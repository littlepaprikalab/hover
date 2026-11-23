/*
 * Intra-node IPC: pulse codes, pulse value encodings and message formats
 * (docs/02, "How processes talk inside a node"), plus the glue interface
 * that node/qnx/ (channels, pulses, timers) and node/posix/ (local testing)
 * both implement.
 */
#ifndef HOVER_IPC_H
#define HOVER_IPC_H

#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

#include "protocol.h"

/* ----- pulse codes (the QNX glue offsets these into the user range) ---- */
enum fo_code {
    FO_CODE_TICK = 1,     /* own periodic timer */
    FO_CODE_SOCKET,       /* a UDP socket is readable; value = fd */
    FO_CODE_CHECKIN,      /* control -> health; value: fo_checkin_value() */
    FO_CODE_ALIVE,        /* redundancy, iogw -> health; value = fo_proc_id */
    FO_CODE_HEALTH,       /* health -> redundancy; value = health level */
    FO_CODE_OUTPUT,       /* redundancy -> iogw; value: fo_output_value() */
    FO_CODE_FAULT_DELAY,  /* faultd -> control; value = extra ms, next cycle only */
    FO_CODE_FAULT_HANG,   /* faultd -> a process: block forever */
    FO_CODE_FAULT_CRASH,  /* faultd -> a process: exit now */
    FO_CODE_FAULT_CLEAR,  /* faultd -> control: cancel a pending delay */
    FO_CODE_RECOVER,      /* faultd -> health */
    FO_CODE_SOFT_RESET,   /* faultd -> health */
};

static inline int32_t fo_checkin_value(uint32_t cycle, uint32_t elapsed_ms)
{
    if (elapsed_ms > 255)
        elapsed_ms = 255;
    return (int32_t)((cycle & 0xFFFFFFu) | (elapsed_ms << 24));
}
static inline uint32_t fo_checkin_cycle(int32_t v) { return (uint32_t)v & 0xFFFFFFu; }
static inline uint32_t fo_checkin_elapsed_ms(int32_t v) { return (uint32_t)v >> 24; }

static inline int32_t fo_output_value(int enabled, uint32_t epoch)
{
    return (int32_t)((enabled ? 0x80000000u : 0u) | (epoch & 0x7FFFFFFFu));
}
static inline int fo_output_enabled(int32_t v) { return ((uint32_t)v >> 31) != 0; }
static inline uint32_t fo_output_epoch(int32_t v) { return (uint32_t)v & 0x7FFFFFFFu; }

/* ----- messages (send/receive/reply), all served by iogw --------------- */
/* User message types start well above the QNX system range, 0.._IO_MAX
 * (0 to 511; QNX SDP 8.0, name_attach()). qnx/glue.c asserts this. */
enum fo_msg_type {
    FO_MSG_GET_INPUT = 0x4000, /* control: latest application input */
    FO_MSG_PUT_OUTPUT,         /* control: this cycle's application output */
    FO_MSG_GET_PLANT,          /* redundancy: plant witness and last reject */
};

typedef struct {
    uint16_t type;
    uint16_t reserved;
} fo_msg_hdr_t;

typedef struct {
    uint8_t valid;
    uint8_t reserved;
    uint16_t app_len;
    uint32_t plant_cycle;
    uint8_t app[FO_APP_MAX];
} fo_input_reply_t;

typedef struct {
    fo_msg_hdr_t h;
    uint32_t cycle;
    uint32_t for_plant_cycle;
    uint16_t app_len;
    uint16_t reserved;
    uint8_t app[FO_APP_MAX];
} fo_output_msg_t;

typedef struct {
    int32_t sent; /* 1 if forwarded to the plant, 0 if output is disabled */
} fo_output_reply_t;

typedef struct {
    uint8_t known;
    uint8_t owner;
    uint8_t reject_pending; /* a reject arrived since the last GET_PLANT */
    uint8_t reject_result;
    uint32_t epoch;
    uint32_t age_ms;
    uint32_t reject_epoch;
    uint8_t reject_owner;
    uint8_t reserved[3];
    uint64_t rx_ns;
} fo_plant_reply_t;

/* ----- glue interface ---------------------------------------------------- */

#define FO_MSG_MAX 256

typedef struct fo_loop fo_loop_t;
typedef struct fo_conn fo_conn_t;

enum fo_input_kind { FO_IN_PULSE = 1, FO_IN_MSG = 2 };

typedef struct {
    int kind;
    int code;      /* pulses */
    int32_t value; /* pulses */
    int64_t rcvid; /* messages: pass to fo_loop_reply() (wide enough for QNX rcvid_t) */
    size_t len;    /* messages */
    uint8_t msg[FO_MSG_MAX];
} fo_input_t;

/* Scheduling and process start (docs/02, "Node processes"). Priorities are
 * FIFO; 0 means "leave it as it is". The Linux glue ignores them. */

/* Run the calling thread at prio. Returns 0 or an errno value. Call it
 * before fo_loop_open(): the loop's own pulses carry the priority the
 * thread has then. */
int fo_sched_self(int prio);
/* Start a child process at prio. Returns its pid, or -1. */
pid_t fo_spawn(const char *path, char *const argv[], int prio);

/* The calling process's channel, registered under "<node>/<name>". */
fo_loop_t *fo_loop_open(char node, const char *name);
/* A periodic timer delivering pulse `code` every period_ms. */
int fo_loop_add_timer(fo_loop_t *loop, uint32_t period_ms, int code);
/* Deliver pulse `code` (value = fd) when fd is readable. After draining the
 * socket, call fo_loop_rearm(). */
int fo_loop_add_fd(fo_loop_t *loop, int fd, int code);
int fo_loop_rearm(fo_loop_t *loop, int fd);
/* Block until the next pulse or message. Returns 0, or -1 on error. */
int fo_loop_wait(fo_loop_t *loop, fo_input_t *in);
int fo_loop_reply(fo_loop_t *loop, int64_t rcvid, const void *data, size_t len);

/* A connection to another process's channel; NULL if it is not there yet. */
fo_conn_t *fo_conn_open(char node, const char *name);
int fo_conn_pulse(fo_conn_t *c, int code, int32_t value);
/* Send a message and wait for the reply. Returns the reply length or -1. */
int fo_conn_call(fo_conn_t *c, const void *req, size_t len, void *reply, size_t cap);
void fo_conn_close(fo_conn_t *c);

/* Connections are opened lazily and dropped on error, because the process at
 * the other end may be restarting. */
static inline fo_conn_t *fo_conn_get(fo_conn_t **c, char node, const char *name)
{
    if (!*c)
        *c = fo_conn_open(node, name);
    return *c;
}

static inline void fo_conn_drop(fo_conn_t **c)
{
    fo_conn_close(*c);
    *c = (fo_conn_t *)0;
}

#endif
