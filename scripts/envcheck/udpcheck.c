/*
 * M0 environment check (docs/07): a hello-world built with qcc, and a UDP tool, because the
 * QNX image has no nc. Used by scripts/check_env.sh; not part of the node software.
 *
 *   udpcheck hello                       print the OS name and release
 *   udpcheck send <ip> <port> <text>     send one datagram
 *   udpcheck recv <port> <timeout_ms>    print the first datagram received, or exit 1
 */
#define _POSIX_C_SOURCE 200809L
#include <arpa/inet.h>
#include <netinet/in.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/utsname.h>
#include <unistd.h>

static int usage(void)
{
    fprintf(stderr, "usage: udpcheck hello | send <ip> <port> <text> | recv <port> <timeout_ms>\n");
    return 2;
}

int main(int argc, char **argv)
{
    if (argc >= 2 && strcmp(argv[1], "hello") == 0) {
        struct utsname u;
        if (uname(&u) != 0) return 1;
        printf("hello from %s %s on %s\n", u.sysname, u.release, u.nodename);
        return 0;
    }
    if (argc == 5 && strcmp(argv[1], "send") == 0) {
        struct sockaddr_in to = {.sin_family = AF_INET, .sin_port = htons((unsigned short)atoi(argv[3]))};
        if (inet_pton(AF_INET, argv[2], &to.sin_addr) != 1) return usage();
        int fd = socket(AF_INET, SOCK_DGRAM, 0);
        if (fd < 0) { perror("socket"); return 1; }
        if (sendto(fd, argv[4], strlen(argv[4]), 0, (struct sockaddr *)&to, sizeof to) < 0) {
            perror("sendto");
            return 1;
        }
        return 0;
    }
    if (argc == 4 && strcmp(argv[1], "recv") == 0) {
        struct sockaddr_in me = {.sin_family = AF_INET, .sin_port = htons((unsigned short)atoi(argv[2])),
                                 .sin_addr.s_addr = htonl(INADDR_ANY)};
        int fd = socket(AF_INET, SOCK_DGRAM, 0);
        if (fd < 0 || bind(fd, (struct sockaddr *)&me, sizeof me) != 0) { perror("bind"); return 1; }
        struct pollfd p = {.fd = fd, .events = POLLIN};
        if (poll(&p, 1, atoi(argv[3])) != 1) return 1;
        char buf[512];
        ssize_t n = recv(fd, buf, sizeof buf - 1, 0);
        if (n < 0) return 1;
        buf[n] = '\0';
        printf("%s\n", buf);
        return 0;
    }
    return usage();
}
