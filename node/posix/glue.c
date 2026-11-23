/*
 * Linux glue, for local testing only (CLAUDE.md, "Testing without QNX").
 * Implements the interface in common/ipc.h with what Linux has:
 *
 *   channel          AF_UNIX datagram socket at the abstract address
 *                    "hover-<node>-<name>"
 *   pulse            a small datagram, no reply
 *   send/reply       a datagram from the caller's auto-bound socket; the
 *                    reply goes back to that address, tagged with a sequence
 *   periodic timer   timerfd
 *   socket ready     poll()
 *
 * The QNX glue (node/qnx/) implements the same calls with native channels,
 * pulses, timers and MsgSend/MsgReceive/MsgReply.
 */
#define _GNU_SOURCE
#include "ipc.h"

#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/timerfd.h>
#include <sys/un.h>
#include <unistd.h>

#define MAX_FDS 8
#define MAX_PENDING 8
#define CALL_TIMEOUT_MS 10 /* local replies take microseconds; a hung server must not stall the caller's cycle */

enum { K_PULSE = 'P', K_MSG = 'M', K_REPLY = 'R' };

typedef struct {
    uint8_t kind;
    uint8_t reserved[3];
    int32_t code;  /* pulse code, or message/reply sequence */
    int32_t value; /* pulse value */
} wire_hdr_t;

struct fo_loop {
    int chan;
    struct pollfd pfd[MAX_FDS];
    int code[MAX_FDS];
    int is_timer[MAX_FDS];
    int n;
    int next; /* round-robin start, so one busy source cannot starve others */
    struct {
        struct sockaddr_un addr;
        socklen_t len;
        int32_t seq;
    } pending[MAX_PENDING];
    int next_rcvid;
};

struct fo_conn {
    int fd;
    struct sockaddr_un server;
    socklen_t server_len;
    int32_t seq;
};

static socklen_t abstract_addr(struct sockaddr_un *a, char node, const char *name)
{
    memset(a, 0, sizeof *a);
    a->sun_family = AF_UNIX;
    int n = snprintf(a->sun_path + 1, sizeof a->sun_path - 1, "hover-%c-%s", node, name);
    return (socklen_t)(offsetof(struct sockaddr_un, sun_path) + 1 + (size_t)n);
}

fo_loop_t *fo_loop_open(char node, const char *name)
{
    fo_loop_t *l = calloc(1, sizeof *l);
    struct sockaddr_un a;
    socklen_t len = abstract_addr(&a, node, name);

    if (!l)
        return NULL;
    l->chan = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    if (l->chan < 0 || bind(l->chan, (struct sockaddr *)&a, len) != 0) {
        perror("fo_loop_open");
        free(l);
        return NULL;
    }
    l->pfd[0].fd = l->chan;
    l->pfd[0].events = POLLIN;
    l->n = 1;
    return l;
}

static int add(fo_loop_t *l, int fd, int code, int is_timer)
{
    if (l->n >= MAX_FDS)
        return -1;
    l->pfd[l->n].fd = fd;
    l->pfd[l->n].events = POLLIN;
    l->code[l->n] = code;
    l->is_timer[l->n] = is_timer;
    l->n++;
    return 0;
}

int fo_loop_add_timer(fo_loop_t *l, uint32_t period_ms, int code)
{
    int fd = timerfd_create(CLOCK_MONOTONIC, TFD_CLOEXEC);
    struct itimerspec its = {
        .it_interval = {.tv_sec = period_ms / 1000, .tv_nsec = (long)(period_ms % 1000) * 1000000L},
    };

    its.it_value = its.it_interval;
    if (fd < 0 || timerfd_settime(fd, 0, &its, NULL) != 0)
        return -1;
    return add(l, fd, code, 1);
}

int fo_loop_add_fd(fo_loop_t *l, int fd, int code)
{
    return add(l, fd, code, 0);
}

int fo_loop_rearm(fo_loop_t *l, int fd)
{
    (void)l;
    (void)fd;
    return 0; /* poll() needs no re-arming */
}

