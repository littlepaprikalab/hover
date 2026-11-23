# Node software build.
#
#   make                    QNX 8.0 x86_64 build with qcc (source qnxsdp-env.sh first)
#   make HOST=linux         Linux build for local testing (node/posix glue)
#   make HOST=linux test    build and run the unit tests on Linux
#   make clean
#
# Output goes to build/<host>/: bin/ for node processes, tests/ for unit tests.
# The kit (common/ + logic/) has no OS calls; only the glue differs per host.

HOST ?= qnx

ifeq ($(HOST),qnx)
  # qcc target for x86_64 QNX OS 8.0 (QNX SDP 8.0 utilities reference: qcc -V).
  CC       := qcc
  ARCH     := -Vgcc_ntox86_64
  GLUE     := qnx
  # io-sock applications link the shared libsocket (QNX SDP 8.0 migration guide).
  LDLIBS   := -l socket
  DEPFLAGS :=
  # _POSIX_C_SOURCE alone hides QNX extensions; _QNX_SOURCE adds them back
  # (QNX SDP 8.0 Programmer's Guide, "Conforming to standards").
  HOSTDEFS := -D_QNX_SOURCE
else ifeq ($(HOST),linux)
  CC       := cc
  ARCH     :=
  GLUE     := posix
  LDLIBS   :=
  DEPFLAGS := -MMD -MP
  HOSTDEFS :=
else
  $(error HOST must be qnx or linux, not '$(HOST)')
endif

BUILD    := build/$(HOST)
CPPFLAGS := -Icommon -Ilogic -I$(GLUE) -D_POSIX_C_SOURCE=200809L $(HOSTDEFS)
CFLAGS   := -std=c11 -Wall -Wextra -Werror -O2 -g $(ARCH)

PROCS := control health redundancy iogw faultd

obj = $(patsubst %.c,$(BUILD)/obj/%.o,$(1))

KIT_SRC  := $(wildcard common/*.c) $(wildcard logic/*.c)
GLUE_SRC := $(wildcard $(GLUE)/*.c)
KIT_OBJ  := $(call obj,$(KIT_SRC))
GLUE_OBJ := $(call obj,$(GLUE_SRC))

# A process is built only once its directory has a main.c.
PROC_BINS := $(foreach p,$(PROCS),$(if $(wildcard $(p)/main.c),$(BUILD)/bin/$(p)))

# Application code (control/app_*.c) is pure too, so unit tests can link it.
APP_OBJ := $(call obj,$(wildcard control/app_*.c))

TEST_SRC  := $(wildcard tests/test_*.c)
TEST_BINS := $(patsubst tests/%.c,$(BUILD)/tests/%,$(TEST_SRC))

.PHONY: all test clean
.SECONDARY:

all: $(KIT_OBJ) $(APP_OBJ) $(GLUE_OBJ) $(PROC_BINS)

$(BUILD)/obj/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CPPFLAGS) $(CFLAGS) $(DEPFLAGS) -c -o $@ $<

define PROC_RULE
$(BUILD)/bin/$(1): $(call obj,$(wildcard $(1)/*.c)) $(KIT_OBJ) $(GLUE_OBJ)
	@mkdir -p $$(dir $$@)
	$(CC) $(CFLAGS) -o $$@ $$^ $(LDLIBS)
endef
$(foreach p,$(PROCS),$(eval $(call PROC_RULE,$(p))))

# Unit tests link the kit and the app only (no glue), so they exercise pure logic.
$(BUILD)/tests/%: $(BUILD)/obj/tests/%.o $(KIT_OBJ) $(APP_OBJ)
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -o $@ $^ -lm

$(BUILD)/obj/tests/%.o: CPPFLAGS += -Itests -Icontrol

ifeq ($(HOST),linux)
test: $(TEST_BINS)
	@set -e; for t in $(TEST_BINS); do echo "== $$t"; ./$$t; done
else
test:
	@echo "Unit tests run on the build host: use 'make HOST=linux test'." >&2
	@exit 1
endif

clean:
	rm -rf build

-include $(shell find $(BUILD) -name '*.d' 2>/dev/null)
