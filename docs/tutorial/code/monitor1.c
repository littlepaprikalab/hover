/*
 * monitor1: stage 1 of the tutorial. Registers a named channel and prints
 * the check-in pulses that arrive on it. Start it, then start ./worker by
 * hand from a second shell.
 *
 * Part of the tutorial "A self-healing process on QNX 8.0" (../README.md).
 */
#include <errno.h>
#include <stdio.h>

#include <sys/dispatch.h>
#include <sys/neutrino.h>

#include "selfheal.h"

int main(void)
{
    /* One line at a time, even into a file or a pipe. */
    setvbuf(stdout, NULL, _IOLBF, 0);

    /* Our channel, registered as /dev/name/local/selfheal-monitor. */
    name_attach_t *att = name_attach(NULL, SERVICE, 0);
    if (!att) {
        perror("monitor: name_attach");
        return 1;
    }
    printf("monitor: waiting for check-ins on %s\n", SERVICE);

    for (;;) {
        union {
            struct _pulse pulse;
            uint16_t type;
        } msg;
        rcvid_t rcvid = MsgReceive(att->chid, &msg, sizeof msg, NULL);

        if (rcvid == -1) {
            if (errno == EINTR)
                continue;
            perror("monitor: MsgReceive");
            return 1;
        }
        if (rcvid > 0) { /* a message: this example only uses pulses */
            MsgError(rcvid, ENOSYS);
            continue;
        }
        if (msg.pulse.code == _PULSE_CODE_DISCONNECT) {
            /* A worker closed its connection or died: free our side. */
            printf("monitor: a worker disconnected\n");
            ConnectDetach(msg.pulse.scoid);
            continue;
        }
        if (msg.pulse.code == CODE_CHECKIN) {
            int cycle = msg.pulse.value.sival_int; /* what the worker sent */
            if (cycle == 1 || cycle % 50 == 0)
                printf("monitor: check-in, cycle %d\n", cycle);
        }
    }
}
