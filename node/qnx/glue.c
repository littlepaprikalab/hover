/*
 * QNX 8.0 glue: the node/common/ipc.h interface on QNX native IPC.
 *
 * This is the QNX-specific part of the kit (CLAUDE.md, rule 1). Every node
 * process talks only through these functions:
 *
 *   fo_loop_open     name_attach()   a named channel, /dev/name/local/hover-<node>-<name>
 *   fo_loop_add_timer timer_create() on CLOCK_MONOTONIC, delivering a SIGEV_PULSE
 *   fo_loop_add_fd   ionotify()      socket readiness as a pulse (event registered
 *                                    with MsgRegisterEvent(), as QNX 8.0 requires)
 *   fo_loop_wait     MsgReceive()    pulses and messages on the one channel
 *   fo_loop_reply    MsgReply()      the reply's status carries its length
 *   fo_conn_open     name_open()
 *   fo_conn_pulse    MsgSendPulse()
 *   fo_conn_call     MsgSend()       bounded by TimerTimeout() (SEND and REPLY states)
 *
 * Process priorities and spawning are in spawn.c.
 *
 * Checked against the QNX SDP 8.0 C Library Reference (qnx.com/developers/
 * docs/8.0): name_attach, name_open, MsgSendPulse, MsgSend, MsgReply,
 * MsgError, _msg_info, TimerTimeout, timer_create, ionotify,
 * MsgRegisterEvent, sigevent; and "Conforming to standards" for _QNX_SOURCE.
 *
 * Built with qcc (SDP 8.0.0, gcc_ntox86_64) and run on QNX 8.0 in QEMU since
 * Nov 23, 2026. What the reference left open was settled on the running
 * nodes (docs/06, "First QNX build"). node/posix/glue.c implements the same
 * interface for Linux local mode.
 */
#include <errno.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/iomsg.h>
#include <sys/neutrino.h>

#include "ipc.h"

#define MAX_FDS 8
/* Same bound as the Linux glue (docs/02, implementation notes): a hung
 * server must not stall the caller's 20 ms cycle. */
#define CALL_TIMEOUT_NS (10ull * 1000000ull)

/* Our pulse codes sit in the application range; kernel pulses are below it. */
#define PULSE_CODE(c) (_PULSE_CODE_MINAVAIL + (c))
_Static_assert(PULSE_CODE(FO_CODE_SOFT_RESET) <= _PULSE_CODE_MAXAVAIL,
               "fo_code values must fit the application pulse range");
/* Our message types sit above the reserved system range 0.._IO_MAX. */
_Static_assert((int)FO_MSG_GET_INPUT > (int)_IO_MAX, "message types must be above _IO_MAX");

struct fd_slot {
    int fd;
    int code;
    int ready; /* the condition was already true when re-armed: deliver now */
    struct sigevent ev;
};

struct fo_loop {
    name_attach_t *attach;
    int self_coid; /* connection to our own channel, for timer and ionotify pulses */
    int prio;      /* priority of those pulses */
    struct fd_slot fds[MAX_FDS];
    int nfds;
};

struct fo_conn {
    int coid;
};

typedef union {
    uint16_t type;
    struct _pulse pulse;
    uint8_t raw[FO_MSG_MAX];
} recv_buf_t;

static void channel_name(char node, const char *name, char *buf, size_t cap)
{
    snprintf(buf, cap, "hover-%c-%s", node, name);
}

/* The priority for the pulses the loop sets up: the thread's assigned
 * priority (sched_param: sched_priority, without inheritance). A received
 * pulse sets the receiving thread's priority, down as well as up (System
 * Architecture, "Priority inheritance and messages"), and
 * SIGEV_PULSE_PRIO_INHERIT means the process's initial priority (sigevent).
 * Health raises its own priority after it starts, so with INHERIT its own
 * tick would drop it back to its parent's priority every cycle. */
