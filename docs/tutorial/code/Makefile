# Build the tutorial's two programs for QNX 8.0 on x86_64 (QEMU).
#   source ~/qnx800/qnxsdp-env.sh    (once per shell: puts qcc on the path)
#   make
CC       := qcc
CFLAGS   := -Vgcc_ntox86_64 -std=c11 -Wall -Wextra -Werror -O2
# _POSIX_C_SOURCE alone would hide the QNX extensions; _QNX_SOURCE adds them.
CPPFLAGS := -D_POSIX_C_SOURCE=200809L -D_QNX_SOURCE

all: monitor worker

monitor: monitor.c selfheal.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ monitor.c

worker: worker.c selfheal.h
	$(CC) $(CPPFLAGS) $(CFLAGS) -o $@ worker.c

clean:
	rm -f monitor worker

.PHONY: all clean
