/*
 * Node config file tests: required keys, the target/ files, and the
 * process priorities (prio_* keys, defaults from docs/02).
 * Run from node/ (make HOST=linux test does).
 */
#include "nodecfg.h"
#include "test.h"

#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#define BASE "node_id = A\nself_addr = 10.0.0.1\npeer_addr = 10.0.0.2\nrig_addr = 10.0.0.3\n"

/* Writes text to a temporary file and loads it. Returns fo_nodecfg_load()'s result. */
static int load_text(const char *text, fo_nodecfg_t *cfg)
{
    char path[] = "/tmp/hover-test-nodecfg-XXXXXX";
    char err[256];
    int fd = mkstemp(path);

    if (fd < 0)
        return -2;
    FILE *f = fdopen(fd, "w");
    fputs(text, f);
    fclose(f);
    int r = fo_nodecfg_load(path, cfg, err, sizeof err);
    unlink(path);
    return r;
}

static void test_priority_defaults(void)
{
    fo_nodecfg_t cfg;

    CHECK_EQ_LL(load_text(BASE, &cfg), 0);
    /* docs/02, "Node processes": health above control above the rest. */
    CHECK_EQ_LL(cfg.prio.health, 50);
    CHECK_EQ_LL(cfg.prio.control, 45);
    CHECK_EQ_LL(cfg.prio.redundancy, 40);
    CHECK_EQ_LL(cfg.prio.iogw, 40);
    CHECK_EQ_LL(cfg.prio.faultd, 10);
    CHECK(cfg.prio.health > cfg.prio.control);
    CHECK_EQ_LL(fo_nodecfg_prio(&cfg, "health"), 50);
    CHECK_EQ_LL(fo_nodecfg_prio(&cfg, "faultd"), 10);
    CHECK_EQ_LL(fo_nodecfg_prio(&cfg, "plant"), 0);
}

static void test_priority_keys(void)
{
    fo_nodecfg_t cfg;

    CHECK_EQ_LL(load_text(BASE "prio_health = 60\nprio_control=55 # comment\nprio_faultd = 0\n",
                          &cfg),
                0);
    CHECK_EQ_LL(cfg.prio.health, 60);
    CHECK_EQ_LL(fo_nodecfg_prio(&cfg, "control"), 55);
    CHECK_EQ_LL(cfg.prio.redundancy, 40); /* untouched keys keep their defaults */
    CHECK_EQ_LL(cfg.prio.faultd, 0);      /* 0: leave it at the parent's priority */

    CHECK_EQ_LL(load_text(BASE "prio_health = 256\n", &cfg), -1);
    CHECK_EQ_LL(load_text(BASE "prio_health = -1\n", &cfg), -1);
    CHECK_EQ_LL(load_text(BASE "prio_health = high\n", &cfg), -1);
    CHECK_EQ_LL(load_text(BASE "prio_health = 50x\n", &cfg), -1);
    CHECK_EQ_LL(load_text(BASE "prio_health =\n", &cfg), -1);
    CHECK_EQ_LL(load_text(BASE "prio_plant = 20\n", &cfg), -1);
}

static void test_target_files(void)
{
    static const char *const files[] = {"../target/node-a.conf", "../target/node-b.conf",
                                        "../target/node-a.local.conf",
                                        "../target/node-b.local.conf"};
    fo_nodecfg_t cfg;
    char err[256];

    for (size_t i = 0; i < sizeof files / sizeof files[0]; i++) {
        int r = fo_nodecfg_load(files[i], &cfg, err, sizeof err);
        if (r != 0)
            fprintf(stderr, "%s\n", err);
        CHECK_EQ_LL(r, 0);
        CHECK(cfg.prio.health > cfg.prio.control);
    }
}

int main(void)
{
    fo_nodecfg_t cfg;

    CHECK_EQ_LL(load_text("node_id = A\n", &cfg), -1); /* addresses are required */
    test_priority_defaults();
    test_priority_keys();
    test_target_files();
    return TEST_RESULT();
}