static int pulse_prio(void)
{
    struct sched_param sp;
    int policy;

    if (pthread_getschedparam(pthread_self(), &policy, &sp) != 0)
        return SIGEV_PULSE_PRIO_INHERIT;
    return sp.sched_priority;
}

fo_loop_t *fo_loop_open(char node, const char *name)
{
    char path[64];
    fo_loop_t *l = calloc(1, sizeof *l);

    if (!l)
        return NULL;
    channel_name(node, name, path, sizeof path);
    /* NULL dispatch: name_attach() creates the channel, with
     * _NTO_CHF_DISCONNECT, _NTO_CHF_UNBLOCK and _NTO_CHF_COID_DISCONNECT, so
     * fo_loop_wait() handles the resulting pulses. The channel is public, which
     * needs PROCMGR_AID_PUBLIC_CHANNEL; sys/procmgr.h allows it to root and
     * non-root by default. Verified on the QEMU image: every process attaches
     * and appears in /dev/name/local. */
    l->attach = name_attach(NULL, path, 0);
    if (!l->attach) {
        fprintf(stderr, "name_attach(%s): %s\n", path, strerror(errno));
        free(l);
        return NULL;
    }
    l->self_coid = ConnectAttach(0, 0, l->attach->chid, _NTO_SIDE_CHANNEL, 0);
    if (l->self_coid == -1) {
        fprintf(stderr, "ConnectAttach: %s\n", strerror(errno));
        name_detach(l->attach, 0);
        free(l);
        return NULL;
    }
    l->prio = pulse_prio();
    return l;
}

int fo_loop_add_timer(fo_loop_t *l, uint32_t period_ms, int code)
{
    struct sigevent ev;
    struct itimerspec it;
    timer_t id;

    SIGEV_PULSE_INIT(&ev, l->self_coid, l->prio, PULSE_CODE(code), 0);
    if (timer_create(CLOCK_MONOTONIC, &ev, &id) == -1)
        return -1;
    it.it_value.tv_sec = period_ms / 1000;
    it.it_value.tv_nsec = (long)(period_ms % 1000) * 1000000L;
    it.it_interval = it.it_value;
    return timer_settime(id, 0, &it, NULL);
}

static struct fd_slot *find_fd(fo_loop_t *l, int fd)
{
    for (int i = 0; i < l->nfds; i++)
        if (l->fds[i].fd == fd)
            return &l->fds[i];
    return NULL;
}

int fo_loop_rearm(fo_loop_t *l, int fd)
{
    struct fd_slot *s = find_fd(l, fd);

    if (!s)
        return -1;
    /* POLLARM arms only if no condition is met; if input is already
     * waiting it arms nothing and reports the condition, so we deliver
     * that as a pulse ourselves. Arms are one-shot: the caller re-arms
     * after each drain. */
    int r = ionotify(fd, _NOTIFY_ACTION_POLLARM, _NOTIFY_COND_INPUT, &s->ev);
    if (r == -1)
        return -1;
    if (r & _NOTIFY_COND_INPUT)
        s->ready = 1;
    return 0;
}

int fo_loop_add_fd(fo_loop_t *l, int fd, int code)
{
    if (l->nfds >= MAX_FDS)
        return -1;
    struct fd_slot *s = &l->fds[l->nfds];
    s->fd = fd;
    s->code = code;
    s->ready = 0;
    SIGEV_PULSE_INIT(&s->ev, l->self_coid, l->prio, PULSE_CODE(code), fd);
    /* QNX 8.0: an event delivered by a server must be registered first,
     * against the fd passed to ionotify(). Not updateable: the fd is told by
     * the pulse code, so io-sock has nothing to fill in. Verified on the QEMU
     * image: io-sock delivers these pulses, with the value unchanged, with or
     * without SIGEV_MAKE_UPDATEABLE. */
    if (MsgRegisterEvent(&s->ev, fd) == -1) {
        fprintf(stderr, "MsgRegisterEvent(fd %d): %s\n", fd, strerror(errno));
        return -1;
    }
    l->nfds++;
    return fo_loop_rearm(l, fd);
}

