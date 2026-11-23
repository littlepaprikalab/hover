/*
 * Minimal unit-test helpers for node/ tests. Each test file is its own
 * program: call the checks, then return TEST_RESULT() from main().
 */
#ifndef HOVER_TEST_H
#define HOVER_TEST_H

#include <stdio.h>

static int test_failures;
static int test_checks;

#define CHECK(cond)                                                          \
    do {                                                                     \
        test_checks++;                                                       \
        if (!(cond)) {                                                       \
            test_failures++;                                                 \
            fprintf(stderr, "%s:%d: check failed: %s\n", __FILE__, __LINE__, \
                    #cond);                                                  \
        }                                                                    \
    } while (0)

#define CHECK_EQ_LL(a, b)                                                     \
    do {                                                                      \
        long long check_a_ = (long long)(a), check_b_ = (long long)(b);       \
        test_checks++;                                                        \
        if (check_a_ != check_b_) {                                           \
            test_failures++;                                                  \
            fprintf(stderr, "%s:%d: %s == %s failed: %lld != %lld\n",         \
                    __FILE__, __LINE__, #a, #b, check_a_, check_b_);          \
        }                                                                     \
    } while (0)

#define TEST_RESULT()                                                         \
    (test_failures ? (fprintf(stderr, "%d of %d checks failed\n",             \
                              test_failures, test_checks), 1)                 \
                   : (printf("%d checks passed\n", test_checks), 0))

#endif
