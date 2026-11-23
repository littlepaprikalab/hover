/* Time, UDP and process helpers. Plain POSIX, used by both glues. */
#ifndef HOVER_UTIL_H
#define HOVER_UTIL_H

#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

/* CLOCK_MONOTONIC in nanoseconds. */
uint64_t fo_now_ns(void);
void fo_sleep_ms(uint32_t ms);

/* Non-blocking UDP socket bound to ip:port (port 0 = any). -1 on error. */
int fo_udp_open(const char *ip, uint16_t port);
int fo_udp_send(int fd, const char *ip, uint16_t port, const void *buf, size_t len);
/* Returns bytes received, 0 if nothing is waiting, -1 on error. The sender's
 * address is written to from_ip/from_port when they are not NULL. */
ssize_t fo_udp_recv(int fd, void *buf, size_t cap, char *from_ip, size_t ip_cap,
                    uint16_t *from_port);

/* Start a child process; returns its pid or -1. */
pid_t fo_spawn(const char *path, char *const argv[]);
/* Returns the pid of an exited child (reaped), 0 if none, -1 if no children. */
pid_t fo_reap(void);

#endif