static int read_channel(fo_loop_t *l, fo_input_t *in)
{
    uint8_t buf[sizeof(wire_hdr_t) + FO_MSG_MAX];
    struct sockaddr_un from;
    socklen_t from_len = sizeof from;
    ssize_t n = recvfrom(l->chan, buf, sizeof buf, 0, (struct sockaddr *)&from, &from_len);
    wire_hdr_t h;

    if (n < (ssize_t)sizeof h)
        return -1;
    memcpy(&h, buf, sizeof h);
    if (h.kind == K_PULSE) {
        in->kind = FO_IN_PULSE;
        in->code = h.code;
        in->value = h.value;
        return 0;
    }
    if (h.kind != K_MSG)
        return -1;
    int slot = l->next_rcvid++ % MAX_PENDING;
    l->pending[slot].addr = from;
    l->pending[slot].len = from_len;
    l->pending[slot].seq = h.code;
    in->kind = FO_IN_MSG;
    in->rcvid = slot;
    in->len = (size_t)n - sizeof h;
    memcpy(in->msg, buf + sizeof h, in->len);
    return 0;
}

int fo_loop_wait(fo_loop_t *l, fo_input_t *in)
{
    for (;;) {
        if (poll(l->pfd, (nfds_t)l->n, -1) < 0) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        for (int k = 0; k < l->n; k++) {
            int i = (l->next + k) % l->n;
            if (!(l->pfd[i].revents & POLLIN))
                continue;
            l->next = (i + 1) % l->n;
            if (i == 0) {
                if (read_channel(l, in) == 0)
                    return 0;
                continue;
            }
            in->kind = FO_IN_PULSE;
            in->code = l->code[i];
            if (l->is_timer[i]) {
                uint64_t expirations;
                if (read(l->pfd[i].fd, &expirations, sizeof expirations) < 0)
                    continue;
                in->value = (int32_t)expirations;
            } else {
                in->value = l->pfd[i].fd;
            }
            return 0;
        }
    }
}

int fo_loop_reply(fo_loop_t *l, int64_t rcvid, const void *data, size_t len)
{
    uint8_t buf[sizeof(wire_hdr_t) + FO_MSG_MAX];
    wire_hdr_t h = {.kind = K_REPLY};

    if (rcvid < 0 || rcvid >= MAX_PENDING || len > FO_MSG_MAX)
        return -1;
    h.code = l->pending[rcvid].seq;
    memcpy(buf, &h, sizeof h);
    memcpy(buf + sizeof h, data, len);
    return sendto(l->chan, buf, sizeof h + len, 0, (struct sockaddr *)&l->pending[rcvid].addr,
                  l->pending[rcvid].len) < 0
               ? -1
               : 0;
}

fo_conn_t *fo_conn_open(char node, const char *name)
{
    fo_conn_t *c = calloc(1, sizeof *c);
    sa_family_t family = AF_UNIX;

    if (!c)
        return NULL;
    c->server_len = abstract_addr(&c->server, node, name);
    c->fd = socket(AF_UNIX, SOCK_DGRAM | SOCK_CLOEXEC, 0);
    /* Auto-bind to a unique abstract address so the server can reply. */
    if (c->fd < 0 || bind(c->fd, (struct sockaddr *)&family, sizeof family) != 0 ||
        connect(c->fd, (struct sockaddr *)&c->server, c->server_len) != 0) {
        if (c->fd >= 0)
            close(c->fd);
        free(c);
        return NULL; /* the server is not there yet */
    }
    return c;
}

int fo_conn_pulse(fo_conn_t *c, int code, int32_t value)
{
    wire_hdr_t h = {.kind = K_PULSE, .code = code, .value = value};
    return send(c->fd, &h, sizeof h, MSG_DONTWAIT) == (ssize_t)sizeof h ? 0 : -1;
}

int fo_conn_call(fo_conn_t *c, const void *req, size_t len, void *reply, size_t cap)
{
    uint8_t buf[sizeof(wire_hdr_t) + FO_MSG_MAX];
    wire_hdr_t h = {.kind = K_MSG, .code = ++c->seq};
    struct pollfd p = {.fd = c->fd, .events = POLLIN};

    if (len > FO_MSG_MAX)
        return -1;
    memcpy(buf, &h, sizeof h);
    memcpy(buf + sizeof h, req, len);
    if (send(c->fd, buf, sizeof h + len, 0) < 0)
        return -1;
    while (poll(&p, 1, CALL_TIMEOUT_MS) > 0) {
        ssize_t n = recv(c->fd, buf, sizeof buf, 0);
        if (n < (ssize_t)sizeof h)
            return -1;
        memcpy(&h, buf, sizeof h);
        if (h.kind != K_REPLY || h.code != c->seq)
            continue; /* a late reply to an earlier call */
        size_t got = (size_t)n - sizeof h;
        if (got > cap)
            got = cap;
        memcpy(reply, buf + sizeof h, got);
        return (int)got;
    }
    return -1;
}

void fo_conn_close(fo_conn_t *c)
{
    if (c) {
        close(c->fd);
        free(c);
    }
}
