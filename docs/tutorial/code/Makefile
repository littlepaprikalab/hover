# Build the tutorial's programs for QNX 8.0 on x86_64 (QEMU).
#   source ~/qnx800/qnxsdp-env.sh    (once per shell: puts qcc on the path)
#   make
# monitor1, monitor2 and monitor3 are the tutorial's stages; monitor is the
# finished program.
CC       := qcc
CFLAGS   := -Vgcc_ntox86_64 -std=c11 -Wall -Wextra -Werror -O2
# _POSIX_C_SOURCE alone would hide the QNX extensions; _QNX_SOURCE adds them.
CPPFLAGS := -D_POSIX_C_SOURCE=200809L -D_QNX_SOURCE

PROGS := worker monitor1 monitor2 monitor3 monitor

all: $(PROGS)

%: %.c selfheal.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ $<

clean:
	rm -f $(PROGS)

.PHONY: all clean