int fo_loop_wait(fo_loop_t *l, fo_input_t *in)
{
    recv_buf_t msg;
    struct _msg_info info;

    /* Input found waiting at re-arm time comes first. */
    for (int i = 0; i < l->nfds; i++)
        if (l->fds[i].ready) {
            l->fds[i].ready = 0;
            in->kind = FO_IN_PULSE;
            in->code = l->fds[i].code;
            in->value = l->fds[i].fd;
            return 0;
        }

    for (;;) {
        rcvid_t rcvid = MsgReceive(l->attach->chid, &msg, sizeof msg, &info);
        if (rcvid == -1) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        if (rcvid == 0) { /* a pulse */
            if (msg.pulse.code == _PULSE_CODE_DISCONNECT) {
                /* A client closed all its connections or died. */
                ConnectDetach(msg.pulse.scoid);
                continue;
            }
            if (msg.pulse.code < _PULSE_CODE_MINAVAIL)
                continue; /* other kernel pulses (unblock, coid death): we reply at once anyway */
            in->kind = FO_IN_PULSE;
            in->code = msg.pulse.code - _PULSE_CODE_MINAVAIL;
            /* struct _pulse's value is a union sigval (sys/neutrino.h). */
            in->value = (int32_t)msg.pulse.value.sival_int;
            return 0;
        }
        if (msg.type <= _IO_MAX) {
            /* A system message: refuse it, as the name_attach() example does.
             * name_open() of a local name sends none (checked on the QEMU
             * image: no system message over two full suites of opens). */
            MsgError(rcvid, ENOSYS);
            continue;
        }
        size_t len = info.msglen > 0 ? (size_t)info.msglen : 0;
        in->kind = FO_IN_MSG;
        in->rcvid = (int64_t)rcvid;
        in->len = len < sizeof in->msg ? len : sizeof in->msg;
        memcpy(in->msg, msg.raw, in->len);
        return 0;
    }
}

int fo_loop_reply(fo_loop_t *l, int64_t rcvid, const void *data, size_t len)
{
    (void)l;
    /* MsgSend() returns the reply's status: use it for the length, as the
     * Linux glue does. */
    return MsgReply((rcvid_t)rcvid, (long)len, data, len) == -1 ? -1 : 0;
}

fo_conn_t *fo_conn_open(char node, const char *name)
{
    char path[64];

    channel_name(node, name, path, sizeof path);
    int coid = name_open(path, 0);
    if (coid == -1)
        return NULL; /* not there yet (starting or restarting) */
    fo_conn_t *c = malloc(sizeof *c);
    if (!c) {
        name_close(coid);
        return NULL;
    }
    c->coid = coid;
    return c;
}

int fo_conn_pulse(fo_conn_t *c, int code, int32_t value)
{
    /* -1: the calling thread's priority. The receiver runs at it while it
     * handles the pulse, and returns to its own with the next pulse from its
     * own loop (timer or socket). */
    return MsgSendPulse(c->coid, -1, PULSE_CODE(code), value) == -1 ? -1 : 0;
}

int fo_conn_call(fo_conn_t *c, const void *req, size_t len, void *reply, size_t cap)
{
    uint64_t timeout = CALL_TIMEOUT_NS;

    /* Bound both the SEND-blocked state (server busy or hung) and the
     * REPLY-blocked state. With _NTO_CHF_UNBLOCK on the server's channel a
     * REPLY-blocked timeout only asks the server to unblock us; our servers
     * reply in the same loop pass, so they never hold a message while hung.
     * The next kernel call must be the MsgSend(). */
    TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY, NULL, &timeout, NULL);
    long r = MsgSend(c->coid, req, len, reply, cap);
    return r < 0 ? -1 : (int)r;
}

void fo_conn_close(fo_conn_t *c)
{
    if (!c)
        return;
    name_close(c->coid);
    free(c);
}
